"""Grounding metadata citation extraction, deduplication, and callback helpers."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from google.adk.agents.callback_context import CallbackContext
from google.adk.models.llm_response import LlmResponse

from .schemas import CitationSource

_TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "gclid",
    "fbclid",
    "ref",
    "ref_src",
}


def canonicalize_url(url: str) -> str:
    """Normalize a URL for reliable deduplication while preserving target resource."""
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parsed = urlparse(raw)
        if not parsed.scheme or not parsed.netloc:
            return raw
        filtered_query = [
            (k, v)
            for k, v in parse_qsl(parsed.query, keep_blank_values=False)
            if k.lower() not in _TRACKING_PARAMS
        ]
        normalized_path = parsed.path.rstrip("/") or "/"
        return urlunparse(
            (
                parsed.scheme.lower(),
                parsed.netloc.lower(),
                normalized_path,
                "",
                urlencode(filtered_query),
                "",
            )
        )
    except Exception:
        return raw


def extract_domain(url: str, fallback: str = "") -> str:
    """Extract a clean hostname (without leading www.) from a URL."""
    try:
        host = urlparse(url).netloc.lower().strip()
        if host.startswith("www."):
            host = host[4:]
        if host:
            return host
    except Exception:
        pass
    cleaned = (fallback or "").strip().lower()
    if cleaned.startswith("www."):
        cleaned = cleaned[4:]
    return cleaned or "web"


def extract_grounding_payload(
    grounding_metadata: Any,
    *,
    accessed_at: str | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Extract raw citation dicts and web search queries from Gemini grounding_metadata.

    Supports both google-genai Pydantic ``GroundingMetadata`` objects and plain dicts.
    """
    if grounding_metadata is None:
        return [], []

    timestamp = accessed_at or datetime.now(UTC).isoformat()

    def _get(obj: Any, attr: str, default: Any = None) -> Any:
        if isinstance(obj, dict):
            return obj.get(attr, default)
        return getattr(obj, attr, default)

    raw_queries = _get(grounding_metadata, "web_search_queries") or []
    queries = [str(q).strip() for q in raw_queries if str(q).strip()]

    # Build map of chunk_index -> best supporting text snippet from grounding_supports
    chunk_snippets: dict[int, str] = {}
    supports = _get(grounding_metadata, "grounding_supports") or []
    for support in supports:
        segment = _get(support, "segment")
        seg_text = str(_get(segment, "text", "") or "").strip()
        indices = _get(support, "grounding_chunk_indices") or []
        if seg_text:
            for idx in indices:
                if isinstance(idx, int) and idx not in chunk_snippets:
                    chunk_snippets[idx] = seg_text[:320]

    chunks = _get(grounding_metadata, "grounding_chunks") or []
    extracted: list[dict[str, Any]] = []
    for idx, chunk in enumerate(chunks):
        web = _get(chunk, "web")
        if web is None:
            continue
        uri = str(_get(web, "uri") or "").strip()
        title = str(_get(web, "title") or "").strip()
        domain_hint = str(_get(web, "domain") or "").strip()
        if not uri:
            continue
        domain = extract_domain(uri, fallback=domain_hint or title)
        if not title:
            title = domain
        extracted.append(
            {
                "title": title,
                "url": uri,
                "domain": domain,
                "snippet": chunk_snippets.get(idx, ""),
                "accessed_at": timestamp,
            }
        )

    return extracted, queries


