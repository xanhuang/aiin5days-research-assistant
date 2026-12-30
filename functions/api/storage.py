"""Storage, Cloud Tasks, GCS PDF, and Vertex AI Memory Bank backends for the REST API."""

from __future__ import annotations

import copy
import json
import re
import threading
import uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any, Protocol

import httpx

try:
    from .config import ApiConfig
    from .demo_data import build_minimal_pdf, build_seed_data
    from .pii_redactor import PiiRedactor
    from .telemetry import StructuredLogger, utc_now_iso
except ImportError:
    from config import ApiConfig  # type: ignore[no-redef]
    from demo_data import build_minimal_pdf, build_seed_data  # type: ignore[no-redef]
    from pii_redactor import PiiRedactor  # type: ignore[no-redef]
    from telemetry import StructuredLogger, utc_now_iso  # type: ignore[no-redef]


SUMMARY_FIELDS = (
    "report_id",
    "user_id",
    "topic",
    "title",
    "category",
    "status",
    "progress_pct",
    "current_version",
    "pdf_available",
    "created_at",
    "updated_at",
    "total_tokens",
    "total_duration_ms",
    "sources_count",
)


def extract_report_summary(doc: dict[str, Any]) -> dict[str, Any]:
    telemetry = doc.get("telemetry") or {}
    report_body = doc.get("report") or {}
    sources_count = doc.get("sources_count")
    if sources_count is None:
        sources_count = len(report_body.get("sources") or [])
    return {
        "report_id": doc.get("report_id", ""),
        "user_id": doc.get("user_id", "default-researcher"),
        "topic": doc.get("topic", ""),
        "title": doc.get("title") or report_body.get("title") or doc.get("topic", ""),
        "category": doc.get("category") or report_body.get("category") or "Research",
        "status": doc.get("status", "queued"),
        "progress_pct": int(doc.get("progress_pct", 0)),
        "current_version": int(doc.get("current_version", 1)),
        "pdf_available": bool(doc.get("pdf_available", False)),
        "created_at": doc.get("created_at", ""),
        "updated_at": doc.get("updated_at", ""),
        "total_tokens": int(doc.get("total_tokens") or telemetry.get("total_tokens") or 0),
        "total_duration_ms": int(
            doc.get("total_duration_ms") or telemetry.get("total_duration_ms") or 0
        ),
        "sources_count": int(sources_count),
    }


def slugify_filename(text: str, max_len: int = 60) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    if not cleaned:
        return "research-report"
    return cleaned[:max_len].rstrip("-") or "research-report"


def parse_gcs_uri(uri: str | None) -> tuple[str | None, str | None]:
    if not uri or not uri.startswith("gs://"):
        return (None, None)
    without_scheme = uri[5:]
    parts = without_scheme.split("/", 1)
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return (None, None)
    return (parts[0], parts[1])


class ResearchStore(Protocol):
    def create_report(self, doc: dict[str, Any]) -> None: ...
    def get_report(self, report_id: str) -> dict[str, Any] | None: ...
    def update_report(self, report_id: str, updates: dict[str, Any]) -> None: ...
    def list_reports(self, user_id: str | None = None, limit: int = 30) -> list[dict[str, Any]]: ...
    def list_all_reports_raw(self, limit: int = 200) -> list[dict[str, Any]]: ...
    def list_versions(self, report_id: str) -> list[dict[str, Any]]: ...
    def get_version(self, report_id: str, version: int) -> dict[str, Any] | None: ...
    def save_version(self, report_id: str, version: int, doc: dict[str, Any]) -> None: ...
    def delete_report(self, report_id: str) -> bool: ...
    def get_pdf_bytes(
        self, report_id: str, version: int, gcs_uri: str | None = None
    ) -> bytes | None: ...
    def get_pdf_signed_url(
        self, report_id: str, version: int, filename: str, gcs_uri: str | None = None
    ) -> str | None: ...
    def save_pdf_bytes(self, report_id: str, version: int, pdf_bytes: bytes) -> str: ...
    def enqueue_worker_task(self, payload: dict[str, Any], traceparent: str) -> None: ...
    def get_memories(self, user_id: str) -> tuple[str, list[dict[str, Any]]]: ...
    def add_memory(self, user_id: str, fact: str, topic: str = "Research History") -> dict[str, Any]: ...
    def get_seeded_logs(self) -> list[dict[str, Any]]: ...


