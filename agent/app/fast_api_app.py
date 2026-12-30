"""FastAPI entrypoint for Vertex AI Agent Runtime and local ADK serving.

Container command:
    uvicorn app.fast_api_app:app --host 0.0.0.0 --port 8080

Exposes:
- ``GET /health``: lightweight container & service readiness probe
- ``POST /research/run``: NDJSON streaming (or JSON with ``?stream=false``) endpoint
  accessible directly or via Agent Runtime ``/api`` HTTP passthrough
- Standard ADK HTTP endpoints (``/run_sse``, ``/run``, ``/apps/...``)
- Vertex AI Reasoning Engine adapter routes (``/api/reasoning_engine``,
  ``/api/stream_reasoning_engine``) when deployed in Agent Runtime
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from google.adk.cli.fast_api import get_fast_api_app
from google.adk.runners import Runner
from google.genai import types
from opentelemetry import context as otel_context
from opentelemetry import trace as otel_trace
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from .agent import (
    app as research_adk_app,
    observability_plugin,
    progress_store,
)
from .config import AgentSettings
from .observability import emit_structured_log
from .schemas import ResearchRunRequest
from .services import (
    build_artifact_service,
    build_memory_service,
    build_session_service,
    describe_service_backends,
    resolve_service_uris,
)

logger = logging.getLogger("research_agent.fast_api_app")

_AGENTS_DIR = str(Path(__file__).resolve().parent.parent)
_PROPAGATOR = TraceContextTextMapPropagator()
_TRACER = otel_trace.get_tracer("research_agent.fast_api_app")


def _create_base_adk_app(settings: AgentSettings) -> FastAPI:
    """Create the ADK FastAPI app safely, surviving first-boot without credentials/env vars."""
    uris = resolve_service_uris(settings)
    use_reasoning_engine = bool(
        settings.has_vertex_agent_engine
        or os.getenv("ENABLE_REASONING_ENGINE_ROUTES", "").lower() in {"1", "true", "yes"}
    )
    adk_web = os.getenv("ADK_WEB", "").lower() in {"1", "true", "yes"}

    kwargs: dict[str, Any] = {
        "agents_dir": _AGENTS_DIR,
        "session_service_uri": uris["session_service_uri"],
        "memory_service_uri": uris["memory_service_uri"],
        "artifact_service_uri": uris["artifact_service_uri"],
        "allow_origins": ["*"],
        "web": adk_web,
        "otel_to_cloud": settings.enable_telemetry,
        "auto_create_session": True,
    }
    if use_reasoning_engine:
        kwargs["gemini_enterprise_app_name"] = "app"

    try:
        return get_fast_api_app(**kwargs)
    except Exception as exc:
        # Agent Identity first-deploy boots once before env vars / credentials are injected.
        logger.warning(
            "get_fast_api_app with cloud integrations failed (%s); falling back to local safe boot.",
            exc,
        )
        return get_fast_api_app(
            agents_dir=_AGENTS_DIR,
            allow_origins=["*"],
            web=False,
            otel_to_cloud=False,
            auto_create_session=True,
        )


def create_app(
    *,
    settings: AgentSettings | None = None,
    adk_app: Any | None = None,
    store: Any | None = None,
    obs_plugin: Any | None = None,
) -> FastAPI:
    """Build and configure the FastAPI service."""
    cfg = settings or AgentSettings.from_env()
    active_adk_app = adk_app or research_adk_app
    active_store = store or progress_store
    active_obs = obs_plugin or observability_plugin

    fastapi_app = _create_base_adk_app(cfg)

    session_service, sessions_backend = build_session_service(cfg)
    memory_service, memory_backend = build_memory_service(cfg)
    artifact_service, artifacts_backend = build_artifact_service(cfg)

    runner = Runner(
        app=active_adk_app,
        session_service=session_service,
        memory_service=memory_service,
        artifact_service=artifact_service,
    )

    fastapi_app.state.research_runner = runner
    fastapi_app.state.research_settings = cfg

    # Replace ADK's minimal default /health route with our enriched readiness probe
    fastapi_app.router.routes = [
        r for r in fastapi_app.router.routes if getattr(r, "path", None) != "/health"
    ]

    @fastapi_app.get("/health")
    async def health() -> JSONResponse:
        backends = describe_service_backends(cfg)
        return JSONResponse(
            {
                "status": "ok",
                "service": "research-agent",
                "model": cfg.gemini_model_id,
                "model_location": cfg.gemini_model_location,
                "region": cfg.gcp_region,
                "sessions_backend": sessions_backend,
                "memory_backend": memory_backend,
                "artifacts_backend": artifacts_backend,
                "agent_engine_resource_name": backends["agent_engine_resource_name"],
            }
        )

    async def _execute_workflow(
        payload: ResearchRunRequest,
        trace_headers: dict[str, str],
    ) -> dict[str, Any]:
        """Run the ADK v2 workflow to completion inside an OTel span linked to caller traceparent."""
        parent_ctx = _PROPAGATOR.extract(carrier=trace_headers)
        token = otel_context.attach(parent_ctx)
        try:
            with _TRACER.start_as_current_span("research_agent.run") as span:
                span.set_attribute("research.report_id", payload.report_id)
                span.set_attribute("research.user_id", payload.user_id)
                span.set_attribute("research.mode", payload.mode)
                span.set_attribute("research.depth", payload.depth)

                existing = None
                requested_sid = (payload.session_id or "").strip().lower().replace("_", "-")
                if requested_sid:
                    try:
                        existing = await session_service.get_session(
                            app_name=active_adk_app.name,
                            user_id=payload.user_id,
                            session_id=requested_sid,
                        )
                    except Exception as exc:
                        logger.debug(
                            "Session lookup failed for session_id=%s (%s); will create new session.",
                            requested_sid,
                            exc,
                        )
                        existing = None

                if existing is not None:
                    session_id = existing.id
                else:
                    desired_session_id = requested_sid or f"sess-{uuid.uuid4().hex[:12]}"
                    try:
                        created = await session_service.create_session(
                            app_name=active_adk_app.name,
                            user_id=payload.user_id,
                            session_id=desired_session_id,
                        )
                        session_id = created.id
                    except Exception as exc:
                        logger.warning(
                            "create_session with caller session_id=%s failed (%s); "
                            "falling back to server-generated session ID.",
                            desired_session_id,
                            exc,
                        )
                        created = await session_service.create_session(
                            app_name=active_adk_app.name,
                            user_id=payload.user_id,
                        )
                        session_id = created.id

                request_with_session = payload.model_copy(update={"session_id": session_id})
                message_text = json.dumps(request_with_session.model_dump(), default=str)
                new_message = types.Content(
                    role="user",
                    parts=[types.Part.from_text(text=message_text)],
                )

                final_result: dict[str, Any] | None = None
                async for event in runner.run_async(
                    user_id=request_with_session.user_id,
                    session_id=session_id,
                    new_message=new_message,
                ):
                    if isinstance(event.output, dict) and "report" in event.output:
                        final_result = event.output

                if final_result is None:
                    raise RuntimeError("Research workflow finished without emitting a PublishResult.")
                return final_result
        except Exception as exc:
            active_store.fail_run(
                report_id=payload.report_id,
                error_message=f"{type(exc).__name__}: {exc}",
            )
            emit_structured_log(
                f"Research run failed for {payload.report_id}: {exc}",
                severity="ERROR",
                project_id=cfg.gcp_project_id,
                report_id=payload.report_id,
            )
            raise
        finally:
            otel_context.detach(token)

    @fastapi_app.post("/research/run")
    async def run_research(
        body: ResearchRunRequest,
        request: Request,
        stream: bool = Query(default=True),
    ) -> Any:
        report_id = body.report_id or f"rep_{uuid.uuid4().hex[:12]}"
        req_payload = body.model_copy(update={"report_id": report_id})
        trace_headers = {k.lower(): v for k, v in request.headers.items()}

        if not stream:
            try:
                result = await _execute_workflow(req_payload, trace_headers)
                return JSONResponse({"type": "completed", **result})
            except Exception as exc:
                return JSONResponse(
                    status_code=500,
                    content={"type": "error", "report_id": report_id, "error": str(exc)},
                )

        async def _ndjson_stream() -> AsyncIterator[str]:
            queue = active_store.subscribe(report_id)
            done_sentinel = object()
            outcome: dict[str, Any] = {}

            async def _runner_task() -> None:
                try:
                    outcome["result"] = await _execute_workflow(req_payload, trace_headers)
                except Exception as exc:
                    outcome["error"] = str(exc)
                finally:
                    await queue.put({"__sentinel__": done_sentinel})

            task = asyncio.create_task(_runner_task())
            try:
                started_telemetry = active_obs.get_telemetry(report_id=report_id)
                yield (
                    json.dumps(
                        {
                            "type": "started",
                            "report_id": report_id,
                            "session_id": req_payload.session_id,
                            "trace_id": started_telemetry.trace_id,
                            "active_nodes": ["context_loader"],
                            "review_iteration": 0,
                            "agent_events": [],
                        }
                    )
                    + "\n"
                )
                emitted_terminal = False
                while True:
                    item = await queue.get()
                    if item.get("__sentinel__") is done_sentinel:
                        break
                    if item.get("type") in ("completed", "error"):
                        emitted_terminal = True
                    yield json.dumps(item, default=str) + "\n"

                await task
                if not emitted_terminal:
                    if "error" in outcome:
                        yield (
                            json.dumps(
                                {
                                    "type": "error",
                                    "report_id": report_id,
                                    "error": outcome["error"],
                                }
                            )
                            + "\n"
                        )
                    elif "result" in outcome:
                        yield (
                            json.dumps(
                                {"type": "completed", **outcome["result"]},
                                default=str,
                            )
                            + "\n"
                        )
            finally:
                active_store.unsubscribe(report_id, queue)
                if not task.done():
                    task.cancel()

        return StreamingResponse(
            _ndjson_stream(),
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return fastapi_app


app = create_app()
