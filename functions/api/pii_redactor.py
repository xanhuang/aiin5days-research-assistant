"""Active PII Redaction powered by Google Cloud DLP with deterministic regex fallback.

Self-contained module for the `research-api` Cloud Function (2nd gen).
Scrubs EMAIL_ADDRESS, PHONE_NUMBER, CREDIT_CARD_NUMBER, US_SOCIAL_SECURITY_NUMBER,
IP_ADDRESS, PASSPORT, GCP_API_KEY, and AUTH_TOKEN in Cloud Logs, Memory Bank facts,
and structured JSON payloads before persistence or display.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from typing import Any, Literal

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

# Structural metadata keys whose values are machine IDs/timestamps/enums, not user prose
_SKIP_KEYS: frozenset[str] = frozenset(
    {
        "id",
        "insert_id",
        "report_id",
        "session_id",
        "trace_id",
        "span_id",
        "parent_span_id",
        "timestamp",
        "created_at",
        "updated_at",
        "started_at",
        "completed_at",
        "accessed_at",
        "decided_at",
        "status",
        "severity",
        "service",
        "kind",
        "node_id",
        "from_agent",
        "to_agent",
        "model",
        "version",
        "hitl_interrupt_id",
        "interrupt_id",
        "source",
        "engine",
    }
)

# Deterministic regex patterns (ordered most-specific first to avoid partial overlap)
_GCP_API_KEY_RE = re.compile(r"\bAIza[0-9A-Za-z\-_]{33,42}\b")
_AUTH_TOKEN_RE = re.compile(
    r"(?:Bearer\s+[A-Za-z0-9\-._~+/]{12,}=*|ya29\.[A-Za-z0-9\-._]{12,}|ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,})"
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_SSN_RE = re.compile(r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b")
_CREDIT_CARD_RE = re.compile(r"\b(?:\d[ -]*?){13,19}\b")
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+\d{1,3}[\s.\-]?)?(?:\(\d{3}\)|\b\d{3})[\s.\-]\d{3}[\s.\-]\d{4}(?!\d)"
)
_IPV4_RE = re.compile(
    r"(?<![A-Za-z0-9.\-])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![A-Za-z0-9.\-])"
)
_PASSPORT_RE = re.compile(
    r"(?i)\b(passport(?:\s*(?:no\.?|number|#|:))?\s*)([A-Z]{1,2}\d{6,8}|\d{9})\b"
)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")


def _luhn_valid(digits: str) -> bool:
    if not (13 <= len(digits) <= 19) or not digits.isdigit():
        return False
    total = 0
    reverse = digits[::-1]
    for idx, ch in enumerate(reverse):
        n = ord(ch) - 48
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


@dataclass
class RedactionResult:
    text: str
    redacted_count: int = 0
    findings_by_type: dict[str, int] = field(default_factory=dict)
    engine: Literal["cloud_dlp", "regex_fallback"] = "regex_fallback"


def _regex_redact(text: str) -> tuple[str, dict[str, int]]:
    findings: dict[str, int] = {}

    def _bump(info_type: str, count: int = 1) -> None:
        if count > 0:
            findings[info_type] = findings.get(info_type, 0) + count

    def _sub_simple(pattern: re.Pattern[str], info_type: str, value: str) -> str:
        token = f"[REDACTED_{info_type}]"
        new_val, n = pattern.subn(token, value)
        _bump(info_type, n)
        return new_val

    out = _sub_simple(_GCP_API_KEY_RE, "GCP_API_KEY", text)
    out = _sub_simple(_AUTH_TOKEN_RE, "AUTH_TOKEN", out)
    out = _sub_simple(_EMAIL_RE, "EMAIL_ADDRESS", out)
    out = _sub_simple(_SSN_RE, "US_SOCIAL_SECURITY_NUMBER", out)

    # Credit cards validated with Luhn check to avoid false positives on timestamps/IDs
    def _cc_replace(match: re.Match[str]) -> str:
        raw = match.group(0)
        digits = re.sub(r"\D", "", raw)
        if _luhn_valid(digits):
            _bump("CREDIT_CARD_NUMBER", 1)
            return "[REDACTED_CREDIT_CARD_NUMBER]"
        return raw

    out = _CREDIT_CARD_RE.sub(_cc_replace, out)

    # Phone numbers (skip ISO date prefixes)
    def _phone_replace(match: re.Match[str]) -> str:
        raw = match.group(0)
        if _ISO_DATE_RE.match(raw):
            return raw
        _bump("PHONE_NUMBER", 1)
        return "[REDACTED_PHONE_NUMBER]"

    out = _PHONE_RE.sub(_phone_replace, out)

    def _passport_replace(match: re.Match[str]) -> str:
        _bump("PASSPORT", 1)
        return f"{match.group(1)}[REDACTED_PASSPORT]"

    out = _PASSPORT_RE.sub(_passport_replace, out)
    out = _sub_simple(_IPV4_RE, "IP_ADDRESS", out)
    return (out, findings)


class PiiRedactor:
    """Google Cloud DLP primary redactor with automatic deterministic regex fallback."""

    def __init__(
        self,
        *,
        project_id: str = "",
        enable_cloud_dlp: bool = False,
        dlp_client: Any = None,
        timeout_seconds: float = 3.0,
    ) -> None:
        self.project_id = project_id.strip()
        self.enable_cloud_dlp = bool(
            enable_cloud_dlp
            and self.project_id
            and self.project_id not in {"local-dev-project", "example-gcp-project"}
        )
        self._dlp_client = dlp_client
        self._timeout_seconds = timeout_seconds
        self._lock = threading.Lock()
        self._dlp_init_failed = False

    @property
    def active_engine(self) -> Literal["cloud_dlp", "regex_fallback"]:
        if (self.enable_cloud_dlp or self._dlp_client is not None) and not self._dlp_init_failed:
            return "cloud_dlp"
        return "regex_fallback"

    def _get_dlp_client(self) -> Any | None:
        if self._dlp_client is not None:
            return self._dlp_client
        if not self.enable_cloud_dlp or self._dlp_init_failed:
            return None
        with self._lock:
            if self._dlp_client is None and not self._dlp_init_failed:
                try:
                    from google.cloud import dlp_v2

                    self._dlp_client = dlp_v2.DlpServiceClient()
                except Exception:
                    self._dlp_init_failed = True
                    return None
        return self._dlp_client

    def _build_dlp_configs(self) -> tuple[dict[str, Any], dict[str, Any]]:
        transformations = [
            {
                "info_types": [{"name": it}],
                "primitive_transformation": {
                    "replace_config": {"new_value": {"string_value": f"[REDACTED_{it}]"}}
                },
            }
            for it in DLP_INFO_TYPES
        ]
        inspect_config = {"info_types": [{"name": it} for it in DLP_INFO_TYPES]}
        deidentify_config = {"info_type_transformations": {"transformations": transformations}}
        return (inspect_config, deidentify_config)

    @staticmethod
    def _extract_overview_findings(response: Any) -> dict[str, int]:
        findings: dict[str, int] = {}
        overview = getattr(response, "overview", None)
        for summary in getattr(overview, "transformation_summaries", None) or []:
            info_type = getattr(getattr(summary, "info_type", None), "name", None)
            if info_type:
                count = sum(
                    int(getattr(res, "count", 0))
                    for res in (getattr(summary, "results", None) or [])
                )
                if count > 0:
                    findings[str(info_type)] = findings.get(str(info_type), 0) + count
        return findings

    def _call_cloud_dlp(self, text: str) -> RedactionResult | None:
        client = self._get_dlp_client()
        if client is None or not self.project_id:
            return None

        inspect_config, deidentify_config = self._build_dlp_configs()
        request = {
            "parent": f"projects/{self.project_id}",
            "inspect_config": inspect_config,
            "deidentify_config": deidentify_config,
            "item": {"value": text},
        }
        try:
            response = client.deidentify_content(
                request=request,
                timeout=self._timeout_seconds,
            )
            redacted_text = str(response.item.value)
            findings = self._extract_overview_findings(response)
            # Run deterministic safety net to guarantee zero leakage of custom token formats
            safe_text, regex_findings = _regex_redact(redacted_text)
            for k, v in regex_findings.items():
                findings[k] = findings.get(k, 0) + v
            return RedactionResult(
                text=safe_text,
                redacted_count=sum(findings.values()),
                findings_by_type=findings,
                engine="cloud_dlp",
            )
        except Exception:
            return None

    def _call_cloud_dlp_table_chunk(
        self, chunk: list[str]
    ) -> tuple[list[str], dict[str, int]] | None:
        client = self._get_dlp_client()
        if client is None or not self.project_id or not chunk:
            return None

        inspect_config, deidentify_config = self._build_dlp_configs()
        request = {
            "parent": f"projects/{self.project_id}",
            "inspect_config": inspect_config,
            "deidentify_config": deidentify_config,
            "item": {
                "table": {
                    "headers": [{"name": "v"}],
                    "rows": [{"values": [{"string_value": s}]} for s in chunk],
                }
            },
        }
        try:
            response = client.deidentify_content(
                request=request,
                timeout=max(self._timeout_seconds, 5.0),
            )
            table = getattr(getattr(response, "item", None), "table", None)
            rows = list(getattr(table, "rows", None) or [])
            if len(rows) != len(chunk):
                return None

            findings = self._extract_overview_findings(response)
            out_texts: list[str] = []
            for row in rows:
                vals = list(getattr(row, "values", None) or [])
                raw_val = str(getattr(vals[0], "string_value", "") if vals else "")
                safe_val, regex_findings = _regex_redact(raw_val)
                for k, v in regex_findings.items():
                    findings[k] = findings.get(k, 0) + v
                out_texts.append(safe_val)
            return (out_texts, findings)
        except Exception:
            return None

    def redact_text(self, text: str) -> RedactionResult:
        """Scrub PII from a text string via Cloud DLP (when enabled) or regex fallback."""
        if not text or len(text) < 6:
            return RedactionResult(
                text=text,
                redacted_count=0,
                findings_by_type={},
                engine=self.active_engine,
            )

        if self._dlp_client is not None or self.enable_cloud_dlp:
            dlp_res = self._call_cloud_dlp(text)
            if dlp_res is not None:
                return dlp_res

        cleaned, findings = _regex_redact(text)
        return RedactionResult(
            text=cleaned,
            redacted_count=sum(findings.values()),
            findings_by_type=findings,
            engine="regex_fallback",
        )

    def redact_texts_batch(
        self,
        texts: list[str],
        *,
        max_rows_per_chunk: int = 250,
        max_bytes_per_chunk: int = 200_000,
    ) -> tuple[list[str], int, dict[str, int], Literal["cloud_dlp", "regex_fallback"]]:
        """Scrub many strings in minimal Cloud DLP Table RPCs (deduplicated & chunked)."""
        if not texts:
            return ([], 0, {}, self.active_engine)

        # Deduplicate non-trivial strings so repeated log headers/userAgents only get scanned once
        unique_texts: list[str] = []
        unique_index: dict[str, int] = {}
        for s in texts:
            if s and len(s) >= 6 and s not in unique_index:
                unique_index[s] = len(unique_texts)
                unique_texts.append(s)

        if not unique_texts:
            return (list(texts), 0, {}, self.active_engine)

        use_dlp = self._dlp_client is not None or self.enable_cloud_dlp
        unique_cleaned: list[str] = [""] * len(unique_texts)
        total_findings: dict[str, int] = {}
        used_cloud_dlp = False

        if use_dlp:
            # Partition unique strings into DLP-safe chunks (<=250 rows & <=200 KB)
            chunks: list[tuple[int, list[str]]] = []
            cur_chunk: list[str] = []
            cur_bytes = 0
            cur_start = 0
            for idx, item in enumerate(unique_texts):
                item_bytes = len(item.encode("utf-8", errors="replace"))
                if cur_chunk and (
                    len(cur_chunk) >= max_rows_per_chunk
                    or (cur_bytes + item_bytes) > max_bytes_per_chunk
                ):
                    chunks.append((cur_start, cur_chunk))
                    cur_start = idx
                    cur_chunk = []
                    cur_bytes = 0
                cur_chunk.append(item)
                cur_bytes += item_bytes
            if cur_chunk:
                chunks.append((cur_start, cur_chunk))

            for start_idx, chunk in chunks:
                dlp_chunk = self._call_cloud_dlp_table_chunk(chunk)
                if dlp_chunk is not None:
                    used_cloud_dlp = True
                    scrubbed_list, chunk_findings = dlp_chunk
                    for offset, val in enumerate(scrubbed_list):
                        unique_cleaned[start_idx + offset] = val
                    for k, v in chunk_findings.items():
                        total_findings[k] = total_findings.get(k, 0) + v
                else:
                    for offset, val in enumerate(chunk):
                        cleaned_val, r_findings = _regex_redact(val)
                        unique_cleaned[start_idx + offset] = cleaned_val
                        for k, v in r_findings.items():
                            total_findings[k] = total_findings.get(k, 0) + v
        else:
            for idx, val in enumerate(unique_texts):
                cleaned_val, r_findings = _regex_redact(val)
                unique_cleaned[idx] = cleaned_val
                for k, v in r_findings.items():
                    total_findings[k] = total_findings.get(k, 0) + v

        # Reconstruct output list preserving exact order & count occurrences across duplicates
        results: list[str] = []
        changed_count = 0
        for s in texts:
            if s and len(s) >= 6:
                replaced = unique_cleaned[unique_index[s]]
                if replaced != s:
                    changed_count += 1
                results.append(replaced)
            else:
                results.append(s)

        total_redacted = max(sum(total_findings.values()), changed_count)
        engine_used: Literal["cloud_dlp", "regex_fallback"] = (
            "cloud_dlp" if used_cloud_dlp else "regex_fallback"
        )
        return (results, total_redacted, total_findings, engine_used)

    def redact_structure(self, obj: Any) -> tuple[Any, int, dict[str, int], str]:
        """Recursively redact PII across nested dicts/lists using a single batched DLP pass."""
        collected: list[str] = []

        def _collect(node: Any, key_name: str | None = None) -> None:
            if isinstance(node, str):
                if not (key_name and key_name in _SKIP_KEYS) and len(node) >= 6:
                    collected.append(node)
            elif isinstance(node, list):
                for item in node:
                    _collect(item)
            elif isinstance(node, dict):
                for k, v in node.items():
                    _collect(v, key_name=str(k))

        _collect(obj)
        if not collected:
            return (obj, 0, {}, self.active_engine)

        scrubbed_list, total_count, total_findings, engine_used = self.redact_texts_batch(
            collected
        )
        cursor = 0

        def _rebuild(node: Any, key_name: str | None = None) -> Any:
            nonlocal cursor
            if isinstance(node, str):
                if not (key_name and key_name in _SKIP_KEYS) and len(node) >= 6:
                    val = scrubbed_list[cursor]
                    cursor += 1
                    return val
                return node
            if isinstance(node, list):
                return [_rebuild(item) for item in node]
            if isinstance(node, dict):
                return {k: _rebuild(v, key_name=str(k)) for k, v in node.items()}
            return node

        cleaned = _rebuild(obj)
        return (cleaned, total_count, total_findings, engine_used)