class LocalResearchStore:
    """Thread-safe in-memory store for local dev_server.py and automated unit tests."""

    def __init__(
        self,
        *,
        seed: bool = True,
        task_dispatcher: Callable[[dict[str, Any], str], None] | None = None,
        redactor: PiiRedactor | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._reports: dict[str, dict[str, Any]] = {}
        self._versions: dict[str, dict[int, dict[str, Any]]] = {}
        self._pdfs: dict[tuple[str, int], bytes] = {}
        self._memories: dict[str, list[dict[str, Any]]] = {}
        self._seeded_logs: list[dict[str, Any]] = []
        self._task_dispatcher = task_dispatcher
        self._redactor = redactor or PiiRedactor(enable_cloud_dlp=False)
        self.dispatched_tasks: list[tuple[dict[str, Any], str]] = []

        if seed:
            seeded = build_seed_data()
            self._reports = seeded["reports"]
            self._versions = seeded["versions"]
            self._pdfs = seeded["pdfs"]
            self._memories = seeded["memories"]
            self._seeded_logs = seeded["logs"]

    def set_task_dispatcher(self, dispatcher: Callable[[dict[str, Any], str], None] | None) -> None:
        self._task_dispatcher = dispatcher

    def create_report(self, doc: dict[str, Any]) -> None:
        with self._lock:
            self._reports[doc["report_id"]] = copy.deepcopy(doc)

    def get_report(self, report_id: str) -> dict[str, Any] | None:
        with self._lock:
            doc = self._reports.get(report_id)
            return copy.deepcopy(doc) if doc is not None else None

    def update_report(self, report_id: str, updates: dict[str, Any]) -> None:
        with self._lock:
            if report_id not in self._reports:
                self._reports[report_id] = {"report_id": report_id}
            self._reports[report_id].update(copy.deepcopy(updates))

    def list_reports(self, user_id: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            docs = list(self._reports.values())
        if user_id and user_id.lower() != "all":
            docs = [d for d in docs if d.get("user_id") == user_id]
        docs.sort(key=lambda d: str(d.get("created_at") or ""), reverse=True)
        return [extract_report_summary(d) for d in docs[:limit]]

    def list_all_reports_raw(self, limit: int = 200) -> list[dict[str, Any]]:
        with self._lock:
            docs = [copy.deepcopy(d) for d in self._reports.values()]
        docs.sort(key=lambda d: str(d.get("created_at") or ""), reverse=True)
        return docs[:limit]

    def list_versions(self, report_id: str) -> list[dict[str, Any]]:
        with self._lock:
            ver_map = self._versions.get(report_id, {})
            items = [copy.deepcopy(v) for _, v in sorted(ver_map.items(), key=lambda kv: kv[0])]
        return [
            {
                "version": int(v.get("version", 1)),
                "amendment_prompt": v.get("amendment_prompt"),
                "created_at": v.get("created_at", ""),
                "pdf_available": bool(v.get("pdf_available", False)),
                "review_summary": v.get("review_summary"),
            }
            for v in items
        ]

    def get_version(self, report_id: str, version: int) -> dict[str, Any] | None:
        with self._lock:
            ver_doc = self._versions.get(report_id, {}).get(version)
            if ver_doc is not None:
                return copy.deepcopy(ver_doc)
            parent = self._reports.get(report_id)
            if parent and int(parent.get("current_version", 1)) == version and parent.get("report"):
                return {
                    "version": version,
                    "amendment_prompt": parent.get("amendment_instruction"),
                    "report": copy.deepcopy(parent["report"]),
                    "review_summary": copy.deepcopy(parent.get("review_summary")),
                    "pdf_available": bool(parent.get("pdf_available", False)),
                    "pdf_gcs_uri": parent.get("pdf_gcs_uri"),
                    "trace_id": parent.get("trace_id"),
                    "telemetry": copy.deepcopy(parent.get("telemetry")),
                    "created_at": parent.get("updated_at") or parent.get("created_at", ""),
                }
        return None

    def save_version(self, report_id: str, version: int, doc: dict[str, Any]) -> None:
        with self._lock:
            self._versions.setdefault(report_id, {})[version] = copy.deepcopy(doc)

    def delete_report(self, report_id: str) -> bool:
        with self._lock:
            if report_id not in self._reports:
                return False
            del self._reports[report_id]
            self._versions.pop(report_id, None)
            pdf_keys = [k for k in self._pdfs if k[0] == report_id]
            for k in pdf_keys:
                del self._pdfs[k]
            return True

    def get_pdf_bytes(
        self, report_id: str, version: int, gcs_uri: str | None = None
    ) -> bytes | None:
        with self._lock:
            existing = self._pdfs.get((report_id, version))
            if existing:
                return existing
        # Synthesize a real PDF on demand if version has report content
        ver_doc = self.get_version(report_id, version)
        if ver_doc and isinstance(ver_doc.get("report"), dict):
            pdf = build_minimal_pdf(ver_doc["report"], version=version)
            self.save_pdf_bytes(report_id, version, pdf)
            return pdf
        return None

    def get_pdf_signed_url(
        self, report_id: str, version: int, filename: str, gcs_uri: str | None = None
    ) -> str | None:
        pdf = self.get_pdf_bytes(report_id, version, gcs_uri=gcs_uri)
        if pdf is None:
            return None
        return f"/api/reports/{report_id}/pdf?version={version}&mode=stream"

    def save_pdf_bytes(self, report_id: str, version: int, pdf_bytes: bytes) -> str:
        with self._lock:
            self._pdfs[(report_id, version)] = pdf_bytes
        return f"local://reports/{report_id}/v{version}/report.pdf"

    def enqueue_worker_task(self, payload: dict[str, Any], traceparent: str) -> None:
        with self._lock:
            self.dispatched_tasks.append((copy.deepcopy(payload), traceparent))
        if self._task_dispatcher is not None:
            self._task_dispatcher(copy.deepcopy(payload), traceparent)

    def get_memories(self, user_id: str) -> tuple[str, list[dict[str, Any]]]:
        with self._lock:
            items = copy.deepcopy(self._memories.get(user_id, []))
        facts = [str(item.get("fact") or "") for item in items]
        scrubbed_facts, _, _, _ = self._redactor.redact_texts_batch(facts)
        scrubbed = [{**item, "fact": fact} for item, fact in zip(items, scrubbed_facts, strict=False)]
        return ("local_store", scrubbed)

    def add_memory(self, user_id: str, fact: str, topic: str = "Research History") -> dict[str, Any]:
        fact_res = self._redactor.redact_text(fact)
        entry = {
            "id": f"mem_{uuid.uuid4().hex[:8]}",
            "fact": fact_res.text,
            "topic": topic,
            "updated_at": utc_now_iso(),
        }
        with self._lock:
            self._memories.setdefault(user_id, []).insert(0, entry)
        return entry

    def get_seeded_logs(self) -> list[dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._seeded_logs)


class GcpResearchStore:
    """Production GCP backend backed by Firestore, GCS, Cloud Tasks, and Vertex AI Memory Bank."""

    COLLECTION = "research_reports"
    MEMORIES_COLLECTION = "user_memories"

    def __init__(
        self,
        config: ApiConfig,
        logger: StructuredLogger,
        *,
        redactor: PiiRedactor | None = None,
    ) -> None:
        self.config = config
        self.logger = logger
        self._redactor = redactor or PiiRedactor(
            project_id=config.project_id,
            enable_cloud_dlp=config.enable_cloud_dlp,
        )
        self._firestore_client: Any = None
        self._storage_client: Any = None
        self._tasks_client: Any = None

    @property
    def db(self) -> Any:
        if self._firestore_client is None:
            from google.cloud import firestore

            self._firestore_client = firestore.Client(
                project=self.config.project_id,
                database=self.config.firestore_database,
            )
        return self._firestore_client

    @property
    def gcs(self) -> Any:
        if self._storage_client is None:
            from google.cloud import storage

            self._storage_client = storage.Client(project=self.config.project_id)
        return self._storage_client

    @property
    def tasks(self) -> Any:
        if self._tasks_client is None:
            from google.cloud import tasks_v2

            self._tasks_client = tasks_v2.CloudTasksClient()
        return self._tasks_client

    def create_report(self, doc: dict[str, Any]) -> None:
        self.db.collection(self.COLLECTION).document(doc["report_id"]).set(doc)

    def get_report(self, report_id: str) -> dict[str, Any] | None:
        snap = self.db.collection(self.COLLECTION).document(report_id).get()
        if not snap.exists:
            return None
        data = snap.to_dict() or {}
        data.setdefault("report_id", report_id)
        return data

    def update_report(self, report_id: str, updates: dict[str, Any]) -> None:
        self.db.collection(self.COLLECTION).document(report_id).set(updates, merge=True)

    def list_reports(self, user_id: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
        from google.cloud import firestore

        col = self.db.collection(self.COLLECTION)
        docs: list[dict[str, Any]] = []
        try:
            query = col
            if user_id and user_id.lower() != "all":
                query = query.where("user_id", "==", user_id)
            query = query.order_by("created_at", direction=firestore.Query.DESCENDING).limit(limit)
            for snap in query.stream():
                data = snap.to_dict() or {}
                data.setdefault("report_id", snap.id)
                docs.append(data)
        except Exception as exc:
            # Graceful fallback if composite index (user_id + created_at) is still building
            self.logger.warning(
                "Falling back to client-side report sort/filter",
                reason=str(exc),
                user_id=user_id,
            )
            for snap in col.limit(max(limit * 4, 100)).stream():
                data = snap.to_dict() or {}
                data.setdefault("report_id", snap.id)
                if user_id and user_id.lower() != "all" and data.get("user_id") != user_id:
                    continue
                docs.append(data)
            docs.sort(key=lambda d: str(d.get("created_at") or ""), reverse=True)
            docs = docs[:limit]
        return [extract_report_summary(d) for d in docs]

    def list_all_reports_raw(self, limit: int = 200) -> list[dict[str, Any]]:
        from google.cloud import firestore

        col = self.db.collection(self.COLLECTION)
        docs: list[dict[str, Any]] = []
        try:
            for snap in (
                col.order_by("created_at", direction=firestore.Query.DESCENDING)
                .limit(limit)
                .stream()
            ):
                data = snap.to_dict() or {}
                data.setdefault("report_id", snap.id)
                docs.append(data)
        except Exception:
            for snap in col.limit(limit).stream():
                data = snap.to_dict() or {}
                data.setdefault("report_id", snap.id)
                docs.append(data)
            docs.sort(key=lambda d: str(d.get("created_at") or ""), reverse=True)
        return docs

    def list_versions(self, report_id: str) -> list[dict[str, Any]]:
        from google.cloud import firestore

        versions_ref = (
            self.db.collection(self.COLLECTION)
            .document(report_id)
            .collection("versions")
            .order_by("version", direction=firestore.Query.ASCENDING)
        )
        items: list[dict[str, Any]] = []
        for snap in versions_ref.stream():
            v = snap.to_dict() or {}
            items.append(
                {
                    "version": int(v.get("version", 1)),
                    "amendment_prompt": v.get("amendment_prompt"),
                    "created_at": v.get("created_at", ""),
                    "pdf_available": bool(v.get("pdf_available", False)),
                    "review_summary": v.get("review_summary"),
                }
            )
        return items

    def get_version(self, report_id: str, version: int) -> dict[str, Any] | None:
        snap = (
            self.db.collection(self.COLLECTION)
            .document(report_id)
            .collection("versions")
            .document(f"v{version}")
            .get()
        )
        if snap.exists:
            return snap.to_dict() or {}
        parent = self.get_report(report_id)
        if parent and int(parent.get("current_version", 1)) == version and parent.get("report"):
            return {
                "version": version,
                "amendment_prompt": parent.get("amendment_instruction"),
                "report": parent["report"],
                "review_summary": parent.get("review_summary"),
                "pdf_available": bool(parent.get("pdf_available", False)),
                "pdf_gcs_uri": parent.get("pdf_gcs_uri"),
                "trace_id": parent.get("trace_id"),
                "telemetry": parent.get("telemetry"),
                "created_at": parent.get("updated_at") or parent.get("created_at", ""),
            }
        return None

    def save_version(self, report_id: str, version: int, doc: dict[str, Any]) -> None:
        (
            self.db.collection(self.COLLECTION)
            .document(report_id)
            .collection("versions")
            .document(f"v{version}")
            .set(doc, merge=True)
        )

    def delete_report(self, report_id: str) -> bool:
        doc_ref = self.db.collection(self.COLLECTION).document(report_id)
        snap = doc_ref.get()
        if not snap.exists:
            return False

        # Delete versions subcollection
        for ver_snap in doc_ref.collection("versions").stream():
            ver_snap.reference.delete()
        doc_ref.delete()

        # Delete associated PDFs from GCS
        if self.config.reports_bucket_name:
            try:
                bucket = self.gcs.bucket(self.config.reports_bucket_name)
                blobs = list(bucket.list_blobs(prefix=f"reports/{report_id}/"))
                for blob in blobs:
                    blob.delete()
            except Exception as exc:
                self.logger.warning(
                    "Failed cleaning up GCS PDF artifacts on delete",
                    report_id=report_id,
                    error=str(exc),
                )
        return True

    def _resolve_blob(
        self, report_id: str, version: int, gcs_uri: str | None = None
    ) -> tuple[str | None, str]:
        bucket_name, blob_name = parse_gcs_uri(gcs_uri)
        if not bucket_name:
            bucket_name = self.config.reports_bucket_name or None
        if not blob_name:
            blob_name = f"reports/{report_id}/v{version}/report.pdf"
        return (bucket_name, blob_name)

    def get_pdf_bytes(
        self, report_id: str, version: int, gcs_uri: str | None = None
    ) -> bytes | None:
        bucket_name, blob_name = self._resolve_blob(report_id, version, gcs_uri)
        if not bucket_name:
            return None
        blob = self.gcs.bucket(bucket_name).blob(blob_name)
        if not blob.exists():
            return None
        return blob.download_as_bytes()

    def get_pdf_signed_url(
        self, report_id: str, version: int, filename: str, gcs_uri: str | None = None
    ) -> str | None:
        import google.auth
        from google.auth.transport.requests import Request as GoogleAuthRequest

        bucket_name, blob_name = self._resolve_blob(report_id, version, gcs_uri)
        if not bucket_name:
            return None
        blob = self.gcs.bucket(bucket_name).blob(blob_name)
        if not blob.exists():
            return None

        credentials, _ = google.auth.default()
        if not credentials.valid:
            credentials.refresh(GoogleAuthRequest())

        sa_email = getattr(credentials, "service_account_email", None)
        kwargs: dict[str, Any] = {
            "version": "v4",
            "expiration": timedelta(minutes=15),
            "method": "GET",
            "response_disposition": f'attachment; filename="{filename}"',
            "response_type": "application/pdf",
        }
        # On Cloud Run / Cloud Functions 2nd gen, ADC uses Compute Engine metadata creds
        # without a local private key; pass service_account_email + access_token for IAM signBlob.
        if sa_email and not hasattr(credentials, "sign_bytes"):
            kwargs["service_account_email"] = sa_email
            kwargs["access_token"] = credentials.token
        return blob.generate_signed_url(**kwargs)

    def save_pdf_bytes(self, report_id: str, version: int, pdf_bytes: bytes) -> str:
        bucket_name = self.config.reports_bucket_name
        blob_name = f"reports/{report_id}/v{version}/report.pdf"
        blob = self.gcs.bucket(bucket_name).blob(blob_name)
        blob.upload_from_string(pdf_bytes, content_type="application/pdf")
        return f"gs://{bucket_name}/{blob_name}"

    def enqueue_worker_task(self, payload: dict[str, Any], traceparent: str) -> None:
        from google.cloud import tasks_v2

        if not self.config.worker_function_url:
            raise RuntimeError("WORKER_FUNCTION_URL is not configured for Cloud Tasks dispatch")

        parent = self.config.full_cloud_tasks_queue_path()
        headers = {
            "Content-Type": "application/json",
            "traceparent": traceparent,
        }
        http_request: dict[str, Any] = {
            "http_method": tasks_v2.HttpMethod.POST,
            "url": self.config.worker_function_url,
            "headers": headers,
            "body": json.dumps(payload).encode("utf-8"),
        }
        if self.config.worker_invoker_sa:
            http_request["oidc_token"] = {
                "service_account_email": self.config.worker_invoker_sa,
                "audience": self.config.worker_function_url,
            }

        task: dict[str, Any] = {
            "http_request": http_request,
            "dispatch_deadline": {"seconds": 1800},
        }
        self.tasks.create_task(request={"parent": parent, "task": task})

    def _fetch_vertex_memory_bank(self, user_id: str) -> list[dict[str, Any]] | None:
        location, resource_name = self.config.parsed_agent_runtime()
        if not resource_name:
            return None

        import google.auth
        from google.auth.transport.requests import Request as GoogleAuthRequest

        credentials, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        credentials.refresh(GoogleAuthRequest())
        headers = {
            "Authorization": f"Bearer {credentials.token}",
            "Content-Type": "application/json",
        }

        base_url = f"https://{location}-aiplatform.googleapis.com/v1beta1/{resource_name}"
        memories_raw: list[dict[str, Any]] = []
        vertex_ok = False

        def _extract_retrieved(body: dict[str, Any]) -> list[dict[str, Any]]:
            found: list[dict[str, Any]] = []
            for item in body.get("retrievedMemories") or body.get("memories") or []:
                mem = item.get("memory") if isinstance(item.get("memory"), dict) else item
                if isinstance(mem, dict):
                    found.append(mem)
            return found

        with httpx.Client(timeout=10.0) as client:
            # 1. ADK VertexAiMemoryBankService stores memories under {"app_name": "app", "user_id": user_id}
            retrieve_url = f"{base_url}/memories:retrieve"
            for scope_payload in (
                {"app_name": "app", "user_id": user_id},
                {"user_id": user_id},
            ):
                resp = client.post(
                    retrieve_url,
                    headers=headers,
                    json={"scope": scope_payload},
                )
                if resp.status_code == 200:
                    vertex_ok = True
                    memories_raw = _extract_retrieved(resp.json())
                    if memories_raw:
                        break

            # 2. Fallback to GET /memories filtered by user_id if retrieve failed or returned empty
            if not memories_raw:
                list_resp = client.get(f"{base_url}/memories", headers=headers)
                if list_resp.status_code == 200:
                    vertex_ok = True
                    for mem in list_resp.json().get("memories") or []:
                        scope = mem.get("scope") or {}
                        if not scope or scope.get("user_id") in (None, user_id):
                            memories_raw.append(mem)
                elif not vertex_ok:
                    self.logger.warning(
                        "Vertex AI Memory Bank query returned non-200",
                        status_code=list_resp.status_code,
                        user_id=user_id,
                    )
                    return None

        parsed: list[dict[str, Any]] = []
        for idx, mem in enumerate(memories_raw):
            fact = str(mem.get("fact") or mem.get("content") or "").strip()
            if not fact:
                continue
            name = str(mem.get("name") or f"vmem_{idx}")
            mem_id = name.rsplit("/", 1)[-1]
            topics = mem.get("topics") or []
            topic_label = "Long-Term Memory"
            if isinstance(topics, list) and topics:
                first = topics[0]
                if isinstance(first, dict):
                    mt = first.get("managedMemoryTopic")
                    mt_val = mt.get("managedTopicEnum") if isinstance(mt, dict) else mt
                    ct = first.get("customMemoryTopicLabel")
                    ct_val = ct.get("label") if isinstance(ct, dict) else ct
                    resolved = mt_val or ct_val
                    if resolved:
                        topic_label = str(resolved)
                elif isinstance(first, str) and first.strip():
                    topic_label = first.strip()
            parsed.append(
                {
                    "id": mem_id,
                    "fact": fact,
                    "topic": topic_label,
                    "updated_at": str(mem.get("updateTime") or mem.get("createTime") or utc_now_iso()),
                }
            )
        return parsed

    def _fetch_firestore_memories(self, user_id: str) -> list[dict[str, Any]]:
        col = (
            self.db.collection(self.MEMORIES_COLLECTION)
            .document(user_id)
            .collection("memories")
        )
        results: list[dict[str, Any]] = []
        try:
            for snap in col.limit(50).stream():
                data = snap.to_dict() or {}
                if data.get("fact"):
                    results.append(
                        {
                            "id": data.get("id") or snap.id,
                            "fact": data["fact"],
                            "topic": data.get("topic") or "Research Preferences",
                            "updated_at": str(data.get("updated_at") or ""),
                        }
                    )
        except Exception as exc:
            self.logger.warning("Firestore fallback memories query failed", error=str(exc))
        results.sort(key=lambda m: m.get("updated_at", ""), reverse=True)
        return results

    def _scrub_memory_list(self, memories: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not memories:
            return []
        facts = [str(item.get("fact") or "") for item in memories]
        scrubbed_facts, _, _, _ = self._redactor.redact_texts_batch(facts)
        return [{**item, "fact": fact} for item, fact in zip(memories, scrubbed_facts, strict=False)]

    def get_memories(self, user_id: str) -> tuple[str, list[dict[str, Any]]]:
        vertex_memories: list[dict[str, Any]] | None = None
        if self.config.agent_runtime_resource_name:
            try:
                vertex_memories = self._fetch_vertex_memory_bank(user_id)
            except Exception as exc:
                self.logger.warning(
                    "Vertex AI Memory Bank unavailable; falling back to Firestore",
                    user_id=user_id,
                    error=str(exc),
                )

        fs_memories = self._fetch_firestore_memories(user_id)

        if vertex_memories is not None:
            # Combine Vertex Memory Bank entries with any Firestore-only mirrored entries
            seen_facts = {m["fact"].strip().lower() for m in vertex_memories}
            combined = list(vertex_memories)
            for fm in fs_memories:
                if fm["fact"].strip().lower() not in seen_facts:
                    combined.append(fm)
            return ("vertex_memory_bank", self._scrub_memory_list(combined))

        return ("local_store", self._scrub_memory_list(fs_memories))

    def add_memory(self, user_id: str, fact: str, topic: str = "Research History") -> dict[str, Any]:
        mem_id = f"mem_{uuid.uuid4().hex[:8]}"
        fact_res = self._redactor.redact_text(fact)
        entry = {
            "id": mem_id,
            "fact": fact_res.text,
            "topic": topic,
            "updated_at": utc_now_iso(),
        }
        (
            self.db.collection(self.MEMORIES_COLLECTION)
            .document(user_id)
            .collection("memories")
            .document(mem_id)
            .set(entry)
        )
        return entry

    def get_seeded_logs(self) -> list[dict[str, Any]]:
        return []
