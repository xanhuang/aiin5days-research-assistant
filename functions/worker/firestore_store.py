"""Firestore progress, version publishing, and error state management for the worker."""

from __future__ import annotations

import uuid
from typing import Any, Protocol

try:
    from .config import WorkerConfig
    from .telemetry import utc_now_iso
except ImportError:
    from config import WorkerConfig  # type: ignore[no-redef]
    from telemetry import utc_now_iso  # type: ignore[no-redef]


class WorkerStore(Protocol):
    def get_report(self, report_id: str) -> dict[str, Any] | None: ...
    def get_version(self, report_id: str, version: int) -> dict[str, Any] | None: ...
    def update_report(self, report_id: str, updates: dict[str, Any]) -> None: ...
    def save_version(self, report_id: str, version: int, doc: dict[str, Any]) -> None: ...
    def record_memory_fallback(self, user_id: str, fact: str, topic: str) -> None: ...


class FirestoreWorkerStore:
    """Firestore client wrapper used by the Cloud Functions 2nd gen Research Worker."""

    COLLECTION = "research_reports"
    MEMORIES_COLLECTION = "user_memories"

    def __init__(self, config: WorkerConfig) -> None:
        self.config = config
        self._client: Any = None

    @property
    def db(self) -> Any:
        if self._client is None:
            from google.cloud import firestore

            self._client = firestore.Client(
                project=self.config.project_id,
                database=self.config.firestore_database,
            )
        return self._client

    def get_report(self, report_id: str) -> dict[str, Any] | None:
        snap = self.db.collection(self.COLLECTION).document(report_id).get()
        if not snap.exists:
            return None
        data = snap.to_dict() or {}
        data.setdefault("report_id", report_id)
        return data

    def get_version(self, report_id: str, version: int) -> dict[str, Any] | None:
        snap = (
            self.db.collection(self.COLLECTION)
            .document(report_id)
            .collection("versions")
            .document(f"v{version}")
            .get()
        )
        if not snap.exists:
            return None
        return snap.to_dict() or {}

    def update_report(self, report_id: str, updates: dict[str, Any]) -> None:
        self.db.collection(self.COLLECTION).document(report_id).set(updates, merge=True)

    def save_version(self, report_id: str, version: int, doc: dict[str, Any]) -> None:
        (
            self.db.collection(self.COLLECTION)
            .document(report_id)
            .collection("versions")
            .document(f"v{version}")
            .set(doc, merge=True)
        )

    def record_memory_fallback(self, user_id: str, fact: str, topic: str) -> None:
        mem_id = f"mem_{uuid.uuid4().hex[:8]}"
        (
            self.db.collection(self.MEMORIES_COLLECTION)
            .document(user_id)
            .collection("memories")
            .document(mem_id)
            .set(
                {
                    "id": mem_id,
                    "fact": fact,
                    "topic": topic,
                    "updated_at": utc_now_iso(),
                }
            )
        )


def compute_stage_failure_update(
    existing_doc: dict[str, Any] | None,
    error_message: str,
) -> dict[str, Any]:
    """Build a clean Firestore update marking the job failed and updating the failing stage."""
    stages = list((existing_doc or {}).get("stages") or [])
    marked = False
    for st in stages:
        if isinstance(st, dict) and st.get("status") == "running":
            st["status"] = "failed"
            st["detail"] = error_message[:200]
            st["completed_at"] = utc_now_iso()
            marked = True
            break
    if not marked and stages:
        for st in stages:
            if isinstance(st, dict) and st.get("status") == "pending":
                st["status"] = "failed"
                st["detail"] = error_message[:200]
                st["completed_at"] = utc_now_iso()
                break

    update: dict[str, Any] = {
        "status": "failed",
        "current_stage": "Research failed",
        "active_nodes": [],
        "error": error_message,
        "updated_at": utc_now_iso(),
    }
    if stages:
        update["stages"] = stages
    return update
