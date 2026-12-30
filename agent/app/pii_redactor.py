"""Active PII Redaction powered by Google Cloud DLP with deterministic regex fallback.

Inspects and replaces sensitive PII (emails, phone numbers, credit cards, US SSNs,
IP addresses, passports, GCP API keys, and auth tokens) with ``[REDACTED_<INFO_TYPE>]``
markers before persisting to Vertex AI Memory Bank or emitting structured logs / trace spans.
"""

from __future__ import annotations

import logging
import os
import re
from typing import Any, Literal

from pydantic import BaseModel, Field

logger = logging.getLogger("research_agent.pii_redactor")

DLP_INFO_TYPES: tuple[str, ...] = (
    "EMAIL_ADDRESS",
    "PHONE_NUMBER",
    "CREDIT_CARD_NUMBER",
    "US_SOCIAL_SECURITY_NUMBER",
    "IP_ADDRESS",
    "PASSPORT",
    "GCP_API_KEY",
    "AUTH_TOKEN",
)

# Built-in Google Cloud DLP infoTypes (custom secrets handled via regex pre/post-filter)
_CLOUD_DLP_BUILTIN_TYPES: tuple[str, ...] = (
    "EMAIL_ADDRESS",
    "PHONE_NUMBER",
    "CREDIT_CARD_NUMBER",
    "US_SOCIAL_SECURITY_NUMBER",
    "IP_ADDRESS",
    "PASSPORT",
    "GCP_API_KEY",
)


class RedactionResult(BaseModel):
    """Structured outcome of a PII redaction pass."""

    text: str
    redacted_count: int = 0
    findings_by_type: dict[str, int] = Field(default_factory=dict)
    engine: Literal["cloud_dlp", "regex_fallback"] = "regex_fallback"


# High-precision deterministic regex patterns tuned to avoid false positives on
# dates (2026-03-01), report IDs (rep_...), trace IDs, or financial metrics ($350.0B).
_REGEX_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "GCP_API_KEY",
        re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),
    ),
    (
        "AUTH_TOKEN",
        re.compile(
            r"(?i)(?:Bearer\s+[A-Za-z0-9\-._~+/]{16,}=*|\b(?:ghp|gho|ghu|ghs|glpat|sk|pk)_[A-Za-z0-9_\-]{16,}\b|\bsk\x2d[A-Za-z0-9]{20,}\b|\bya29\x2e[A-Za-z0-9_\-]{20,}\b)"
        ),
    ),
    (
        "EMAIL_ADDRESS",
        re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),
    ),
    (
        "US_SOCIAL_SECURITY_NUMBER",
        re.compile(r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b"),
    ),
    (
        "CREDIT_CARD_NUMBER",
        re.compile(
            r"\b(?:4\d{3}|5[1-5]\d{2}|3[47]\d{2}|6(?:011|5\d{2}))(?:[ \-]\d{4}){3}\b|\b(?:4\d{12}(?:\d{3})?|5[1-5]\d{14}|3[47]\d{13}|6011\d{12})\b"
        ),
    ),
    (
        "PASSPORT",
        re.compile(r"(?i)\b(?:passport(?:\s*(?:no\.?|number|#|:))?\s*[:#]?\s*)([A-Z]{1,2}\d{6,9}|\d{9})\b"),
    ),
    (
        "PHONE_NUMBER",
        re.compile(
            r"(?<!\d)(?:\+1[\s\-.]?)?(?:\(\d{3}\)[\s\-.]?|\b\d{3}[\-.])\d{3}[\-.]\d{4}\b|\+\d{1,3}[\s\-.]\d{2,4}[\s\-.]\d{3,4}[\s\-.]\d{3,4}\b"
        ),
    ),
    (
        "IP_ADDRESS",
        re.compile(
            r"(?<!\.)\b(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\b(?!\.\d)"
        ),
    ),
)


