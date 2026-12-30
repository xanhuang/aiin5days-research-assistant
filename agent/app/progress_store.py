"""Firestore progress tracker and GCS/local PDF publisher with graceful no-op fallback."""

from __future__ import annotations

import asyncio
import logging
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from .config import AgentSettings
from .schemas import (
    AgentDelegationEvent,
    InfographicReport,
    PipelineStageStatus,
    ReviewSummary,
    RunTelemetry,
    SubTopicProgress,
)

logger = logging.getLogger("research_agent.progress_store")

MAX_AGENT_EVENTS = 40

STAGE_LABELS: dict[str, str] = {
    "planning": "Planning",
    "researching": "Parallel Research",
    "consolidating": "Consolidation",
    "reviewing": "Holistic Review",
    "publishing": "PDF & Publishing",
}

STAGE_ORDER: tuple[str, ...] = (
    "planning",
    "researching",
    "consolidating",
    "reviewing",
    "publishing",
)

EventKind = Literal[
    "delegate",
    "search",
    "memory",
    "join",
    "synthesize",
    "review",
    "refine",
    "publish",
    "approval",
]
EventStatus = Literal["running", "completed", "failed"]


def default_stages() -> list[PipelineStageStatus]:
    return [
        PipelineStageStatus(id=stage_id, label=STAGE_LABELS[stage_id])  # type: ignore[arg-type]
        for stage_id in STAGE_ORDER
    ]


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()


def _duration_ms_between(start_iso: str | None, end_iso: str) -> int | None:
    if not start_iso:
        return None
    try:
        start_dt = datetime.fromisoformat(start_iso)
        end_dt = datetime.fromisoformat(end_iso)
        return max(0, int((end_dt - start_dt).total_seconds() * 1000))
    except Exception:
        return None


def make_agent_event(
    *,
    from_agent: str,
    to_agent: str,
    node_id: str,
    kind: EventKind,
    label: str,
    detail: str,
    status: EventStatus,
    timestamp: str | None = None,
) -> AgentDelegationEvent:
    """Create a validated AgentDelegationEvent with a unique ID and ISO timestamp."""
    return AgentDelegationEvent(
        id=f"evt_{uuid.uuid4().hex[:10]}",
        timestamp=timestamp or _utc_now(),
        from_agent=from_agent,
        to_agent=to_agent,
        node_id=node_id,
        kind=kind,
        label=label[:100],
        detail=detail[:220],
        status=status,
    )