def deduplicate_and_number_citations(
    raw_citations: list[dict[str, Any] | CitationSource],
) -> list[CitationSource]:
    """Deduplicate citations by canonical URL (or title+domain) and assign sequential 1..N IDs."""
    seen: dict[str, dict[str, Any]] = {}
    ordered_keys: list[str] = []

    for item in raw_citations:
        data = item.model_dump() if isinstance(item, CitationSource) else dict(item)
        url = str(data.get("url") or "").strip()
        if not url:
            continue
        canon = canonicalize_url(url)
        title = str(data.get("title") or "").strip()
        domain = extract_domain(url, fallback=str(data.get("domain") or ""))
        key = canon or f"{domain}::{title.lower()}"

        if key not in seen:
            seen[key] = {
                "title": title or domain,
                "url": url,
                "domain": domain,
                "snippet": str(data.get("snippet") or "").strip(),
                "accessed_at": str(data.get("accessed_at") or datetime.now(UTC).isoformat()),
            }
            ordered_keys.append(key)
        else:
            existing = seen[key]
            # Prefer richer title / snippet when merging duplicates
            if len(title) > len(existing["title"]) and not title.startswith("http"):
                existing["title"] = title
            snippet = str(data.get("snippet") or "").strip()
            if len(snippet) > len(existing["snippet"]):
                existing["snippet"] = snippet

    return [
        CitationSource(id=idx, **seen[key])
        for idx, key in enumerate(ordered_keys, start=1)
    ]


def select_top_citations(
    citations: list[CitationSource],
    *,
    max_citations: int = 35,
    max_per_domain: int = 3,
) -> list[CitationSource]:
    """Select the highest-signal diverse subset of deduplicated citations and renumber 1..N.

    Prioritizes citations that have supporting snippets and informative titles, while
    enforcing domain diversity so no single site crowds out other verified sources.
    """
    if max_citations <= 0 or len(citations) <= max_citations:
        return [c.model_copy(update={"id": i}) for i, c in enumerate(citations, start=1)]

    def _quality_score(src: CitationSource) -> tuple[int, int, int, int]:
        has_snippet = 1 if len(src.snippet.strip()) >= 20 else 0
        non_redirect = 0 if "vertexaisearch.cloud.google.com" in src.url else 1
        title_informative = 1 if len(src.title.strip()) >= 12 and not src.title.startswith("http") else 0
        snippet_len = min(len(src.snippet.strip()), 240)
        return (has_snippet, title_informative, non_redirect, snippet_len)

    ranked = sorted(citations, key=_quality_score, reverse=True)
    selected: list[CitationSource] = []
    overflow: list[CitationSource] = []
    domain_counts: dict[str, int] = {}

    for src in ranked:
        dom = src.domain.lower()
        count = domain_counts.get(dom, 0)
        if count < max_per_domain:
            selected.append(src)
            domain_counts[dom] = count + 1
            if len(selected) >= max_citations:
                break
        else:
            overflow.append(src)

    if len(selected) < max_citations:
        needed = max_citations - len(selected)
        selected.extend(overflow[:needed])

    return [c.model_copy(update={"id": idx}) for idx, c in enumerate(selected, start=1)]


def make_grounding_capture_callback(
    *,
    state_prefix: str,
    use_branch_key: bool = False,
) -> Callable[[CallbackContext, LlmResponse], LlmResponse | None]:
    """Create an ADK ``after_model_callback`` that captures real grounding citations into state.

    When ``use_branch_key=True`` (used inside parallel workers), citations and search queries
    are isolated under a branch-scoped state key so concurrent sub-agents never overwrite
    each other's grounding records.
    """

    async def _capture_grounding(
        callback_context: CallbackContext,
        llm_response: LlmResponse,
    ) -> LlmResponse | None:
        citations, queries = extract_grounding_payload(
            getattr(llm_response, "grounding_metadata", None)
        )
        if not citations and not queries:
            return None

        suffix = ""
        if use_branch_key:
            inv_ctx = getattr(callback_context, "_invocation_context", None)
            branch = getattr(inv_ctx, "branch", None) or callback_context.agent_name
            safe_branch = str(branch).replace(".", "_").replace("/", "_").replace("@", "_")
            suffix = f"_{safe_branch}"

        cit_key = f"{state_prefix}_citations{suffix}"
        qry_key = f"{state_prefix}_queries{suffix}"

        existing_cits = list(callback_context.state.get(cit_key) or [])
        existing_cits.extend(citations)
        callback_context.state[cit_key] = existing_cits

        existing_qrys = list(callback_context.state.get(qry_key) or [])
        for q in queries:
            if q not in existing_qrys:
                existing_qrys.append(q)
        callback_context.state[qry_key] = existing_qrys

        return None

    return _capture_grounding