def _passes_luhn(digits: str) -> bool:
    if not digits.isdigit() or not (13 <= len(digits) <= 19):
        return False
    total = 0
    reverse = digits[::-1]
    for i, ch in enumerate(reverse):
        n = int(ch)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def _regex_redact(text: str) -> tuple[str, dict[str, int]]:
    """Apply deterministic regex PII redaction."""
    if not text:
        return text, {}

    out = text
    counts: dict[str, int] = {}

    for info_type, pattern in _REGEX_RULES:
        placeholder = f"[REDACTED_{info_type}]"

        if info_type == "CREDIT_CARD_NUMBER":
            def _cc_sub(m: re.Match[str], ph: str = placeholder, it: str = info_type) -> str:
                raw = m.group(0)
                digits = re.sub(r"\D", "", raw)
                # Accept Luhn-valid cards OR classic 4x4 grouped test card numbers
                if _passes_luhn(digits) or bool(re.match(r"^\d{4}([ \-]\d{4}){3}$", raw)):
                    counts[it] = counts.get(it, 0) + 1
                    return ph
                return raw

            out = pattern.sub(_cc_sub, out)
        elif info_type == "PASSPORT":
            def _pass_sub(m: re.Match[str], ph: str = placeholder, it: str = info_type) -> str:
                counts[it] = counts.get(it, 0) + 1
                full = m.group(0)
                val = m.group(1)
                prefix = full[: full.rfind(val)]
                return f"{prefix}{ph}"

            out = pattern.sub(_pass_sub, out)
        else:
            def _std_sub(m: re.Match[str], ph: str = placeholder, it: str = info_type) -> str:
                counts[it] = counts.get(it, 0) + 1
                return ph

            out = pattern.sub(_std_sub, out)

    return out, counts


