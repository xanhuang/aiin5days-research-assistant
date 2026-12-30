"""Authenticated HTTPS streaming client for Vertex AI Agent Engine (Agent Runtime).

Supports:
1. Primary `/api` HTTP passthrough endpoint exposed by `agent/app/fast_api_app.py`:
   `POST https://{region}-aiplatform.googleapis.com/reasoningEngines/v1/{resource}/api/research/run?stream=true`
   returning `application/x-ndjson` events (`started`, `stage`, `completed`, `error`).
2. Local Agent Runtime override (`AGENT_RUNTIME_LOCAL_URL`, e.g. `http://localhost:8080`).
3. Native Vertex AI Reasoning Engine `:streamQuery` fallback when configured or if
   passthrough returns 404.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import httpx

try:
    from .config import WorkerConfig
    from .telemetry import StructuredLogger
except ImportError:
    from config import WorkerConfig  # type: ignore[no-redef]
    from telemetry import StructuredLogger  # type: ignore[no-redef]


class AgentRuntimeError(RuntimeError):
    """Raised when Agent Runtime returns an error response or stream error event."""

    def __init__(self, message: str, *, retryable: bool = False, status_code: int | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.status_code = status_code


def _get_gcp_access_token() -> str:
    import google.auth
    from google.auth.transport.requests import Request as GoogleAuthRequest

    credentials, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    if not credentials.valid or not credentials.token:
        credentials.refresh(GoogleAuthRequest())
    if not credentials.token:
        raise AgentRuntimeError("Failed to obtain GCP ADC access token", retryable=True)
    return str(credentials.token)


def _parse_stream_line(raw_line: str) -> dict[str, Any] | None:
    """Parse an NDJSON or SSE `data: ...` line into a JSON dictionary."""
    line = raw_line.strip()
    if not line or line.startswith(":"):
        return None
    if line.startswith("data:"):
        line = line[5:].strip()
    if not line or line == "[DONE]":
        return None
    try:
        parsed = json.loads(line)
        return parsed if isinstance(parsed, dict) else {"type": "raw", "data": parsed}
    except json.JSONDecodeError:
        return None


def _normalize_stream_query_event(raw_event: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize a native ADK `:streamQuery` event into canonical worker event schema."""
    if raw_event.get("type") in {
        "started",
        "stage",
        "subtopic_update",
        "agent_event",
        "awaiting_approval",
        "completed",
        "error",
    }:
        return raw_event

    # ADK Event payloads often nest JSON text under content.parts[].text
    content = raw_event.get("content")
    if isinstance(content, dict):
        parts = content.get("parts") or []
        for part in parts:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                text = part["text"].strip()
                if text.startswith("{") and text.endswith("}"):
                    try:
                        embedded = json.loads(text)
                        if isinstance(embedded, dict):
                            if "report" in embedded or embedded.get("type") == "completed":
                                embedded.setdefault("type", "completed")
                                return embedded
                            if embedded.get("type") in {
                                "started",
                                "stage",
                                "subtopic_update",
                                "agent_event",
                                "awaiting_approval",
                                "error",
                            }:
                                return embedded
                    except json.JSONDecodeError:
                        pass

    author = str(raw_event.get("author") or "")
    if author:
        stage_map = {
            "context_loader": ("planning", 12, "Loading research context & Memory Bank..."),
            "prelim_researcher": ("planning", 18, "Running preliminary grounded web search..."),
            "planner": ("planning", 24, "Decomposing research plan into sub-topics..."),
            "subtopic_researcher_worker": ("researching", 55, "Parallel sub-agents gathering grounded evidence..."),
            "collect_findings": ("consolidating", 66, "Aggregating & deduplicating citations..."),
            "consolidator": ("consolidating", 76, "Synthesizing infographic report, KPIs & charts..."),
            "reviewer": ("reviewing", 86, "Running holistic quality & grounding review..."),
            "refiner": ("reviewing", 88, "Executing targeted follow-up searches..."),
            "publisher": ("publishing", 95, "Rendering infographic PDF & publishing..."),
        }
        for key, (stage_id, pct, msg) in stage_map.items():
            if key in author:
                return {
                    "type": "stage",
                    "stage": stage_id,
                    "progress_pct": pct,
                    "message": msg,
                }
    return None


