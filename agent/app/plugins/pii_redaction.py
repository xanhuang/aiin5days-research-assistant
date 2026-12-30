"""Active PII Redaction Plugin (ADK BasePlugin) for Memory Bank and session events.

Actively scrubs PII from user messages, model prompts, and session events before
persistence to Vertex AI Memory Bank, and tracks ``pii_redactions_count`` and
``dlp_engine`` telemetry per invocation.
"""

from __future__ import annotations

import logging
from typing import Any

from google.adk.agents.invocation_context import InvocationContext
from google.adk.events.event import Event
from google.adk.plugins.base_plugin import BasePlugin
from google.genai import types

from ..pii_redactor import PiiRedactor, redact_text

logger = logging.getLogger("research_agent.pii_redaction_plugin")


def sanitize_content(
    content: types.Content | None,
    *,
    redactor: PiiRedactor | None = None,
) -> tuple[types.Content | None, int, dict[str, int], str]:
    """Scrub PII from all text parts in a ``types.Content`` object without mutating non-text parts."""
    if content is None or not content.parts:
        engine = "cloud_dlp" if (redactor and redactor.cloud_dlp_enabled) else "regex_fallback"
        return content, 0, {}, engine

    total_redacted = 0
    findings: dict[str, int] = {}
    engine = "regex_fallback"
    new_parts: list[types.Part] = []

    for part in content.parts:
        if getattr(part, "text", None):
            res = redact_text(part.text, redactor=redactor)
            engine = res.engine
            if res.redacted_count > 0:
                total_redacted += res.redacted_count
                for k, v in res.findings_by_type.items():
                    findings[k] = findings.get(k, 0) + v
                new_parts.append(part.model_copy(update={"text": res.text}))
            else:
                new_parts.append(part)
        else:
            new_parts.append(part)

    if total_redacted == 0:
        return content, 0, {}, engine
    return content.model_copy(update={"parts": new_parts}), total_redacted, findings, engine


def sanitize_session_for_memory(
    session: Any,
    *,
    redactor: PiiRedactor | None = None,
) -> tuple[int, dict[str, int], str]:
    """Actively scrub PII in-place across all events of an ADK Session before Memory Bank ingestion."""
    total = 0
    findings: dict[str, int] = {}
    engine = "cloud_dlp" if (redactor and redactor.cloud_dlp_enabled) else "regex_fallback"
    events = getattr(session, "events", None) or []
    for ev in events:
        if getattr(ev, "content", None) is not None:
            cleaned, cnt, fnd, eng = sanitize_content(ev.content, redactor=redactor)
            if eng == "cloud_dlp":
                engine = "cloud_dlp"
            if cnt > 0 and cleaned is not None:
                ev.content = cleaned
                total += cnt
                for k, v in fnd.items():
                    findings[k] = findings.get(k, 0) + v
    return total, findings, engine


class PiiRedactionPlugin(BasePlugin):
    """ADK v2 BasePlugin actively scrubbing PII across user inputs, events, and Memory Bank writes."""

    def __init__(self, *, redactor: PiiRedactor | None = None) -> None:
        super().__init__(name="pii_redaction_plugin")
        self._redactor = redactor or PiiRedactor()
        self._counts_by_inv: dict[str, int] = {}
        self._findings_by_inv: dict[str, dict[str, int]] = {}
        self._engine_by_inv: dict[str, str] = {}

    @property
    def redactor(self) -> PiiRedactor:
        return self._redactor

    @property
    def default_engine(self) -> str:
        return "cloud_dlp" if self._redactor.cloud_dlp_enabled else "regex_fallback"

    def record_external_redactions(
        self,
        invocation_id: str,
        *,
        count: int,
        findings: dict[str, int] | None = None,
        engine: str | None = None,
    ) -> None:
        if engine:
            self._engine_by_inv[invocation_id] = engine
        if count <= 0:
            return
        self._counts_by_inv[invocation_id] = self._counts_by_inv.get(invocation_id, 0) + count
        if findings:
            agg = self._findings_by_inv.setdefault(invocation_id, {})
            for k, v in findings.items():
                agg[k] = agg.get(k, 0) + v

    def get_stats(self, invocation_id: str | None = None) -> dict[str, Any]:
        if invocation_id is None:
            return {
                "pii_redactions_count": sum(self._counts_by_inv.values()),
                "dlp_engine": self.default_engine,
                "findings_by_type": {},
            }
        return {
            "pii_redactions_count": self._counts_by_inv.get(invocation_id, 0),
            "dlp_engine": self._engine_by_inv.get(invocation_id, self.default_engine),
            "findings_by_type": dict(self._findings_by_inv.get(invocation_id) or {}),
        }

    async def on_user_message_callback(
        self,
        *,
        invocation_context: InvocationContext,
        user_message: types.Content,
    ) -> types.Content | None:
        cleaned, cnt, fnd, eng = sanitize_content(user_message, redactor=self._redactor)
        self.record_external_redactions(
            invocation_context.invocation_id,
            count=cnt,
            findings=fnd,
            engine=eng,
        )
        if cnt > 0:
            self._sync_state(invocation_context)
            return cleaned
        self._sync_state(invocation_context)
        return None

    async def on_event_callback(
        self,
        *,
        invocation_context: InvocationContext,
        event: Event,
    ) -> Event | None:
        if event.content is None:
            return None
        cleaned, cnt, fnd, eng = sanitize_content(event.content, redactor=self._redactor)
        self.record_external_redactions(
            invocation_context.invocation_id,
            count=cnt,
            findings=fnd,
            engine=eng,
        )
        if cnt > 0 and cleaned is not None:
            event.content = cleaned
            self._sync_state(invocation_context)
            return event
        return None

    def _sync_state(self, invocation_context: InvocationContext) -> None:
        session = getattr(invocation_context, "session", None)
        if session is None or session.state is None:
            return
        stats = self.get_stats(invocation_context.invocation_id)
        try:
            session.state["pii_redactions_count"] = stats["pii_redactions_count"]
            session.state["dlp_engine"] = stats["dlp_engine"]
        except Exception:
            pass