class PiiRedactor:
    """Hybrid PII redactor using Google Cloud DLP with automatic deterministic regex fallback."""

    def __init__(
        self,
        *,
        project_id: str | None = None,
        enable_cloud_dlp: bool | None = None,
        timeout_seconds: float = 3.0,
    ) -> None:
        self._project_id = (
            project_id
            if project_id is not None
            else (os.getenv("GCP_PROJECT_ID") or os.getenv("GOOGLE_CLOUD_PROJECT") or "")
        ).strip()
        if enable_cloud_dlp is None:
            raw = os.getenv("ENABLE_CLOUD_DLP", "false").strip().lower()
            self._enable_cloud_dlp = raw in {"1", "true", "yes", "on"}
        else:
            self._enable_cloud_dlp = enable_cloud_dlp
        self._timeout_seconds = timeout_seconds
        self._dlp_client: Any | None = None
        self._dlp_init_failed = False

    @property
    def cloud_dlp_enabled(self) -> bool:
        return bool(self._enable_cloud_dlp and self._project_id and not self._dlp_init_failed)

    def _get_dlp_client(self) -> Any | None:
        if not self.cloud_dlp_enabled:
            return None
        if self._dlp_client is None:
            try:
                from google.cloud import dlp_v2

                self._dlp_client = dlp_v2.DlpServiceClient()
            except Exception as exc:
                logger.warning("Cloud DLP client unavailable (%s); using regex fallback.", exc)
                self._dlp_init_failed = True
                self._dlp_client = None
        return self._dlp_client

    def _deidentify_with_cloud_dlp(self, text: str) -> RedactionResult | None:
        client = self._get_dlp_client()
        if client is None:
            return None
        try:
            parent = f"projects/{self._project_id}/locations/global"
            inspect_config = {
                "info_types": [{"name": t} for t in _CLOUD_DLP_BUILTIN_TYPES],
            }
            transformations = [
                {
                    "info_types": [{"name": t}],
                    "primitive_transformation": {
                        "replace_config": {
                            "new_value": {"string_value": f"[REDACTED_{t}]"},
                        }
                    },
                }
                for t in _CLOUD_DLP_BUILTIN_TYPES
            ]
            deidentify_config = {
                "info_type_transformations": {
                    "transformations": transformations,
                }
            }
            response = client.deidentify_content(
                request={
                    "parent": parent,
                    "inspect_config": inspect_config,
                    "deidentify_config": deidentify_config,
                    "item": {"value": text},
                },
                timeout=self._timeout_seconds,
            )
            redacted_text = str(response.item.value)
            findings: dict[str, int] = {}
            overview = getattr(response, "overview", None)
            for summary in getattr(overview, "transformation_summaries", None) or []:
                it = getattr(getattr(summary, "info_type", None), "name", None) or "PII"
                for res in getattr(summary, "results", None) or []:
                    cnt = int(getattr(res, "count", 0) or 0)
                    if cnt > 0:
                        findings[it] = findings.get(it, 0) + cnt

            # Run lightweight deterministic post-filter for custom AUTH_TOKEN / GCP_API_KEY patterns
            final_text, extra_counts = _regex_redact(redacted_text)
            for k, v in extra_counts.items():
                findings[k] = findings.get(k, 0) + v

            return RedactionResult(
                text=final_text,
                redacted_count=sum(findings.values()),
                findings_by_type=findings,
                engine="cloud_dlp",
            )
        except Exception as exc:
            logger.warning("Cloud DLP deidentify_content failed (%s); falling back to regex.", exc)
            return None

    def redact_text(self, text: str) -> RedactionResult:
        """Redact PII from text via Cloud DLP (when enabled) or deterministic regex fallback."""
        if not text:
            return RedactionResult(
                text=text,
                redacted_count=0,
                findings_by_type={},
                engine="cloud_dlp" if self.cloud_dlp_enabled else "regex_fallback",
            )

        if self.cloud_dlp_enabled:
            dlp_res = self._deidentify_with_cloud_dlp(text)
            if dlp_res is not None:
                return dlp_res

        redacted_text, counts = _regex_redact(text)
        return RedactionResult(
            text=redacted_text,
            redacted_count=sum(counts.values()),
            findings_by_type=counts,
            engine="regex_fallback",
        )

    def redact_structure(self, obj: Any) -> tuple[Any, RedactionResult]:
        """Recursively redact PII across nested dicts, lists, tuples, and strings."""
        total_counts: dict[str, int] = {}
        used_engine: Literal["cloud_dlp", "regex_fallback"] = (
            "cloud_dlp" if self.cloud_dlp_enabled else "regex_fallback"
        )

        def _walk(val: Any) -> Any:
            nonlocal used_engine
            if isinstance(val, str):
                res = self.redact_text(val)
                if res.engine == "cloud_dlp":
                    used_engine = "cloud_dlp"
                for k, v in res.findings_by_type.items():
                    total_counts[k] = total_counts.get(k, 0) + v
                return res.text
            if isinstance(val, dict):
                return {k: _walk(v) for k, v in val.items()}
            if isinstance(val, list):
                return [_walk(item) for item in val]
            if isinstance(val, tuple):
                return tuple(_walk(item) for item in val)
            return val

        cleaned = _walk(obj)
        summary = RedactionResult(
            text="",
            redacted_count=sum(total_counts.values()),
            findings_by_type=total_counts,
            engine=used_engine,
        )
        return cleaned, summary


_default_redactor: PiiRedactor | None = None


def get_default_redactor() -> PiiRedactor:
    global _default_redactor
    if _default_redactor is None:
        _default_redactor = PiiRedactor()
    return _default_redactor


def redact_text(text: str, *, redactor: PiiRedactor | None = None) -> RedactionResult:
    return (redactor or get_default_redactor()).redact_text(text)


def redact_structure(obj: Any, *, redactor: PiiRedactor | None = None) -> tuple[Any, RedactionResult]:
    return (redactor or get_default_redactor()).redact_structure(obj)