class AgentRuntimeClient:
    """Streams execution events from deployed Vertex AI Agent Engine or local ADK server."""

    def __init__(
        self,
        config: WorkerConfig,
        logger: StructuredLogger,
        *,
        http_client: httpx.Client | None = None,
        token_provider: Any = None,
    ) -> None:
        self.config = config
        self.logger = logger
        self._http_client = http_client
        self._token_provider = token_provider or _get_gcp_access_token

    def _build_headers(self, traceparent: str, *, include_auth: bool) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/x-ndjson, text/event-stream, application/json",
            "traceparent": traceparent,
        }
        if include_auth:
            token = self._token_provider()
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def stream_research(
        self,
        run_request: dict[str, Any],
        *,
        traceparent: str,
    ) -> Iterator[dict[str, Any]]:
        """Invoke Agent Runtime and yield canonical progress/completion events."""
        use_local = bool(self.config.agent_runtime_local_url)
        include_auth = not use_local

        if self.config.agent_invocation_mode == "stream_query":
            yield from self._invoke_stream_query(
                run_request, traceparent=traceparent, include_auth=include_auth
            )
            return

        url = self.config.build_research_run_url(stream=True)
        headers = self._build_headers(traceparent, include_auth=include_auth)

        self.logger.info(
            "Invoking Agent Runtime /research/run stream",
            url=url,
            report_id=run_request.get("report_id"),
            mode=run_request.get("mode"),
            target_version=run_request.get("target_version"),
        )

        client = self._http_client or httpx.Client(
            timeout=httpx.Timeout(
                connect=20.0,
                read=self.config.agent_timeout_seconds,
                write=30.0,
                pool=20.0,
            )
        )
        should_close = self._http_client is None

        try:
            with client.stream("POST", url, headers=headers, json=run_request) as resp:
                if resp.status_code == 404 and not use_local:
                    self.logger.warning(
                        "Agent Runtime /api/research/run returned 404; falling back to :streamQuery",
                        report_id=run_request.get("report_id"),
                    )
                    yield from self._invoke_stream_query(
                        run_request, traceparent=traceparent, include_auth=include_auth
                    )
                    return

                if resp.status_code >= 400:
                    body_preview = resp.read().decode("utf-8", errors="replace")[:400]
                    retryable = resp.status_code in {408, 429, 500, 502, 503, 504}
                    raise AgentRuntimeError(
                        f"Agent Runtime HTTP {resp.status_code}: {body_preview}",
                        retryable=retryable,
                        status_code=resp.status_code,
                    )

                content_type = resp.headers.get("content-type", "").lower()
                if "application/json" in content_type and "ndjson" not in content_type:
                    payload = json.loads(resp.read().decode("utf-8"))
                    if isinstance(payload, dict):
                        payload.setdefault("type", "completed")
                        yield payload
                    return

                for line in resp.iter_lines():
                    event = _parse_stream_line(line)
                    if event is not None:
                        yield event
        except httpx.TimeoutException as exc:
            raise AgentRuntimeError(
                f"Agent Runtime request timed out: {exc}", retryable=True
            ) from exc
        except httpx.RequestError as exc:
            raise AgentRuntimeError(
                f"Agent Runtime transport error: {exc}", retryable=True
            ) from exc
        finally:
            if should_close:
                client.close()

    def _invoke_stream_query(
        self,
        run_request: dict[str, Any],
        *,
        traceparent: str,
        include_auth: bool,
    ) -> Iterator[dict[str, Any]]:
        url = self.config.build_stream_query_url()
        headers = self._build_headers(traceparent, include_auth=include_auth)
        body = {
            "class_method": "async_stream_query",
            "input": {
                "user_id": run_request.get("user_id", "default-researcher"),
                "session_id": run_request.get("session_id"),
                "message": json.dumps(run_request),
            },
        }
        client = self._http_client or httpx.Client(
            timeout=httpx.Timeout(
                connect=20.0,
                read=self.config.agent_timeout_seconds,
                write=30.0,
                pool=20.0,
            )
        )
        should_close = self._http_client is None
        try:
            with client.stream("POST", url, headers=headers, json=body) as resp:
                if resp.status_code >= 400:
                    body_preview = resp.read().decode("utf-8", errors="replace")[:400]
                    retryable = resp.status_code in {408, 429, 500, 502, 503, 504}
                    raise AgentRuntimeError(
                        f"Agent Runtime :streamQuery HTTP {resp.status_code}: {body_preview}",
                        retryable=retryable,
                        status_code=resp.status_code,
                    )
                for line in resp.iter_lines():
                    raw = _parse_stream_line(line)
                    if raw is None:
                        continue
                    normalized = _normalize_stream_query_event(raw)
                    if normalized is not None:
                        yield normalized
        except httpx.TimeoutException as exc:
            raise AgentRuntimeError(
                f"Agent Runtime :streamQuery timed out: {exc}", retryable=True
            ) from exc
        except httpx.RequestError as exc:
            raise AgentRuntimeError(
                f"Agent Runtime :streamQuery transport error: {exc}", retryable=True
            ) from exc
        finally:
            if should_close:
                client.close()
