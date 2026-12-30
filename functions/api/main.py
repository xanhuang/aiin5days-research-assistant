"""Public REST BFF Cloud Function (2nd gen) for Deep Research Assistant.

Entrypoint for Cloud Functions 2nd gen: `api`
Served behind Firebase Hosting `/api/**` rewrites (preserving `/api/...` paths)
and locally via `dev_server.py`.
"""

from __future__ import annotations

import uuid
from typing import Any

import functions_framework
from flask import Flask, Request, Response, g, jsonify, request
from opentelemetry import trace

try:
    from .config import ApiConfig
    from .demo_data import initial_stages
    from .observability import ObservabilityService
    from .pii_redactor import PiiRedactor
    from .storage import (
        GcpResearchStore,
        LocalResearchStore,
        ResearchStore,
        slugify_filename,
    )
    from .telemetry import (
        StructuredLogger,
        build_parent_context,
        configure_tracing,
        current_trace_ids,
        format_traceparent,
        utc_now_iso,
    )
except ImportError:
    from config import ApiConfig  # type: ignore[no-redef]
    from demo_data import initial_stages  # type: ignore[no-redef]
    from observability import ObservabilityService  # type: ignore[no-redef]
    from pii_redactor import PiiRedactor  # type: ignore[no-redef]
    from storage import (  # type: ignore[no-redef]
        GcpResearchStore,
        LocalResearchStore,
        ResearchStore,
        slugify_filename,
    )
    from telemetry import (  # type: ignore[no-redef]
        StructuredLogger,
        build_parent_context,
        configure_tracing,
        current_trace_ids,
        format_traceparent,
        utc_now_iso,
    )


VALID_DEPTHS = {"standard", "comprehensive"}


