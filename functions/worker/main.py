"""Private async Research Worker Cloud Function (2nd gen).

Entrypoint for Cloud Functions 2nd gen: `worker`
Invoked by Cloud Tasks with an OIDC token and W3C `traceparent` header.
"""

from __future__ import annotations

import time
from typing import Any

import functions_framework
from flask import Request, Response, jsonify
from opentelemetry import trace

try:
    from .agent_client import AgentRuntimeClient, AgentRuntimeError
    from .config import WorkerConfig
    from .firestore_store import (
        FirestoreWorkerStore,
        WorkerStore,
        compute_stage_failure_update,
    )
    from .pii_redactor import PiiRedactor
    from .telemetry import (
        StructuredLogger,
        build_parent_context,
        configure_tracing,
        current_trace_ids,
        format_traceparent,
        sanitize_error_message,
        utc_now_iso,
    )
except ImportError:
    from agent_client import AgentRuntimeClient, AgentRuntimeError  # type: ignore[no-redef]
    from config import WorkerConfig  # type: ignore[no-redef]
    from firestore_store import (  # type: ignore[no-redef]
        FirestoreWorkerStore,
        WorkerStore,
        compute_stage_failure_update,
    )
    from pii_redactor import PiiRedactor  # type: ignore[no-redef]
    from telemetry import (  # type: ignore[no-redef]
        StructuredLogger,
        build_parent_context,
        configure_tracing,
        current_trace_ids,
        format_traceparent,
        sanitize_error_message,
        utc_now_iso,
    )


def _validate_worker_payload(body: Any) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(body, dict):
        return (None, "Worker payload must be a JSON object")

    report_id = str(body.get("report_id") or "").strip()
    if not report_id:
        return (None, "Field 'report_id' is required")

    mode = str(body.get("mode") or "new").strip().lower()
    if mode not in {"new", "amend", "resume"}:
        return (None, "Field 'mode' must be 'new', 'amend', or 'resume'")

    topic = str(body.get("topic") or "").strip()
    amendment_instruction = body.get("amendment_instruction")
    if mode == "new" and not topic:
        return (None, "Field 'topic' is required when mode='new'")
    if mode == "amend" and not str(amendment_instruction or "").strip():
        return (None, "Field 'amendment_instruction' is required when mode='amend'")

    try:
        target_version = int(body.get("target_version") or 1)
    except (TypeError, ValueError):
        return (None, "Field 'target_version' must be an integer")

    raw_approval = body.get("require_plan_approval")
    require_plan_approval = (
        bool(raw_approval) if isinstance(raw_approval, bool) else (mode == "new")
    )
    resume_payload = body.get("resume_payload") if isinstance(body.get("resume_payload"), dict) else None
    interrupt_id = str(body.get("interrupt_id") or "").strip() or None

    payload = {
        "report_id": report_id,
        "user_id": str(body.get("user_id") or "default-researcher").strip() or "default-researcher",
        "session_id": str(body.get("session_id") or "").strip() or None,
        "topic": topic,
        "depth": str(body.get("depth") or "standard").strip().lower(),
        "focus_areas": body.get("focus_areas") if isinstance(body.get("focus_areas"), list) else [],
        "require_plan_approval": require_plan_approval,
        "mode": mode,
        "interrupt_id": interrupt_id,
        "resume_payload": resume_payload,
        "amendment_instruction": str(amendment_instruction).strip() if amendment_instruction else None,
        "target_version": max(1, target_version),
    }
    return (payload, None)