class ProgressStore:
    """Tracks live research pipeline state, persists to Firestore/GCS, and notifies stream listeners."""

    def __init__(self, settings: AgentSettings | None = None) -> None:
        self._settings = settings or AgentSettings.from_env()
        self._lock = threading.Lock()
        self._stages_by_report: dict[str, dict[str, PipelineStageStatus]] = {}
        self._subtopics_by_report: dict[str, dict[str, SubTopicProgress]] = {}
        self._subtopic_order: dict[str, list[str]] = {}
        self._memories_by_report: dict[str, list[str]] = {}
        self._active_nodes_by_report: dict[str, list[str]] = {}
        self._review_iter_by_report: dict[str, int] = {}
        self._agent_events_by_report: dict[str, list[AgentDelegationEvent]] = {}
        self._progress_pct_by_report: dict[str, int] = {}
        self._current_stage_name_by_report: dict[str, str] = {}
        self._queues: dict[str, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]]] = {}
        self._firestore_client: Any | None = None
        self._storage_client: Any | None = None
        self._firestore_init_attempted = False
        self._storage_init_attempted = False

    def _get_firestore(self) -> Any | None:
        if not self._settings.has_firestore:
            return None
        if self._firestore_client is None and not self._firestore_init_attempted:
            self._firestore_init_attempted = True
            try:
                from google.cloud import firestore

                self._firestore_client = firestore.Client(
                    project=self._settings.gcp_project_id,
                    database=self._settings.firestore_database,
                )
            except Exception as exc:
                logger.warning("Firestore unavailable, falling back to in-memory tracking: %s", exc)
                self._firestore_client = None
        return self._firestore_client

    def _get_storage(self) -> Any | None:
        if not self._settings.has_gcs_bucket:
            return None
        if self._storage_client is None and not self._storage_init_attempted:
            self._storage_init_attempted = True
            try:
                from google.cloud import storage

                self._storage_client = storage.Client(project=self._settings.gcp_project_id or None)
            except Exception as exc:
                logger.warning("GCS unavailable, falling back to local PDF output: %s", exc)
                self._storage_client = None
        return self._storage_client

    def subscribe(self, report_id: str) -> asyncio.Queue[dict[str, Any]]:
        """Subscribe an async queue to live progress events for ``report_id``."""
        loop = asyncio.get_running_loop()
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        with self._lock:
            self._queues.setdefault(report_id, []).append((loop, q))
        return q

    def unsubscribe(self, report_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            listeners = self._queues.get(report_id)
            if not listeners:
                return
            self._queues[report_id] = [(lp, q) for lp, q in listeners if q is not queue]
            if not self._queues[report_id]:
                self._queues.pop(report_id, None)

    def _notify(self, report_id: str, event_payload: dict[str, Any]) -> None:
        if not report_id:
            return
        with self._lock:
            listeners = list(self._queues.get(report_id) or [])
        for loop, q in listeners:
            try:
                if not loop.is_closed():
                    loop.call_soon_threadsafe(q.put_nowait, event_payload)
            except Exception:
                pass

    def _write_doc(self, report_id: str, payload: dict[str, Any]) -> None:
        if not report_id:
            return
        db = self._get_firestore()
        if db is None:
            return
        try:
            db.collection("research_reports").document(report_id).set(payload, merge=True)
        except Exception as exc:
            logger.warning("Firestore update failed for %s: %s", report_id, exc)

    def _read_doc(self, report_id: str) -> dict[str, Any] | None:
        if not report_id:
            return None
        db = self._get_firestore()
        if db is None:
            return None
        try:
            snap = db.collection("research_reports").document(report_id).get()
            if getattr(snap, "exists", False):
                data = snap.to_dict()
                return data if isinstance(data, dict) else None
        except Exception as exc:
            logger.warning("Firestore hydration read failed for %s: %s", report_id, exc)
        return None

    def _hydrate_from_firestore_if_missing(self, report_id: str) -> None:
        """Hydrate prior stages, memories, and agent_events from Firestore on cold-container resume."""
        if not report_id:
            return
        with self._lock:
            already_cached = report_id in self._agent_events_by_report
        if already_cached:
            return

        doc = self._read_doc(report_id)
        if not doc:
            return

        with self._lock:
            if report_id in self._agent_events_by_report:
                return
            raw_events = doc.get("agent_events") or []
            hydrated_events: list[AgentDelegationEvent] = []
            for item in raw_events:
                try:
                    hydrated_events.append(
                        item
                        if isinstance(item, AgentDelegationEvent)
                        else AgentDelegationEvent.model_validate(item)
                    )
                except Exception:
                    pass
            self._agent_events_by_report[report_id] = hydrated_events[-MAX_AGENT_EVENTS:]

            raw_stages = doc.get("stages") or []
            if raw_stages:
                stages_map = {s.id: s for s in default_stages()}
                for item in raw_stages:
                    try:
                        st = (
                            item
                            if isinstance(item, PipelineStageStatus)
                            else PipelineStageStatus.model_validate(item)
                        )
                        stages_map[st.id] = st
                    except Exception:
                        pass
                self._stages_by_report[report_id] = stages_map

            raw_memories = doc.get("recalled_memories") or []
            if isinstance(raw_memories, list) and report_id not in self._memories_by_report:
                self._memories_by_report[report_id] = [str(m) for m in raw_memories]

            if doc.get("review_iteration") is not None and report_id not in self._review_iter_by_report:
                self._review_iter_by_report[report_id] = int(doc["review_iteration"])

    def _write_version_doc(self, report_id: str, version: int, payload: dict[str, Any]) -> None:
        if not report_id:
            return
        db = self._get_firestore()
        if db is None:
            return
        try:
            (
                db.collection("research_reports")
                .document(report_id)
                .collection("versions")
                .document(f"v{version}")
                .set(payload, merge=True)
            )
        except Exception as exc:
            logger.warning("Firestore version write failed for %s v%s: %s", report_id, version, exc)

    def _snapshot_stages(self, report_id: str) -> list[dict[str, Any]]:
        stages_map = self._stages_by_report.get(report_id)
        if not stages_map:
            return [s.model_dump() for s in default_stages()]
        return [stages_map[sid].model_dump() for sid in STAGE_ORDER]

    def _snapshot_subtopics(self, report_id: str) -> list[dict[str, Any]]:
        order = self._subtopic_order.get(report_id) or []
        sub_map = self._subtopics_by_report.get(report_id) or {}
        return [sub_map[sid].model_dump() for sid in order if sid in sub_map]

    def _snapshot_active_nodes(self, report_id: str) -> list[str]:
        return list(self._active_nodes_by_report.get(report_id) or [])

    def _snapshot_agent_events(self, report_id: str) -> list[dict[str, Any]]:
        return [e.model_dump() for e in (self._agent_events_by_report.get(report_id) or [])]

    def _append_events_locked(
        self,
        report_id: str,
        events: list[AgentDelegationEvent],
    ) -> None:
        if not events:
            return
        buf = self._agent_events_by_report.setdefault(report_id, [])
        buf.extend(events)
        if len(buf) > MAX_AGENT_EVENTS:
            del buf[:-MAX_AGENT_EVENTS]

    def get_delegation_state(self, report_id: str) -> dict[str, Any]:
        """Return a thread-safe snapshot of active_nodes, review_iteration, and agent_events."""
        with self._lock:
            return {
                "active_nodes": self._snapshot_active_nodes(report_id),
                "review_iteration": self._review_iter_by_report.get(report_id, 0),
                "agent_events": self._snapshot_agent_events(report_id),
            }

    def init_run(
        self,
        *,
        report_id: str,
        user_id: str,
        session_id: str,
        topic: str,
        depth: str,
        focus_areas: list[str],
        target_version: int = 1,
        require_plan_approval: bool = True,
    ) -> None:
        if not report_id:
            return
        now = _utc_now()
        init_event = make_agent_event(
            from_agent="user",
            to_agent="context_loader",
            node_id="context_loader",
            kind="delegate",
            label="Initialize Research Workflow",
            detail=f"Topic: {topic[:100]} ({depth})",
            status="running",
            timestamp=now,
        )
        with self._lock:
            stages = {s.id: s for s in default_stages()}
            stages["planning"].status = "running"
            stages["planning"].started_at = now
            stages["planning"].detail = "Analyzing research topic and gathering initial context"
            self._stages_by_report[report_id] = stages
            self._subtopics_by_report[report_id] = {}
            self._subtopic_order[report_id] = []
            self._memories_by_report[report_id] = []
            self._active_nodes_by_report[report_id] = ["context_loader"]
            self._review_iter_by_report[report_id] = 0
            self._agent_events_by_report[report_id] = [init_event]
            self._progress_pct_by_report[report_id] = 10
            self._current_stage_name_by_report[report_id] = "planning"
            stages_dump = self._snapshot_stages(report_id)
            active_nodes = self._snapshot_active_nodes(report_id)
            agent_events = self._snapshot_agent_events(report_id)

        payload: dict[str, Any] = {
            "report_id": report_id,
            "user_id": user_id,
            "session_id": session_id,
            "topic": topic,
            "depth": depth,
            "focus_areas": focus_areas,
            "status": "running",
            "progress_pct": 10,
            "current_stage": "Planning research strategy...",
            "stages": stages_dump,
            "subtopics": [],
            "recalled_memories": [],
            "active_nodes": active_nodes,
            "review_iteration": 0,
            "agent_events": agent_events,
            "require_plan_approval": require_plan_approval,
            "hitl_interrupt_id": None,
            "pending_plan": None,
            "approval_decision": None,
            "pending_version": target_version,
            "error": None,
            "updated_at": now,
        }
        self._write_doc(report_id, payload)
        self._notify(
            report_id,
            {
                "type": "stage",
                "report_id": report_id,
                "stage": "planning",
                "progress_pct": 10,
                "message": "Planning research strategy...",
                "stages": stages_dump,
                "subtopics": [],
                "recalled_memories": [],
                "active_nodes": active_nodes,
                "review_iteration": 0,
                "agent_events": agent_events,
            },
        )

    def update_delegation(
        self,
        *,
        report_id: str,
        set_active_nodes: list[str] | None = None,
        add_active_nodes: list[str] | None = None,
        remove_active_nodes: list[str] | None = None,
        review_iteration: int | None = None,
        events: list[AgentDelegationEvent] | None = None,
        stage: str | None = None,
        progress_pct: int | None = None,
        message: str | None = None,
    ) -> None:
        """Atomically update active_nodes, review_iteration, and agent_events."""
        if not report_id:
            return
        now = _utc_now()
        with self._lock:
            if set_active_nodes is not None:
                deduped: list[str] = []
                for nid in set_active_nodes:
                    if nid and nid not in deduped:
                        deduped.append(nid)
                self._active_nodes_by_report[report_id] = deduped
            else:
                cur = list(self._active_nodes_by_report.get(report_id) or [])
                if remove_active_nodes:
                    rm_set = set(remove_active_nodes)
                    cur = [nid for nid in cur if nid not in rm_set]
                if add_active_nodes:
                    for nid in add_active_nodes:
                        if nid and nid not in cur:
                            cur.append(nid)
                self._active_nodes_by_report[report_id] = cur

            if review_iteration is not None:
                self._review_iter_by_report[report_id] = review_iteration

            if events:
                self._append_events_locked(report_id, events)

            if stage:
                self._current_stage_name_by_report[report_id] = stage
            if progress_pct is not None:
                self._progress_pct_by_report[report_id] = progress_pct

            cur_stage = self._current_stage_name_by_report.get(report_id, "planning")
            cur_pct = self._progress_pct_by_report.get(report_id, 10)
            cur_rev = self._review_iter_by_report.get(report_id, 0)
            stages_dump = self._snapshot_stages(report_id)
            subtopics_dump = self._snapshot_subtopics(report_id)
            memories = list(self._memories_by_report.get(report_id) or [])
            active_nodes = self._snapshot_active_nodes(report_id)
            agent_events = self._snapshot_agent_events(report_id)

        update_doc: dict[str, Any] = {
            "active_nodes": active_nodes,
            "review_iteration": cur_rev,
            "agent_events": agent_events,
            "updated_at": now,
        }
        if progress_pct is not None:
            update_doc["progress_pct"] = cur_pct
        if message:
            update_doc["current_stage"] = message
        self._write_doc(report_id, update_doc)

        self._notify(
            report_id,
            {
                "type": "stage",
                "report_id": report_id,
                "stage": cur_stage,
                "progress_pct": cur_pct,
                "message": message or (events[-1].label if events else ""),
                "stages": stages_dump,
                "subtopics": subtopics_dump,
                "recalled_memories": memories,
                "active_nodes": active_nodes,
                "review_iteration": cur_rev,
                "agent_events": agent_events,
            },
        )

    def set_recalled_memories(self, report_id: str, memories: list[str]) -> None:
        if not report_id:
            return
        now = _utc_now()
        mem_event = make_agent_event(
            from_agent="memory_recaller",
            to_agent="initial_context_join",
            node_id="memory_recaller",
            kind="memory",
            label="Memory Bank Recalled",
            detail=(
                f"Loaded {len(memories)} long-term user preference(s)"
                if memories
                else "No prior long-term preferences found for this topic"
            ),
            status="completed",
            timestamp=now,
        )
        with self._lock:
            self._memories_by_report[report_id] = list(memories)
            cur_nodes = [
                n for n in (self._active_nodes_by_report.get(report_id) or []) if n != "memory_recaller"
            ]
            self._active_nodes_by_report[report_id] = cur_nodes
            self._append_events_locked(report_id, [mem_event])
            self._progress_pct_by_report[report_id] = max(
                self._progress_pct_by_report.get(report_id, 10), 15
            )
            cur_pct = self._progress_pct_by_report[report_id]
            cur_rev = self._review_iter_by_report.get(report_id, 0)
            stages_dump = self._snapshot_stages(report_id)
            subtopics_dump = self._snapshot_subtopics(report_id)
            active_nodes = self._snapshot_active_nodes(report_id)
            agent_events = self._snapshot_agent_events(report_id)

        self._write_doc(
            report_id,
            {
                "recalled_memories": list(memories),
                "active_nodes": active_nodes,
                "review_iteration": cur_rev,
                "agent_events": agent_events,
                "updated_at": now,
            },
        )
        self._notify(
            report_id,
            {
                "type": "stage",
                "report_id": report_id,
                "stage": "planning",
                "progress_pct": cur_pct,
                "message": (
                    f"Loaded {len(memories)} Memory Bank preference(s)"
                    if memories
                    else "Memory Bank context checked"
                ),
                "stages": stages_dump,
                "subtopics": subtopics_dump,
                "recalled_memories": list(memories),
                "active_nodes": active_nodes,
                "review_iteration": cur_rev,
                "agent_events": agent_events,
            },
        )

    def transition_stage(
        self,
        *,
        report_id: str,
        completed_stage: str | None,
        next_stage: str | None,
        progress_pct: int,
        message: str,
        detail: str = "",
        subtopics: list[SubTopicProgress] | None = None,
        active_nodes: list[str] | None = None,
        review_iteration: int | None = None,
        events: list[AgentDelegationEvent] | None = None,
    ) -> None:
        if not report_id:
            return
        now = _utc_now()
        with self._lock:
            stages = self._stages_by_report.setdefault(
                report_id, {s.id: s for s in default_stages()}
            )
            if completed_stage and completed_stage in stages:
                st = stages[completed_stage]
                st.status = "completed"
                st.completed_at = now
                st.duration_ms = _duration_ms_between(st.started_at, now)
            if next_stage and next_stage in stages:
                st = stages[next_stage]
                st.status = "running"
                if not st.started_at:
                    st.started_at = now
                if detail:
                    st.detail = detail
            if subtopics is not None:
                self._subtopic_order[report_id] = [s.id for s in subtopics]
                self._subtopics_by_report[report_id] = {s.id: s for s in subtopics}
            if active_nodes is not None:
                self._active_nodes_by_report[report_id] = list(dict.fromkeys(active_nodes))
            if review_iteration is not None:
                self._review_iter_by_report[report_id] = review_iteration
            if events:
                self._append_events_locked(report_id, events)

            stage_id = next_stage or completed_stage or "planning"
            self._current_stage_name_by_report[report_id] = stage_id
            self._progress_pct_by_report[report_id] = progress_pct
            cur_rev = self._review_iter_by_report.get(report_id, 0)
            stages_dump = self._snapshot_stages(report_id)
            subtopics_dump = self._snapshot_subtopics(report_id)
            memories = list(self._memories_by_report.get(report_id) or [])
            nodes_dump = self._snapshot_active_nodes(report_id)
            events_dump = self._snapshot_agent_events(report_id)

        update: dict[str, Any] = {
            "status": "running",
            "progress_pct": progress_pct,
            "current_stage": message,
            "stages": stages_dump,
            "subtopics": subtopics_dump,
            "active_nodes": nodes_dump,
            "review_iteration": cur_rev,
            "agent_events": events_dump,
            "updated_at": now,
        }
        self._write_doc(report_id, update)
        self._notify(
            report_id,
            {
                "type": "stage",
                "report_id": report_id,
                "stage": stage_id,
                "progress_pct": progress_pct,
                "message": message,
                "stages": stages_dump,
                "subtopics": subtopics_dump,
                "recalled_memories": memories,
                "active_nodes": nodes_dump,
                "review_iteration": cur_rev,
                "agent_events": events_dump,
            },
        )

    def update_subtopic(
        self,
        *,
        report_id: str,
        subtopic_id: str,
        title: str,
        status: str,
        queries: list[str] | None = None,
        sources_count: int | None = None,
        event: AgentDelegationEvent | None = None,
    ) -> None:
        if not report_id:
            return
        now = _utc_now()
        node_key = f"subtopic:{subtopic_id}"
        with self._lock:
            sub_map = self._subtopics_by_report.setdefault(report_id, {})
            order = self._subtopic_order.setdefault(report_id, [])
            if subtopic_id not in sub_map:
                sub_map[subtopic_id] = SubTopicProgress(id=subtopic_id, title=title)
                order.append(subtopic_id)
            item = sub_map[subtopic_id]
            item.status = status  # type: ignore[assignment]
            if status == "running" and not item.started_at:
                item.started_at = now
            if status in ("completed", "failed"):
                item.completed_at = now
                item.duration_ms = _duration_ms_between(item.started_at, now)
            if queries is not None:
                item.queries = list(queries)
            if sources_count is not None:
                item.sources_count = sources_count

            # Thread-safe add/remove of ONLY this subtopic's node ID so sibling workers are never clobbered
            cur_nodes = list(self._active_nodes_by_report.get(report_id) or [])
            if status == "running":
                if node_key not in cur_nodes:
                    cur_nodes.append(node_key)
            elif status in ("completed", "failed"):
                cur_nodes = [n for n in cur_nodes if n != node_key]
            self._active_nodes_by_report[report_id] = cur_nodes

            if event is not None:
                self._append_events_locked(report_id, [event])

            total = max(1, len(order))
            done = sum(1 for sid in order if sub_map[sid].status in ("completed", "failed"))
            # Parallel research spans progress_pct 25..62
            progress_pct = 25 + int((done / total) * 37)
            self._progress_pct_by_report[report_id] = progress_pct
            self._current_stage_name_by_report[report_id] = "researching"
            cur_rev = self._review_iter_by_report.get(report_id, 0)
            subtopics_dump = self._snapshot_subtopics(report_id)
            stages_dump = self._snapshot_stages(report_id)
            memories = list(self._memories_by_report.get(report_id) or [])
            nodes_dump = self._snapshot_active_nodes(report_id)
            events_dump = self._snapshot_agent_events(report_id)
            item_dump = item.model_dump()

        stage_msg = f"Researching sub-topics ({done}/{total} complete)..."
        self._write_doc(
            report_id,
            {
                "progress_pct": progress_pct,
                "current_stage": stage_msg,
                "subtopics": subtopics_dump,
                "active_nodes": nodes_dump,
                "review_iteration": cur_rev,
                "agent_events": events_dump,
                "updated_at": now,
            },
        )
        self._notify(
            report_id,
            {
                "type": "subtopic_update",
                "report_id": report_id,
                "stage": "researching",
                "progress_pct": progress_pct,
                "message": stage_msg,
                "subtopic": item_dump,
                "subtopics": subtopics_dump,
                "stages": stages_dump,
                "recalled_memories": memories,
                "active_nodes": nodes_dump,
                "review_iteration": cur_rev,
                "agent_events": events_dump,
            },
        )

    def upload_pdf(
        self,
        *,
        report_id: str,
        version: int,
        pdf_bytes: bytes,
    ) -> tuple[str | None, str | None]:
        """Upload PDF to GCS if configured, otherwise persist locally in dev artifacts dir."""
        effective_id = report_id or "local_report"
        object_path = f"reports/{effective_id}/v{version}/report.pdf"

        storage_client = self._get_storage()
        if storage_client is not None and self._settings.reports_bucket_name:
            try:
                bucket = storage_client.bucket(self._settings.reports_bucket_name)
                blob = bucket.blob(object_path)
                blob.upload_from_string(pdf_bytes, content_type="application/pdf")
                gcs_uri = f"gs://{self._settings.reports_bucket_name}/{object_path}"
                return gcs_uri, None
            except Exception as exc:
                logger.warning("GCS PDF upload failed, writing locally: %s", exc)

        local_dir = Path(self._settings.local_artifacts_dir) / "reports" / effective_id / f"v{version}"
        local_dir.mkdir(parents=True, exist_ok=True)
        local_path = local_dir / "report.pdf"
        local_path.write_bytes(pdf_bytes)
        return None, str(local_path)

    def complete_run(
        self,
        *,
        report_id: str,
        version: int,
        amendment_prompt: str | None,
        report: InfographicReport,
        review_summary: ReviewSummary,
        telemetry: RunTelemetry,
        pdf_gcs_uri: str | None,
        pdf_local_path: str | None,
        pdf_available: bool,
        recalled_memories: list[str],
    ) -> None:
        if not report_id:
            return
        now = _utc_now()
        done_event = make_agent_event(
            from_agent="publisher",
            to_agent="user",
            node_id="publisher",
            kind="publish",
            label=f"Published Report v{version}",
            detail=(
                f"{len(report.charts)} charts · {len(report.kpis)} KPIs · "
                f"{len(report.sources)} verified sources · PDF ready"
            ),
            status="completed",
            timestamp=now,
        )
        with self._lock:
            stages = self._stages_by_report.setdefault(
                report_id, {s.id: s for s in default_stages()}
            )
            for sid in STAGE_ORDER:
                st = stages[sid]
                if st.status != "completed":
                    st.status = "completed"
                    st.completed_at = st.completed_at or now
                    st.duration_ms = st.duration_ms or _duration_ms_between(st.started_at, now) or 0
            self._active_nodes_by_report[report_id] = []
            self._review_iter_by_report[report_id] = review_summary.iterations
            self._append_events_locked(report_id, [done_event])
            stages_dump = self._snapshot_stages(report_id)
            subtopics_dump = self._snapshot_subtopics(report_id)
            events_dump = self._snapshot_agent_events(report_id)

        report_dump = report.model_dump()
        review_dump = review_summary.model_dump()
        telemetry_dump = telemetry.model_dump()

        version_doc = {
            "report_id": report_id,
            "version": version,
            "amendment_prompt": amendment_prompt,
            "report": report_dump,
            "review_summary": review_dump,
            "telemetry": telemetry_dump,
            "pdf_gcs_uri": pdf_gcs_uri,
            "pdf_local_path": pdf_local_path,
            "pdf_available": pdf_available,
            "created_at": now,
        }
        self._write_version_doc(report_id, version, version_doc)

        root_doc = {
            "title": report.title,
            "category": report.category,
            "status": "completed",
            "progress_pct": 100,
            "current_stage": "Completed",
            "stages": stages_dump,
            "subtopics": subtopics_dump,
            "recalled_memories": recalled_memories,
            "active_nodes": [],
            "review_iteration": review_summary.iterations,
            "agent_events": events_dump,
            "current_version": version,
            "pending_version": None,
            "report": report_dump,
            "review_summary": review_dump,
            "telemetry": telemetry_dump,
            "pdf_gcs_uri": pdf_gcs_uri,
            "pdf_local_path": pdf_local_path,
            "pdf_available": pdf_available,
            "total_tokens": telemetry.total_tokens,
            "total_duration_ms": telemetry.total_duration_ms,
            "sources_count": len(report.sources),
            "trace_id": telemetry.trace_id,
            "error": None,
            "updated_at": now,
        }
        self._write_doc(report_id, root_doc)
        self._notify(
            report_id,
            {
                "type": "completed",
                "report_id": report_id,
                "version": version,
                "trace_id": telemetry.trace_id,
                "report": report_dump,
                "review_summary": review_dump,
                "telemetry": telemetry_dump,
                "pdf_gcs_uri": pdf_gcs_uri,
                "pdf_available": pdf_available,
                "active_nodes": [],
                "review_iteration": review_summary.iterations,
                "agent_events": events_dump,
            },
        )

    def fail_run(self, *, report_id: str, error_message: str) -> None:
        if not report_id:
            return
        now = _utc_now()
        with self._lock:
            stages = self._stages_by_report.setdefault(
                report_id, {s.id: s for s in default_stages()}
            )
            for sid in STAGE_ORDER:
                if stages[sid].status == "running":
                    stages[sid].status = "failed"
                    stages[sid].completed_at = now
                    stages[sid].detail = error_message[:200]
            prev_nodes = list(self._active_nodes_by_report.get(report_id) or [])
            failed_node = prev_nodes[0] if prev_nodes else "workflow"
            fail_event = make_agent_event(
                from_agent=failed_node,
                to_agent="user",
                node_id=failed_node,
                kind="publish",
                label="Research Run Failed",
                detail=error_message[:200],
                status="failed",
                timestamp=now,
            )
            self._active_nodes_by_report[report_id] = []
            self._append_events_locked(report_id, [fail_event])
            cur_rev = self._review_iter_by_report.get(report_id, 0)
            stages_dump = self._snapshot_stages(report_id)
            events_dump = self._snapshot_agent_events(report_id)

        self._write_doc(
            report_id,
            {
                "status": "failed",
                "current_stage": "Failed",
                "stages": stages_dump,
                "active_nodes": [],
                "review_iteration": cur_rev,
                "agent_events": events_dump,
                "pending_version": None,
                "error": error_message[:500],
                "updated_at": now,
            },
        )
        self._notify(
            report_id,
            {
                "type": "error",
                "report_id": report_id,
                "error": error_message[:500],
                "active_nodes": [],
                "review_iteration": cur_rev,
                "agent_events": events_dump,
            },
        )

    def pause_for_approval(
        self,
        *,
        report_id: str,
        session_id: str,
        interrupt_id: str,
        invocation_id: str,
        pending_plan: dict[str, Any],
    ) -> None:
        """Persist HITL awaiting_approval state and emit NDJSON pause event."""
        if not report_id:
            return
        now = _utc_now()
        subtopics_count = len(pending_plan.get("subtopics") or [])
        evt = make_agent_event(
            from_agent="planner",
            to_agent="plan_approval_gate",
            node_id="plan_approval_gate",
            kind="approval",
            label="Awaiting Human Plan Confirmation",
            detail=f"Proposed {subtopics_count} parallel research sub-topics — waiting for your approval",
            status="running",
            timestamp=now,
        )
        with self._lock:
            self._active_nodes_by_report[report_id] = ["plan_approval_gate"]
            self._progress_pct_by_report[report_id] = 24
            self._current_stage_name_by_report[report_id] = "planning"
            self._append_events_locked(report_id, [evt])
            cur_rev = self._review_iter_by_report.get(report_id, 0)
            stages_dump = self._snapshot_stages(report_id)
            subtopics_dump = self._snapshot_subtopics(report_id)
            memories = list(self._memories_by_report.get(report_id) or [])
            events_dump = self._snapshot_agent_events(report_id)

        self._write_doc(
            report_id,
            {
                "status": "awaiting_approval",
                "progress_pct": 24,
                "current_stage": "Awaiting your plan confirmation...",
                "require_plan_approval": True,
                "hitl_interrupt_id": interrupt_id,
                "hitl_invocation_id": invocation_id,
                "pending_plan": pending_plan,
                "stages": stages_dump,
                "active_nodes": ["plan_approval_gate"],
                "review_iteration": cur_rev,
                "agent_events": events_dump,
                "updated_at": now,
            },
        )
        self._notify(
            report_id,
            {
                "type": "awaiting_approval",
                "report_id": report_id,
                "session_id": session_id,
                "interrupt_id": interrupt_id,
                "invocation_id": invocation_id,
                "pending_plan": pending_plan,
                "stage": "planning",
                "progress_pct": 24,
                "message": "Awaiting your plan confirmation...",
                "stages": stages_dump,
                "subtopics": subtopics_dump,
                "recalled_memories": memories,
                "active_nodes": ["plan_approval_gate"],
                "review_iteration": cur_rev,
                "agent_events": events_dump,
            },
        )

    def record_plan_approved(
        self,
        *,
        report_id: str,
        notes: str = "",
        edited: bool = False,
        subtopics_count: int = 0,
    ) -> None:
        """Record user HITL approval decision and resume pipeline."""
        if not report_id:
            return
        self._hydrate_from_firestore_if_missing(report_id)
        now = _utc_now()
        decision_doc = {
            "approved": True,
            "notes": notes,
            "edited": edited,
            "decided_at": now,
        }
        detail_bits = [f"{subtopics_count} sub-topic(s) confirmed"]
        if edited:
            detail_bits.append("edited by user")
        if notes:
            detail_bits.append(f"notes: {notes[:80]}")
        evt = make_agent_event(
            from_agent="plan_approval_gate",
            to_agent="split_subtopics",
            node_id="plan_approval_gate",
            kind="approval",
            label="Research Plan Approved by User",
            detail=" · ".join(detail_bits),
            status="completed",
            timestamp=now,
        )
        with self._lock:
            self._append_events_locked(report_id, [evt])
            cur_rev = self._review_iter_by_report.get(report_id, 0)
            events_dump = self._snapshot_agent_events(report_id)

        self._write_doc(
            report_id,
            {
                "status": "running",
                "approval_decision": decision_doc,
                "agent_events": events_dump,
                "review_iteration": cur_rev,
                "updated_at": now,
            },
        )

    def cancel_run(
        self,
        *,
        report_id: str,
        notes: str = "",
    ) -> None:
        """Mark a paused HITL research run as cancelled by user."""
        if not report_id:
            return
        self._hydrate_from_firestore_if_missing(report_id)
        now = _utc_now()
        decision_doc = {
            "approved": False,
            "notes": notes,
            "edited": False,
            "decided_at": now,
        }
        evt = make_agent_event(
            from_agent="plan_approval_gate",
            to_agent="user",
            node_id="plan_approval_gate",
            kind="approval",
            label="Research Plan Cancelled by User",
            detail=notes[:160] if notes else "User cancelled before launching parallel sub-agents",
            status="failed",
            timestamp=now,
        )
        with self._lock:
            self._active_nodes_by_report[report_id] = []
            self._append_events_locked(report_id, [evt])
            cur_rev = self._review_iter_by_report.get(report_id, 0)
            stages_dump = self._snapshot_stages(report_id)
            events_dump = self._snapshot_agent_events(report_id)

        self._write_doc(
            report_id,
            {
                "status": "cancelled",
                "current_stage": "Cancelled by user",
                "stages": stages_dump,
                "active_nodes": [],
                "review_iteration": cur_rev,
                "agent_events": events_dump,
                "approval_decision": decision_doc,
                "pending_version": None,
                "updated_at": now,
            },
        )
        self._notify(
            report_id,
            {
                "type": "cancelled",
                "report_id": report_id,
                "status": "cancelled",
                "active_nodes": [],
                "review_iteration": cur_rev,
                "agent_events": events_dump,
            },
        )