def create_app(
    *,
    config: ApiConfig | None = None,
    store: ResearchStore | None = None,
) -> Flask:
    """Application factory for the Research Assistant REST API."""
    cfg = config or ApiConfig.from_env()
    redactor = PiiRedactor(
        project_id=cfg.project_id,
        enable_cloud_dlp=cfg.enable_cloud_dlp,
    )
    logger = StructuredLogger("research-api", cfg.project_id, redactor=redactor)
    tracer = configure_tracing(
        "research-api",
        cfg.project_id,
        enable_gcp_export=cfg.enable_cloud_trace,
    )

    if store is None:
        store = (
            LocalResearchStore(seed=True, redactor=redactor)
            if cfg.local_dev_mode
            else GcpResearchStore(cfg, logger, redactor=redactor)
        )

    obs = ObservabilityService(cfg, store, logger, redactor=redactor)

    flask_app = Flask(__name__)
    flask_app.config["API_CONFIG"] = cfg
    flask_app.config["STORE"] = store
    flask_app.config["OBSERVABILITY"] = obs
    flask_app.config["LOGGER"] = logger
    flask_app.config["REDACTOR"] = redactor

    # ------------------------------------------------------------------
    # CORS + Distributed Trace Context Middleware
    # ------------------------------------------------------------------
    @flask_app.before_request
    def _before_request() -> Response | None:
        if request.method == "OPTIONS":
            return Response(status=204)

        parent_ctx = build_parent_context(request.headers)
        span_cm = tracer.start_as_current_span(
            f"{request.method} {request.path}",
            context=parent_ctx,
            kind=trace.SpanKind.SERVER,
        )
        span = span_cm.__enter__()
        span.set_attribute("http.method", request.method)
        span.set_attribute("http.target", request.path)
        g._otel_span_cm = span_cm
        g._otel_span = span
        tid, sid = current_trace_ids()
        g.trace_id = tid
        g.span_id = sid
        return None

    @flask_app.after_request
    def _after_request(response: Response) -> Response:
        origin = request.headers.get("Origin")
        allow_cfg = cfg.cors_allow_origins
        if allow_cfg == "*":
            response.headers["Access-Control-Allow-Origin"] = origin or "*"
            if origin:
                response.headers["Vary"] = "Origin"
        else:
            allowed = {o.strip() for o in allow_cfg.split(",") if o.strip()}
            if origin and origin in allowed:
                response.headers["Access-Control-Allow-Origin"] = origin
                response.headers["Vary"] = "Origin"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = (
            "Content-Type, Authorization, X-Requested-With, traceparent, tracestate, X-User-Id"
        )
        response.headers["Access-Control-Expose-Headers"] = "Content-Disposition, X-Trace-Id"
        response.headers["Access-Control-Max-Age"] = "3600"

        trace_id = getattr(g, "trace_id", None)
        if trace_id:
            response.headers["X-Trace-Id"] = trace_id

        span = getattr(g, "_otel_span", None)
        span_cm = getattr(g, "_otel_span_cm", None)
        if span is not None:
            span.set_attribute("http.status_code", response.status_code)
        if span_cm is not None:
            span_cm.__exit__(None, None, None)
            g._otel_span_cm = None
            g._otel_span = None
        return response

    @flask_app.errorhandler(404)
    def _handle_404(_err: Any) -> tuple[Response, int]:
        return jsonify({"error": "Not found", "status": 404}), 404

    @flask_app.errorhandler(405)
    def _handle_405(_err: Any) -> tuple[Response, int]:
        return jsonify({"error": "Method not allowed", "status": 405}), 405

    @flask_app.errorhandler(Exception)
    def _handle_exception(err: Exception) -> tuple[Response, int]:
        logger.error(
            "Unhandled API error",
            path=request.path,
            method=request.method,
            error=str(err),
        )
        return jsonify({"error": "Internal server error", "detail": str(err)}), 500

    # ------------------------------------------------------------------
    # 1. GET /api/health
    # ------------------------------------------------------------------
    @flask_app.route("/api/health", methods=["GET"])
    @flask_app.route("/health", methods=["GET"])
    def health() -> tuple[Response, int]:
        return (
            jsonify(
                {
                    "status": "ok",
                    "project_id": cfg.project_id,
                    "region": cfg.region,
                    "agent_runtime_configured": cfg.agent_runtime_configured,
                    "mode": cfg.mode,
                    "dlp_enabled": cfg.enable_cloud_dlp,
                    "pii_redaction_engine": redactor.active_engine,
                    "timestamp": utc_now_iso(),
                }
            ),
            200,
        )

    # ------------------------------------------------------------------
    # 2. POST /api/research
    # ------------------------------------------------------------------
    @flask_app.route("/api/research", methods=["POST"])
    def start_research() -> tuple[Response, int]:
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"error": "Request body must be valid JSON"}), 400

        topic = str(body.get("topic") or "").strip()
        if not topic:
            return jsonify({"error": "Field 'topic' is required and cannot be empty"}), 400
        if len(topic) > 1000:
            return jsonify({"error": "Field 'topic' must be <= 1000 characters"}), 400

        user_id = str(body.get("user_id") or "default-researcher").strip() or "default-researcher"
        depth = str(body.get("depth") or "standard").strip().lower()
        if depth not in VALID_DEPTHS:
            return (
                jsonify({"error": f"Field 'depth' must be one of: {', '.join(sorted(VALID_DEPTHS))}"}),
                400,
            )

        raw_focus = body.get("focus_areas")
        focus_areas: list[str] = []
        if raw_focus is not None:
            if not isinstance(raw_focus, list) or not all(isinstance(x, str) for x in raw_focus):
                return jsonify({"error": "Field 'focus_areas' must be a list of strings"}), 400
            focus_areas = [x.strip() for x in raw_focus if x.strip()][:10]

        raw_approval = body.get("require_plan_approval", True)
        if not isinstance(raw_approval, bool):
            return jsonify({"error": "Field 'require_plan_approval' must be a boolean"}), 400
        require_plan_approval = raw_approval

        report_id = f"rep_{uuid.uuid4().hex[:12]}"
        session_id = f"sess-{uuid.uuid4().hex[:16]}"
        trace_id, span_id = current_trace_ids()
        traceparent = format_traceparent(trace_id, span_id)
        now = utc_now_iso()

        initial_doc: dict[str, Any] = {
            "report_id": report_id,
            "user_id": user_id,
            "session_id": session_id,
            "topic": topic,
            "depth": depth,
            "focus_areas": focus_areas,
            "require_plan_approval": require_plan_approval,
            "hitl_interrupt_id": None,
            "pending_plan": None,
            "approval_decision": None,
            "title": topic,
            "subtitle": "Initializing deep research workflow...",
            "category": "Research",
            "status": "queued",
            "progress_pct": 5,
            "current_stage": "Queued for research...",
            "stages": initial_stages(),
            "subtopics": [],
            "recalled_memories": [],
            "active_nodes": [],
            "review_iteration": 0,
            "agent_events": [],
            "current_version": 1,
            "report": None,
            "review_summary": None,
            "pdf_available": False,
            "pdf_gcs_uri": None,
            "trace_id": trace_id,
            "telemetry": {
                "trace_id": trace_id,
                "model": cfg.gemini_model_id,
                "total_duration_ms": 0,
                "total_input_tokens": 0,
                "total_output_tokens": 0,
                "total_tokens": 0,
                "spans": [],
            },
            "total_tokens": 0,
            "total_input_tokens": 0,
            "total_output_tokens": 0,
            "total_duration_ms": 0,
            "sources_count": 0,
            "review_iterations": 0,
            "estimated_cost_usd": 0.0,
            "error": None,
            "created_at": now,
            "updated_at": now,
        }

        store.create_report(initial_doc)

        worker_payload = {
            "report_id": report_id,
            "user_id": user_id,
            "session_id": session_id,
            "topic": topic,
            "depth": depth,
            "focus_areas": focus_areas,
            "require_plan_approval": require_plan_approval,
            "mode": "new",
            "amendment_instruction": None,
            "target_version": 1,
        }
        try:
            store.enqueue_worker_task(worker_payload, traceparent)
        except Exception as exc:
            logger.error(
                "Failed to enqueue research worker task",
                report_id=report_id,
                error=str(exc),
            )
            store.update_report(
                report_id,
                {
                    "status": "failed",
                    "error": f"Failed to enqueue worker task: {exc}",
                    "updated_at": utc_now_iso(),
                },
            )
            return jsonify({"error": "Failed to dispatch research job", "detail": str(exc)}), 502

        logger.info(
            "Queued new research report",
            report_id=report_id,
            session_id=session_id,
            user_id=user_id,
            depth=depth,
            require_plan_approval=require_plan_approval,
            topic=topic[:120],
        )
        return (
            jsonify(
                {
                    "report_id": report_id,
                    "session_id": session_id,
                    "status": "queued",
                    "require_plan_approval": require_plan_approval,
                    "trace_id": trace_id,
                }
            ),
            202,
        )

    # ------------------------------------------------------------------
    # 2b. POST /api/reports/<report_id>/approve (HITL Plan Approval Gate)
    # ------------------------------------------------------------------
    @flask_app.route("/api/reports/<report_id>/approve", methods=["POST"])
    def approve_report_plan(report_id: str) -> tuple[Response, int]:
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"error": "Request body must be valid JSON"}), 400

        approved = body.get("approved")
        if not isinstance(approved, bool):
            return jsonify({"error": "Field 'approved' is required and must be a boolean"}), 400

        existing = store.get_report(report_id)
        if existing is None:
            return jsonify({"error": f"Report '{report_id}' not found"}), 404

        if existing.get("status") != "awaiting_approval":
            return (
                jsonify(
                    {
                        "error": (
                            f"Report '{report_id}' is in status '{existing.get('status')}', "
                            "not 'awaiting_approval'"
                        )
                    }
                ),
                409,
            )

        notes_raw = body.get("notes")
        notes = str(notes_raw).strip()[:2000] if isinstance(notes_raw, str) and notes_raw.strip() else ""
        if notes:
            notes = redactor.redact_text(notes).text

        now = utc_now_iso()
        events = list(existing.get("agent_events") or [])
        user_id = str(body.get("user_id") or existing.get("user_id") or "default-researcher").strip()

        if not approved:
            decision = {
                "approved": False,
                "notes": notes or None,
                "edited": False,
                "decided_at": now,
            }
            events.append(
                {
                    "id": f"evt_hitl_{uuid.uuid4().hex[:8]}",
                    "timestamp": now,
                    "from_agent": "human_reviewer",
                    "to_agent": "plan_approval_gate",
                    "node_id": "plan_approval_gate",
                    "kind": "approval",
                    "label": "Research Plan Cancelled by User",
                    "detail": notes or "User declined to proceed with the proposed research plan",
                    "status": "failed",
                }
            )
            store.update_report(
                report_id,
                {
                    "status": "cancelled",
                    "current_stage": "Research plan cancelled by user",
                    "active_nodes": [],
                    "approval_decision": decision,
                    "agent_events": events[-40:],
                    "updated_at": now,
                },
            )
            logger.info(
                "User cancelled research plan at HITL gate",
                report_id=report_id,
                user_id=user_id,
            )
            return jsonify({"report_id": report_id, "status": "cancelled"}), 200

        # Approved: normalize optional user-edited subtopics
        existing_plan = (
            dict(existing.get("pending_plan"))
            if isinstance(existing.get("pending_plan"), dict)
            else {}
        )
        raw_subtopics = body.get("subtopics")
        edited = bool(notes)
        final_subtopics: list[dict[str, Any]]
        if raw_subtopics is not None:
            if not isinstance(raw_subtopics, list) or len(raw_subtopics) == 0:
                return jsonify({"error": "Field 'subtopics' must be a non-empty list"}), 400
            final_subtopics = []
            for idx, item in enumerate(raw_subtopics[:6]):
                if not isinstance(item, dict) or not str(item.get("title") or "").strip():
                    return (
                        jsonify({"error": f"Subtopic at index {idx} must have a non-empty 'title'"}),
                        400,
                    )
                sub_title = redactor.redact_text(str(item["title"]).strip()).text
                sub_id = str(item.get("id") or f"sub_{idx + 1}").strip() or f"sub_{idx + 1}"
                raw_qs = item.get("research_questions")
                questions = (
                    [
                        redactor.redact_text(str(q).strip()).text
                        for q in raw_qs
                        if isinstance(q, str) and q.strip()
                    ]
                    if isinstance(raw_qs, list)
                    else []
                )
                raw_metrics = item.get("key_metrics_to_find")
                metrics = (
                    [str(m).strip() for m in raw_metrics if isinstance(m, str) and m.strip()]
                    if isinstance(raw_metrics, list)
                    else []
                )
                final_subtopics.append(
                    {
                        "id": sub_id,
                        "title": sub_title,
                        "research_questions": questions,
                        "suggested_visual_type": str(item.get("suggested_visual_type") or "bar"),
                        "key_metrics_to_find": metrics,
                    }
                )
            edited = True
        else:
            final_subtopics = list(existing_plan.get("subtopics") or [])

        updated_plan = {
            **existing_plan,
            "subtopics": final_subtopics,
        }
        decision = {
            "approved": True,
            "notes": notes or None,
            "edited": edited,
            "decided_at": now,
        }
        interrupt_id = str(
            existing.get("hitl_interrupt_id") or f"approve_plan_{report_id}"
        )
        events.append(
            {
                "id": f"evt_hitl_{uuid.uuid4().hex[:8]}",
                "timestamp": now,
                "from_agent": "human_reviewer",
                "to_agent": "plan_approval_gate",
                "node_id": "plan_approval_gate",
                "kind": "approval",
                "label": "Research Plan Approved by User",
                "detail": (
                    f"Approved {len(final_subtopics)} sub-topics"
                    + (f" with steering notes: {notes[:120]}" if notes else "")
                ),
                "status": "completed",
            }
        )

        trace_id, span_id = current_trace_ids()
        traceparent = format_traceparent(trace_id, span_id)
        session_id = str(existing.get("session_id") or f"sess-{uuid.uuid4().hex[:16]}").replace("_", "-").lower()
        target_version = int(existing.get("pending_version") or existing.get("current_version") or 1)

        store.update_report(
            report_id,
            {
                "status": "researching",
                "progress_pct": max(28, int(existing.get("progress_pct") or 26)),
                "current_stage": "Plan approved — launching parallel sub-agents...",
                "pending_plan": updated_plan,
                "approval_decision": decision,
                "agent_events": events[-40:],
                "trace_id": trace_id,
                "error": None,
                "updated_at": now,
            },
        )

        resume_payload = {
            "approved": True,
            "subtopics": final_subtopics,
            "notes": notes,
            "pending_plan": updated_plan,
        }
        worker_payload = {
            "report_id": report_id,
            "user_id": user_id,
            "session_id": session_id,
            "topic": existing.get("topic", ""),
            "depth": existing.get("depth", "standard"),
            "focus_areas": existing.get("focus_areas") or [],
            "require_plan_approval": True,
            "mode": "resume",
            "interrupt_id": interrupt_id,
            "resume_payload": resume_payload,
            "amendment_instruction": existing.get("amendment_instruction"),
            "target_version": target_version,
        }
        try:
            store.enqueue_worker_task(worker_payload, traceparent)
        except Exception as exc:
            logger.error(
                "Failed to enqueue HITL resume worker task",
                report_id=report_id,
                interrupt_id=interrupt_id,
                error=str(exc),
            )
            store.update_report(
                report_id,
                {
                    "status": "failed",
                    "active_nodes": [],
                    "error": f"Failed to dispatch resumed research job: {exc}",
                    "updated_at": utc_now_iso(),
                },
            )
            return jsonify({"error": "Failed to resume research job", "detail": str(exc)}), 502

        logger.info(
            "Approved HITL research plan and resumed worker",
            report_id=report_id,
            interrupt_id=interrupt_id,
            subtopics_count=len(final_subtopics),
            edited=edited,
        )
        return (
            jsonify(
                {
                    "report_id": report_id,
                    "status": "researching",
                    "resumed": True,
                    "trace_id": trace_id,
                }
            ),
            202,
        )

    # ------------------------------------------------------------------
    # 3. POST /api/reports/<report_id>/amend
    # ------------------------------------------------------------------
    @flask_app.route("/api/reports/<report_id>/amend", methods=["POST"])
    def amend_report(report_id: str) -> tuple[Response, int]:
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify({"error": "Request body must be valid JSON"}), 400

        instruction = str(body.get("instruction") or "").strip()
        if not instruction:
            return jsonify({"error": "Field 'instruction' is required and cannot be empty"}), 400
        if len(instruction) > 2000:
            return jsonify({"error": "Field 'instruction' must be <= 2000 characters"}), 400

        existing = store.get_report(report_id)
        if existing is None:
            return jsonify({"error": f"Report '{report_id}' not found"}), 404

        if existing.get("status") in {"queued", "running", "researching", "awaiting_approval"}:
            return (
                jsonify({"error": "Report is currently running; wait for completion before amending"}),
                409,
            )

        current_version = int(existing.get("current_version", 1))
        target_version = current_version + 1
        user_id = str(body.get("user_id") or existing.get("user_id") or "default-researcher").strip()
        raw_session_id = str(existing.get("session_id") or f"sess-{uuid.uuid4().hex[:16]}").strip()
        session_id = raw_session_id.replace("_", "-").lower()
        trace_id, span_id = current_trace_ids()
        traceparent = format_traceparent(trace_id, span_id)
        now = utc_now_iso()

        # Ensure prior version snapshot exists before overwriting active status
        if store.get_version(report_id, current_version) is None and existing.get("report"):
            store.save_version(
                report_id,
                current_version,
                {
                    "version": current_version,
                    "amendment_prompt": existing.get("amendment_instruction"),
                    "report": existing["report"],
                    "review_summary": existing.get("review_summary"),
                    "pdf_available": bool(existing.get("pdf_available", False)),
                    "pdf_gcs_uri": existing.get("pdf_gcs_uri"),
                    "trace_id": existing.get("trace_id"),
                    "telemetry": existing.get("telemetry"),
                    "created_at": existing.get("updated_at") or existing.get("created_at", now),
                },
            )

        store.update_report(
            report_id,
            {
                "status": "queued",
                "progress_pct": 5,
                "current_stage": "Preparing amendment...",
                "stages": initial_stages(),
                "subtopics": [],
                "active_nodes": [],
                "review_iteration": 0,
                "agent_events": [],
                "hitl_interrupt_id": None,
                "pending_plan": None,
                "approval_decision": None,
                "pending_version": target_version,
                "amendment_instruction": instruction,
                "trace_id": trace_id,
                "error": None,
                "updated_at": now,
            },
        )

        worker_payload = {
            "report_id": report_id,
            "user_id": user_id,
            "session_id": session_id,
            "topic": existing.get("topic", ""),
            "depth": existing.get("depth", "standard"),
            "focus_areas": existing.get("focus_areas") or [],
            "mode": "amend",
            "amendment_instruction": instruction,
            "target_version": target_version,
        }
        try:
            store.enqueue_worker_task(worker_payload, traceparent)
        except Exception as exc:
            logger.error(
                "Failed to enqueue amendment worker task",
                report_id=report_id,
                target_version=target_version,
                error=str(exc),
            )
            store.update_report(
                report_id,
                {
                    "status": "failed",
                    "error": f"Failed to enqueue amendment task: {exc}",
                    "updated_at": utc_now_iso(),
                },
            )
            return jsonify({"error": "Failed to dispatch amendment job", "detail": str(exc)}), 502

        logger.info(
            "Queued report amendment",
            report_id=report_id,
            target_version=target_version,
            user_id=user_id,
        )
        return (
            jsonify(
                {
                    "report_id": report_id,
                    "target_version": target_version,
                    "status": "queued",
                    "trace_id": trace_id,
                }
            ),
            202,
        )

    # ------------------------------------------------------------------
    # 4. GET /api/reports
    # ------------------------------------------------------------------
    @flask_app.route("/api/reports", methods=["GET"])
    def list_reports() -> tuple[Response, int]:
        user_id = request.args.get("user_id")
        try:
            limit = int(request.args.get("limit", "30"))
        except ValueError:
            return jsonify({"error": "Query parameter 'limit' must be an integer"}), 400
        limit = max(1, min(limit, 100))

        reports = store.list_reports(user_id=user_id, limit=limit)
        return jsonify({"reports": reports, "count": len(reports)}), 200

    # ------------------------------------------------------------------
    # 5. GET /api/reports/<report_id>
    # ------------------------------------------------------------------
    @flask_app.route("/api/reports/<report_id>", methods=["GET"])
    def get_report(report_id: str) -> tuple[Response, int]:
        doc = store.get_report(report_id)
        if doc is None:
            return jsonify({"error": f"Report '{report_id}' not found"}), 404

        versions = store.list_versions(report_id)
        if not versions and doc.get("report") is not None:
            versions = [
                {
                    "version": int(doc.get("current_version", 1)),
                    "amendment_prompt": doc.get("amendment_instruction"),
                    "created_at": doc.get("updated_at") or doc.get("created_at", ""),
                    "pdf_available": bool(doc.get("pdf_available", False)),
                    "review_summary": doc.get("review_summary"),
                }
            ]
        doc["versions"] = versions
        # Ensure subtopics carry both `sources_found` (frontend) and `sources_count` (agent)
        normalized_subtopics = []
        for st in doc.get("subtopics") or []:
            if isinstance(st, dict):
                count = int(st.get("sources_found") if st.get("sources_found") is not None else st.get("sources_count") or 0)
                normalized_subtopics.append({**st, "sources_found": count, "sources_count": count})
        doc["subtopics"] = normalized_subtopics
        raw_active = doc.get("active_nodes")
        doc["active_nodes"] = [str(n) for n in raw_active] if isinstance(raw_active, list) else []
        raw_rev_iter = doc.get("review_iteration")
        if raw_rev_iter is None:
            raw_rev_iter = doc.get("review_iterations") or (doc.get("review_summary") or {}).get("iterations") or 0
        doc["review_iteration"] = int(raw_rev_iter)
        raw_events = doc.get("agent_events")
        doc["agent_events"] = list(raw_events)[-40:] if isinstance(raw_events, list) else []
        doc.setdefault("require_plan_approval", False)
        doc.setdefault("hitl_interrupt_id", None)
        doc.setdefault("pending_plan", None)
        doc.setdefault("approval_decision", None)
        return jsonify(doc), 200

    # ------------------------------------------------------------------
    # 6. GET /api/reports/<report_id>/versions/<int:version>
    # ------------------------------------------------------------------
    @flask_app.route("/api/reports/<report_id>/versions/<int:version>", methods=["GET"])
    def get_report_version(report_id: str, version: int) -> tuple[Response, int]:
        ver_doc = store.get_version(report_id, version)
        if ver_doc is None:
            return jsonify({"error": f"Version v{version} of report '{report_id}' not found"}), 404
        ver_doc.setdefault("report_id", report_id)
        return jsonify(ver_doc), 200

    # ------------------------------------------------------------------
    # 7. GET /api/reports/<report_id>/pdf?version={n}&mode=stream|url
    # ------------------------------------------------------------------
    @flask_app.route("/api/reports/<report_id>/pdf", methods=["GET"])
    def download_report_pdf(report_id: str) -> tuple[Response, int] | Response:
        doc = store.get_report(report_id)
        if doc is None:
            return jsonify({"error": f"Report '{report_id}' not found"}), 404

        version_param = request.args.get("version")
        if version_param is not None:
            try:
                version = int(version_param)
            except ValueError:
                return jsonify({"error": "Query parameter 'version' must be an integer"}), 400
        else:
            version = int(doc.get("current_version", 1))

        mode = str(request.args.get("mode") or "stream").strip().lower()
        if mode not in {"stream", "url"}:
            return jsonify({"error": "Query parameter 'mode' must be 'stream' or 'url'"}), 400

        ver_doc = store.get_version(report_id, version)
        gcs_uri = (ver_doc or {}).get("pdf_gcs_uri") or doc.get("pdf_gcs_uri")
        title = (
            ((ver_doc or {}).get("report") or {}).get("title")
            or doc.get("title")
            or doc.get("topic")
            or report_id
        )
        filename = f"{slugify_filename(str(title))}-v{version}.pdf"

        if mode == "url":
            signed_url = store.get_pdf_signed_url(
                report_id, version, filename, gcs_uri=gcs_uri
            )
            if not signed_url:
                return jsonify({"error": f"PDF not available for {report_id} v{version}"}), 404
            return jsonify({"url": signed_url, "filename": filename}), 200

        pdf_bytes = store.get_pdf_bytes(report_id, version, gcs_uri=gcs_uri)
        if not pdf_bytes:
            return jsonify({"error": f"PDF not available for {report_id} v{version}"}), 404

        return Response(
            pdf_bytes,
            status=200,
            mimetype="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "private, max-age=300",
            },
        )

    # ------------------------------------------------------------------
    # 8. DELETE /api/reports/<report_id>
    # ------------------------------------------------------------------
    @flask_app.route("/api/reports/<report_id>", methods=["DELETE"])
    def delete_report(report_id: str) -> tuple[Response, int]:
        deleted = store.delete_report(report_id)
        if not deleted:
            return jsonify({"error": f"Report '{report_id}' not found"}), 404
        logger.info("Deleted research report", report_id=report_id)
        return jsonify({"deleted": True, "report_id": report_id}), 200

    # ------------------------------------------------------------------
    # 9. GET /api/memory?user_id=...
    # ------------------------------------------------------------------
    @flask_app.route("/api/memory", methods=["GET"])
    def get_memory() -> tuple[Response, int]:
        user_id = str(request.args.get("user_id") or "default-researcher").strip() or "default-researcher"
        source, memories = store.get_memories(user_id)
        engine = redactor.active_engine
        return (
            jsonify(
                {
                    "user_id": user_id,
                    "source": source,
                    "memories": memories,
                    "pii_redacted": True,
                    "dlp_engine": engine,
                    "pii_redaction": {
                        "enabled": True,
                        "engine": engine,
                    },
                }
            ),
            200,
        )

    # ------------------------------------------------------------------
    # 10. GET /api/observability/traces
    # ------------------------------------------------------------------
    @flask_app.route("/api/observability/traces", methods=["GET"])
    def list_traces() -> tuple[Response, int]:
        try:
            limit = int(request.args.get("limit", "25"))
        except ValueError:
            return jsonify({"error": "Query parameter 'limit' must be an integer"}), 400
        report_id = request.args.get("report_id") or None
        data = obs.list_traces(limit=limit, report_id=report_id)
        return jsonify(data), 200

    # ------------------------------------------------------------------
    # 11. GET /api/observability/traces/<trace_id>
    # ------------------------------------------------------------------
    @flask_app.route("/api/observability/traces/<trace_id>", methods=["GET"])
    def get_trace(trace_id: str) -> tuple[Response, int]:
        detail = obs.get_trace(trace_id)
        if detail is None:
            return jsonify({"error": f"Trace '{trace_id}' not found"}), 404
        return jsonify(detail), 200

    # ------------------------------------------------------------------
    # 12. GET /api/observability/logs
    # ------------------------------------------------------------------
    @flask_app.route("/api/observability/logs", methods=["GET"])
    def list_logs() -> tuple[Response, int]:
        severity = request.args.get("severity", "ALL")
        service = request.args.get("service", "ALL")
        q = request.args.get("q", "")
        trace_id = request.args.get("trace_id") or None
        try:
            limit = int(request.args.get("limit", "100"))
        except ValueError:
            return jsonify({"error": "Query parameter 'limit' must be an integer"}), 400
        data = obs.list_logs(
            severity=severity,
            service=service,
            q=q,
            limit=limit,
            trace_id=trace_id,
        )
        return jsonify(data), 200

    # ------------------------------------------------------------------
    # 13. GET /api/observability/metrics
    # ------------------------------------------------------------------
    @flask_app.route("/api/observability/metrics", methods=["GET"])
    def get_metrics() -> tuple[Response, int]:
        try:
            window_hours = float(request.args.get("window_hours", "24"))
        except ValueError:
            return jsonify({"error": "Query parameter 'window_hours' must be a number"}), 400
        if window_hours <= 0:
            return jsonify({"error": "Query parameter 'window_hours' must be positive"}), 400
        data = obs.get_metrics(window_hours=window_hours)
        return jsonify(data), 200

    return flask_app


# Default module-level Flask app used by Cloud Functions 2nd gen runtime
app = create_app()


@functions_framework.http
def api(cf_request: Request) -> Response:
    """Cloud Functions 2nd gen HTTP entrypoint."""
    with app.request_context(cf_request.environ):
        return app.full_dispatch_request()