def _build_completion_updates(
    *,
    payload: dict[str, Any],
    event: dict[str, Any],
    trace_id: str,
    elapsed_ms: int,
    model_default: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Construct Firestore parent document updates and version snapshot from completion event."""
    now = utc_now_iso()
    report_obj = event.get("report") if isinstance(event.get("report"), dict) else None
    review_summary = (
        event.get("review_summary") if isinstance(event.get("review_summary"), dict) else None
    )
    telemetry = event.get("telemetry") if isinstance(event.get("telemetry"), dict) else {}
    version = int(event.get("version") or payload["target_version"])
    resolved_trace_id = str(event.get("trace_id") or telemetry.get("trace_id") or trace_id)

    total_duration_ms = int(telemetry.get("total_duration_ms") or elapsed_ms)
    total_input_tokens = int(telemetry.get("total_input_tokens") or 0)
    total_output_tokens = int(telemetry.get("total_output_tokens") or 0)
    total_tokens = int(telemetry.get("total_tokens") or (total_input_tokens + total_output_tokens))
    review_iterations = int(
        telemetry.get("review_iterations")
        or (review_summary or {}).get("iterations")
        or 1
    )
    estimated_cost_usd = float(telemetry.get("estimated_cost_usd") or 0.0)
    if estimated_cost_usd == 0.0 and (total_input_tokens or total_output_tokens):
        estimated_cost_usd = round(
            (total_input_tokens / 1_000_000) * 1.25 + (total_output_tokens / 1_000_000) * 5.0, 4
        )

    telemetry_merged = {
        **telemetry,
        "trace_id": resolved_trace_id,
        "model": telemetry.get("model") or model_default,
        "total_duration_ms": total_duration_ms,
        "total_input_tokens": total_input_tokens,
        "total_output_tokens": total_output_tokens,
        "total_tokens": total_tokens,
        "review_iterations": review_iterations,
        "estimated_cost_usd": estimated_cost_usd,
    }

    pdf_gcs_uri = event.get("pdf_gcs_uri")
    pdf_available = bool(event.get("pdf_available") or pdf_gcs_uri)
    sources_count = len((report_obj or {}).get("sources") or [])

    parent_update: dict[str, Any] = {
        "status": "completed",
        "progress_pct": 100,
        "current_stage": "Completed",
        "active_nodes": [],
        "current_version": version,
        "pending_version": None,
        "session_id": event.get("session_id") or payload.get("session_id"),
        "trace_id": resolved_trace_id,
        "telemetry": telemetry_merged,
        "review_summary": review_summary,
        "pdf_gcs_uri": pdf_gcs_uri,
        "pdf_available": pdf_available,
        "total_tokens": total_tokens,
        "total_input_tokens": total_input_tokens,
        "total_output_tokens": total_output_tokens,
        "total_duration_ms": total_duration_ms,
        "sources_count": sources_count,
        "review_iterations": review_iterations,
        "review_iteration": int(
            event["review_iteration"]
            if event.get("review_iteration") is not None
            else review_iterations
        ),
        "estimated_cost_usd": estimated_cost_usd,
        "error": None,
        "updated_at": now,
    }
    if report_obj is not None:
        parent_update["report"] = report_obj
        if report_obj.get("title"):
            parent_update["title"] = report_obj["title"]
        if report_obj.get("subtitle"):
            parent_update["subtitle"] = report_obj["subtitle"]
        if report_obj.get("category"):
            parent_update["category"] = report_obj["category"]

    if isinstance(event.get("stages"), list):
        parent_update["stages"] = event["stages"]
    if isinstance(event.get("subtopics"), list):
        parent_update["subtopics"] = event["subtopics"]
    if isinstance(event.get("recalled_memories"), list):
        parent_update["recalled_memories"] = event["recalled_memories"]
    if isinstance(event.get("agent_events"), list):
        parent_update["agent_events"] = list(event["agent_events"])[-40:]

    version_doc: dict[str, Any] = {
        "report_id": payload["report_id"],
        "version": version,
        "amendment_prompt": payload.get("amendment_instruction") if payload["mode"] == "amend" else None,
        "report": report_obj,
        "review_summary": review_summary,
        "pdf_available": pdf_available,
        "pdf_gcs_uri": pdf_gcs_uri,
        "trace_id": resolved_trace_id,
        "telemetry": telemetry_merged,
        "created_at": now,
    }
    return (parent_update, version_doc)


def process_research_job(
    payload: dict[str, Any],
    *,
    config: WorkerConfig,
    store: WorkerStore,
    agent_client: AgentRuntimeClient,
    logger: StructuredLogger,
    traceparent: str,
    trace_id: str,
    retry_count: int = 0,
    redactor: PiiRedactor | None = None,
) -> tuple[dict[str, Any], int]:
    """Execute a single research, amendment, or HITL resume job by streaming from Agent Runtime."""
    report_id = payload["report_id"]
    target_version = payload["target_version"]
    mode = payload["mode"]
    started = time.monotonic()
    active_redactor = redactor or PiiRedactor(
        project_id=config.project_id,
        enable_cloud_dlp=config.enable_cloud_dlp,
    )

    existing = store.get_report(report_id)
    prior_report: dict[str, Any] | None = None
    if mode == "amend":
        if existing and isinstance(existing.get("report"), dict):
            prior_report = existing["report"]
        elif target_version > 1:
            prev_ver = store.get_version(report_id, target_version - 1)
            if prev_ver and isinstance(prev_ver.get("report"), dict):
                prior_report = prev_ver["report"]

    initial_status = "researching" if mode == "resume" else "running"
    initial_stage_msg = (
        "Resuming approved research plan with parallel sub-agents..."
        if mode == "resume"
        else (
            "Connecting to Agent Runtime for amendment..."
            if mode == "amend"
            else "Connecting to Agent Runtime..."
        )
    )
    store.update_report(
        report_id,
        {
            "status": initial_status,
            "progress_pct": max(
                28 if mode == "resume" else 8,
                int((existing or {}).get("progress_pct", 5)),
            ),
            "current_stage": initial_stage_msg,
            "trace_id": trace_id,
            "error": None,
            "updated_at": utc_now_iso(),
        },
    )

    resume_payload = payload.get("resume_payload")
    if mode == "resume" and isinstance(existing, dict):
        resume_payload = dict(resume_payload or {})
        if "pending_plan" not in resume_payload and isinstance(existing.get("pending_plan"), dict):
            resume_payload["pending_plan"] = existing["pending_plan"]
        if "subtopics" not in resume_payload and isinstance(
            (existing.get("pending_plan") or {}).get("subtopics"), list
        ):
            resume_payload["subtopics"] = existing["pending_plan"]["subtopics"]

    interrupt_id = payload.get("interrupt_id") or (
        (existing or {}).get("hitl_interrupt_id") if mode == "resume" else None
    )

    agent_request: dict[str, Any] = {
        "report_id": report_id,
        "user_id": payload["user_id"],
        "session_id": payload["session_id"] or (existing or {}).get("session_id"),
        "topic": payload["topic"] or (existing or {}).get("topic", ""),
        "depth": payload["depth"],
        "focus_areas": payload["focus_areas"],
        "require_plan_approval": bool(payload.get("require_plan_approval", mode == "new")),
        "mode": mode,
        "interrupt_id": interrupt_id,
        "resume_payload": resume_payload,
        "amendment_instruction": payload["amendment_instruction"],
        "prior_report": prior_report,
        "target_version": target_version,
    }

    completed_event: dict[str, Any] | None = None
    awaiting_approval_event: dict[str, Any] | None = None
    last_stage_write = 0.0
    rolling_agent_events: list[dict[str, Any]] = list((existing or {}).get("agent_events") or [])[-40:]

    def _scrub_events(events_list: list[dict[str, Any]]) -> list[dict[str, Any]]:
        cleaned, _, _, _ = active_redactor.redact_structure(events_list[-40:])
        return cleaned if isinstance(cleaned, list) else events_list[-40:]

    try:
        for event in agent_client.stream_research(agent_request, traceparent=traceparent):
            ev_type = str(event.get("type") or "").lower()

            if ev_type == "started":
                started_update: dict[str, Any] = {
                    "status": initial_status,
                    "progress_pct": max(10, int(event.get("progress_pct") or 10)),
                    "current_stage": active_redactor.redact_text(
                        str(event.get("message") or "Starting multi-agent workflow...")
                    ).text,
                    "updated_at": utc_now_iso(),
                }
                if isinstance(event.get("active_nodes"), list):
                    started_update["active_nodes"] = [str(n) for n in event["active_nodes"]]
                if event.get("review_iteration") is not None:
                    started_update["review_iteration"] = int(event["review_iteration"])
                if isinstance(event.get("agent_events"), list):
                    rolling_agent_events = _scrub_events(list(event["agent_events"]))
                    started_update["agent_events"] = list(rolling_agent_events)
                store.update_report(report_id, started_update)
            elif ev_type == "awaiting_approval":
                awaiting_approval_event = event
                resolved_interrupt = str(
                    event.get("interrupt_id")
                    or event.get("hitl_interrupt_id")
                    or f"approve_plan_{report_id}"
                )
                pause_update: dict[str, Any] = {
                    "status": "awaiting_approval",
                    "progress_pct": max(24, int(event.get("progress_pct") or 26)),
                    "current_stage": active_redactor.redact_text(
                        str(event.get("message") or "Awaiting human plan confirmation...")
                    ).text,
                    "hitl_interrupt_id": resolved_interrupt,
                    "active_nodes": (
                        [str(n) for n in event["active_nodes"]]
                        if isinstance(event.get("active_nodes"), list)
                        else ["plan_approval_gate"]
                    ),
                    "updated_at": utc_now_iso(),
                }
                if isinstance(event.get("pending_plan"), dict):
                    pause_update["pending_plan"] = event["pending_plan"]
                if isinstance(event.get("stages"), list):
                    pause_update["stages"] = event["stages"]
                if isinstance(event.get("recalled_memories"), list):
                    pause_update["recalled_memories"] = event["recalled_memories"]
                if isinstance(event.get("agent_events"), list):
                    rolling_agent_events = _scrub_events(list(event["agent_events"]))
                    pause_update["agent_events"] = list(rolling_agent_events)
                if event.get("session_id"):
                    pause_update["session_id"] = event["session_id"]
                store.update_report(report_id, pause_update)
                logger.info(
                    "Research paused at HITL plan approval gate",
                    report_id=report_id,
                    interrupt_id=resolved_interrupt,
                )
            elif ev_type in {"stage", "subtopic_update", "agent_event"}:
                now_mono = time.monotonic()
                stage_update: dict[str, Any] = {
                    "status": "running",
                    "updated_at": utc_now_iso(),
                }
                if event.get("progress_pct") is not None:
                    stage_update["progress_pct"] = min(99, max(5, int(event["progress_pct"])))
                if isinstance(event.get("stages"), list):
                    stage_update["stages"] = event["stages"]
                if isinstance(event.get("subtopics"), list):
                    normalized_subtopics = [
                        {
                            **st,
                            "sources_found": int(
                                st.get("sources_found")
                                if st.get("sources_found") is not None
                                else st.get("sources_count") or 0
                            ),
                            "sources_count": int(
                                st.get("sources_count")
                                if st.get("sources_count") is not None
                                else st.get("sources_found") or 0
                            ),
                        }
                        if isinstance(st, dict)
                        else st
                        for st in event["subtopics"]
                    ]
                    stage_update["subtopics"] = normalized_subtopics
                if isinstance(event.get("recalled_memories"), list):
                    stage_update["recalled_memories"] = event["recalled_memories"]
                if isinstance(event.get("active_nodes"), list):
                    stage_update["active_nodes"] = [str(n) for n in event["active_nodes"]]
                if event.get("review_iteration") is not None:
                    stage_update["review_iteration"] = int(event["review_iteration"])
                if isinstance(event.get("agent_events"), list):
                    rolling_agent_events = _scrub_events(list(event["agent_events"]))
                    stage_update["agent_events"] = list(rolling_agent_events)
                elif isinstance(event.get("agent_event"), dict):
                    rolling_agent_events.append(event["agent_event"])
                    rolling_agent_events = _scrub_events(rolling_agent_events)
                    stage_update["agent_events"] = list(rolling_agent_events)
                elif ev_type == "agent_event" and event.get("node_id"):
                    rolling_agent_events.append(
                        {
                            k: v
                            for k, v in event.items()
                            if k
                            in {
                                "id",
                                "timestamp",
                                "from_agent",
                                "to_agent",
                                "node_id",
                                "kind",
                                "label",
                                "detail",
                                "status",
                            }
                        }
                    )
                    rolling_agent_events = _scrub_events(rolling_agent_events)
                    stage_update["agent_events"] = list(rolling_agent_events)

                if event.get("message"):
                    stage_update["current_stage"] = active_redactor.redact_text(
                        str(event["message"])
                    ).text
                elif ev_type == "subtopic_update":
                    subs = stage_update.get("subtopics") or []
                    if subs:
                        done_cnt = sum(
                            1 for st in subs if isinstance(st, dict) and st.get("status") == "completed"
                        )
                        stage_update["current_stage"] = (
                            f"Parallel web research ({done_cnt}/{len(subs)} sub-topics completed)..."
                        )
                    else:
                        stage_update["current_stage"] = "Running parallel web research..."

                # Smoothly persist stage/subtopic/delegation updates (always persist structural changes)
                has_structural = any(
                    k in stage_update
                    for k in (
                        "stages",
                        "subtopics",
                        "recalled_memories",
                        "active_nodes",
                        "review_iteration",
                        "agent_events",
                    )
                )
                if has_structural or (now_mono - last_stage_write) >= 0.4:
                    store.update_report(report_id, stage_update)
                    last_stage_write = now_mono

                logger.info(
                    "Research stage progress",
                    report_id=report_id,
                    event_type=ev_type,
                    stage=event.get("stage"),
                    progress_pct=stage_update.get("progress_pct"),
                )
            elif ev_type == "completed":
                completed_event = event
            elif ev_type == "error":
                err_msg = sanitize_error_message(
                    event.get("error") or "Agent Runtime returned error",
                    redactor=active_redactor,
                )
                raise AgentRuntimeError(err_msg, retryable=False)

        elapsed_ms = int((time.monotonic() - started) * 1000)

        if awaiting_approval_event is not None and completed_event is None:
            resolved_interrupt = str(
                awaiting_approval_event.get("interrupt_id")
                or awaiting_approval_event.get("hitl_interrupt_id")
                or f"approve_plan_{report_id}"
            )
            return (
                {
                    "status": "awaiting_approval",
                    "report_id": report_id,
                    "interrupt_id": resolved_interrupt,
                    "trace_id": trace_id,
                },
                200,
            )

        if completed_event is not None:
            parent_update, version_doc = _build_completion_updates(
                payload=payload,
                event=completed_event,
                trace_id=trace_id,
                elapsed_ms=elapsed_ms,
                model_default=config.gemini_model_id,
            )
            if isinstance(parent_update.get("agent_events"), list):
                parent_update["agent_events"] = _scrub_events(parent_update["agent_events"])
            store.update_report(report_id, parent_update)
            if version_doc.get("report") is not None:
                store.save_version(report_id, int(version_doc["version"]), version_doc)

            # Mirror a PII-scrubbed concise research-interest memory for fallback Memory Bank display
            try:
                clean_topic = active_redactor.redact_text(agent_request["topic"][:120]).text
                topic_summary = f"Researched '{clean_topic}' ({payload['depth']} depth)"
                store.record_memory_fallback(
                    payload["user_id"], topic_summary, topic="Research History"
                )
            except Exception:
                pass

            logger.info(
                "Research job completed successfully",
                report_id=report_id,
                version=parent_update["current_version"],
                duration_ms=parent_update["total_duration_ms"],
                total_tokens=parent_update["total_tokens"],
            )
            return (
                {
                    "status": "completed",
                    "report_id": report_id,
                    "version": parent_update["current_version"],
                    "trace_id": parent_update["trace_id"],
                },
                200,
            )

        # Agent stream ended without an explicit completed/awaiting_approval event — check Firestore
        refreshed = store.get_report(report_id)
        if refreshed and refreshed.get("status") == "awaiting_approval":
            logger.info(
                "Research paused at HITL gate directly by Agent Runtime",
                report_id=report_id,
                interrupt_id=refreshed.get("hitl_interrupt_id"),
            )
            return (
                {
                    "status": "awaiting_approval",
                    "report_id": report_id,
                    "interrupt_id": refreshed.get("hitl_interrupt_id"),
                    "trace_id": refreshed.get("trace_id") or trace_id,
                },
                200,
            )
        if refreshed and refreshed.get("status") == "completed":
            logger.info(
                "Research job finalized directly by Agent Runtime",
                report_id=report_id,
                version=refreshed.get("current_version", target_version),
            )
            return (
                {
                    "status": "completed",
                    "report_id": report_id,
                    "version": refreshed.get("current_version", target_version),
                    "trace_id": refreshed.get("trace_id") or trace_id,
                },
                200,
            )

        raise AgentRuntimeError(
            "Agent Runtime stream terminated before completion", retryable=True
        )

    except AgentRuntimeError as exc:
        clean_err = sanitize_error_message(exc, redactor=active_redactor)
        logger.error(
            "Agent Runtime execution failed",
            report_id=report_id,
            retryable=exc.retryable,
            retry_count=retry_count,
            error=clean_err,
        )
        # Allow Cloud Tasks one clean retry for transient 5xx/timeout errors on first attempt
        if exc.retryable and retry_count == 0:
            store.update_report(
                report_id,
                {
                    "status": "queued",
                    "current_stage": "Retrying after transient Agent Runtime error...",
                    "updated_at": utc_now_iso(),
                },
            )
            return (
                {"status": "retrying", "report_id": report_id, "error": clean_err},
                503,
            )

        latest = store.get_report(report_id)
        store.update_report(report_id, compute_stage_failure_update(latest, clean_err))
        return (
            {"status": "failed", "report_id": report_id, "error": clean_err},
            200,
        )

    except Exception as exc:
        clean_err = sanitize_error_message(exc, redactor=active_redactor)
        logger.error(
            "Unhandled error in research worker",
            report_id=report_id,
            error=clean_err,
        )
        latest = store.get_report(report_id)
        store.update_report(report_id, compute_stage_failure_update(latest, clean_err))
        return (
            {"status": "failed", "report_id": report_id, "error": clean_err},
            200,
        )


def handle_worker_request(
    cf_request: Request,
    *,
    config: WorkerConfig | None = None,
    store: WorkerStore | None = None,
    agent_client: AgentRuntimeClient | None = None,
) -> tuple[Response, int]:
    """Core HTTP handler invoked by `@functions_framework.http` worker entrypoint."""
    if cf_request.method == "GET":
        cfg = config or WorkerConfig.from_env()
        return (
            jsonify(
                {
                    "status": "ok",
                    "service": "research-worker",
                    "project_id": cfg.project_id,
                    "region": cfg.region,
                }
            ),
            200,
        )

    if cf_request.method != "POST":
        return (jsonify({"error": "Method not allowed"}), 405)

    cfg = config or WorkerConfig.from_env()
    redactor = PiiRedactor(
        project_id=cfg.project_id,
        enable_cloud_dlp=cfg.enable_cloud_dlp,
    )
    logger = StructuredLogger("research-worker", cfg.project_id, redactor=redactor)
    tracer = configure_tracing(
        "research-worker",
        cfg.project_id,
        enable_gcp_export=cfg.enable_cloud_trace,
    )

    body = cf_request.get_json(silent=True)
    payload, err = _validate_worker_payload(body)
    if err or payload is None:
        logger.warning("Invalid worker task payload", error=err)
        return (jsonify({"error": err}), 400)

    retry_header = cf_request.headers.get("X-CloudTasks-TaskRetryCount", "0")
    try:
        retry_count = int(retry_header)
    except ValueError:
        retry_count = 0

    parent_ctx = build_parent_context(cf_request.headers)
    with tracer.start_as_current_span(
        f"research_worker.{payload['mode']}",
        context=parent_ctx,
        kind=trace.SpanKind.CONSUMER,
    ) as span:
        span.set_attribute("report.id", payload["report_id"])
        span.set_attribute("report.mode", payload["mode"])
        span.set_attribute("report.target_version", payload["target_version"])
        tid, sid = current_trace_ids()
        traceparent = format_traceparent(tid, sid)

        active_store = store or FirestoreWorkerStore(cfg)
        active_client = agent_client or AgentRuntimeClient(cfg, logger)

        result, status_code = process_research_job(
            payload,
            config=cfg,
            store=active_store,
            agent_client=active_client,
            logger=logger,
            traceparent=traceparent,
            trace_id=tid,
            retry_count=retry_count,
            redactor=redactor,
        )
        span.set_attribute("worker.result_status", result.get("status", "unknown"))
        return (jsonify(result), status_code)


@functions_framework.http
def worker(cf_request: Request) -> tuple[Response, int]:
    """Cloud Functions 2nd gen HTTP entrypoint for async research tasks."""
    return handle_worker_request(cf_request)
