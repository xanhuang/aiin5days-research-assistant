"""Unit tests for GuidedToolErrorRecoveryPlugin, PiiRedactor (Cloud DLP + regex), and PiiRedactionPlugin."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from google.adk.events.event import Event
from google.adk.sessions import Session
from google.genai import types

from app.pii_redactor import PiiRedactor, redact_structure, redact_text
from app.plugins.pii_redaction import PiiRedactionPlugin, sanitize_session_for_memory
from app.plugins.tool_error_recovery import GuidedToolErrorRecoveryPlugin, classify_error


def test_pii_redactor_scrubs_all_eight_info_types_without_false_positives() -> None:
    redactor = PiiRedactor(project_id="", enable_cloud_dlp=False)
    synthetic_api_key = "".join(["AI", "za", "SyD-ExampleKey1234567890abcdefghijk"])
    synthetic_jwt_header = "".join(["eyJ", "hbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"])
    synthetic_jwt = f"{synthetic_jwt_header}.payload.sig"
    sample = (
        "Contact jane.doe@example.com or call (415) 555-0199. "
        "SSN: 123-45-6789, Card: 4532-1488-0343-6467, IP: 192.168.1.42, "
        f"Passport #: AB1234567, Key: {synthetic_api_key}, "
        f"Header: Bearer {synthetic_jwt}"
    )
    res = redactor.redact_text(sample)
    assert res.engine == "regex_fallback"
    assert res.redacted_count >= 8
    for expected_marker in (
        "[REDACTED_EMAIL_ADDRESS]",
        "[REDACTED_PHONE_NUMBER]",
        "[REDACTED_US_SOCIAL_SECURITY_NUMBER]",
        "[REDACTED_CREDIT_CARD_NUMBER]",
        "[REDACTED_IP_ADDRESS]",
        "[REDACTED_PASSPORT]",
        "[REDACTED_GCP_API_KEY]",
        "[REDACTED_AUTH_TOKEN]",
    ):
        assert expected_marker in res.text
    for raw in (
        "jane.doe@example.com",
        "(415) 555-0199",
        "123-45-6789",
        "4532-1488-0343-6467",
        "192.168.1.42",
        "AB1234567",
        synthetic_api_key,
        synthetic_jwt_header,
    ):
        assert raw not in res.text

    # Ensure zero false positives on normal dates, financial numbers, report IDs, and trace IDs
    benign = (
        "On 1965-08-09 and 2026-03-01, Alphabet reported $350.0B revenue (+13.9% YoY), "
        "report_id=rep_abc123def456, trace_id=4bf92f3577b34da6a3ce929d0e0e4736, v2.17.1."
    )
    benign_res = redactor.redact_text(benign)
    assert benign_res.redacted_count == 0
    assert benign_res.text == benign


def test_pii_redactor_uses_cloud_dlp_when_enabled_and_falls_back_on_error() -> None:
    redactor = PiiRedactor(project_id="example-gcp-project", enable_cloud_dlp=True)

    class FakeDlpClient:
        def deidentify_content(self, *, request: dict[str, Any], timeout: float) -> Any:
            assert request["parent"] == "projects/example-gcp-project/locations/global"
            val = request["item"]["value"].replace("alice@example.com", "[REDACTED_EMAIL_ADDRESS]")
            return SimpleNamespace(
                item=SimpleNamespace(value=val),
                overview=SimpleNamespace(
                    transformation_summaries=[
                        SimpleNamespace(
                            info_type=SimpleNamespace(name="EMAIL_ADDRESS"),
                            results=[SimpleNamespace(count=1)],
                        )
                    ]
                ),
            )

    redactor._dlp_client = FakeDlpClient()
    res = redactor.redact_text("User alice@example.com asked for analysis")
    assert res.engine == "cloud_dlp"
    assert res.redacted_count == 1
    assert res.findings_by_type["EMAIL_ADDRESS"] == 1
    assert "alice@example.com" not in res.text

    # Simulate Cloud DLP timeout -> graceful fallback to regex_fallback
    class BrokenDlpClient:
        def deidentify_content(self, **kwargs: Any) -> Any:
            raise TimeoutError("DLP deadline exceeded")

    redactor._dlp_client = BrokenDlpClient()
    fallback_res = redactor.redact_text("Fallback alice@example.com")
    assert fallback_res.engine == "regex_fallback"
    assert "[REDACTED_EMAIL_ADDRESS]" in fallback_res.text
    assert "alice@example.com" not in fallback_res.text


def test_redact_structure_and_session_memory_scrub() -> None:
    redactor = PiiRedactor(project_id="", enable_cloud_dlp=False)
    nested = {
        "user": "bob@example.com",
        "items": ["call 415-555-0100", {"ssn": "123-45-6789", "count": 42}],
    }
    cleaned, summary = redact_structure(nested, redactor=redactor)
    assert summary.redacted_count == 3
    assert cleaned["user"] == "[REDACTED_EMAIL_ADDRESS]"
    assert "[REDACTED_PHONE_NUMBER]" in cleaned["items"][0]
    assert cleaned["items"][1]["ssn"] == "[REDACTED_US_SOCIAL_SECURITY_NUMBER]"
    assert cleaned["items"][1]["count"] == 42

    sess = Session(id="s-mem", app_name="app", user_id="u1", events=[])
    sess.events.append(
        Event(
            author="user",
            content=types.Content(
                role="user",
                parts=[types.Part.from_text(text="Email me at secret@example.com with SSN 123-45-6789")],
            ),
        )
    )
    cnt, findings, engine = sanitize_session_for_memory(sess, redactor=redactor)
    assert cnt == 2
    assert findings["EMAIL_ADDRESS"] == 1
    assert findings["US_SOCIAL_SECURITY_NUMBER"] == 1
    assert engine == "regex_fallback"
    scrubbed_text = sess.events[0].content.parts[0].text
    assert "secret@example.com" not in scrubbed_text
    assert "123-45-6789" not in scrubbed_text


@pytest.mark.asyncio
async def test_guided_tool_error_recovery_plugin_handles_exceptions_empty_and_exhaustion() -> None:
    redactor = PiiRedactor(project_id="", enable_cloud_dlp=False)
    plugin = GuidedToolErrorRecoveryPlugin(max_attempts=2, redactor=redactor)
    fake_tool = SimpleNamespace(name="market_lookup")
    fake_ctx = SimpleNamespace(invocation_id="inv-rec-1", state={})

    # 1. Exception interception (rate_limit + PII in error message)
    p1 = await plugin.on_tool_error_callback(
        tool=fake_tool,
        tool_args={"q": "GOOGL"},
        tool_context=fake_ctx,
        error=RuntimeError("429 RESOURCE_EXHAUSTED for admin@example.com"),
    )
    assert p1 is not None
    assert p1["status"] == "error_recoverable"
    assert p1["tool_name"] == "market_lookup"
    assert p1["error_category"] == "rate_limit"
    assert p1["attempt"] == 1
    assert p1["max_attempts"] == 2
    assert "admin@example.com" not in p1["error_message"]
    assert "[REDACTED_EMAIL_ADDRESS]" in p1["error_message"]
    assert "retry" in p1["recovery_instructions"].lower()
    assert p1["fallback_action"]

    # 2. Second failure exhausts retry budget -> instructs NOT to retry again
    p2 = await plugin.on_tool_error_callback(
        tool=fake_tool,
        tool_args={"q": "GOOGL"},
        tool_context=fake_ctx,
        error=TimeoutError("Upstream deadline exceeded"),
    )
    assert p2 is not None
    assert p2["error_category"] == "timeout"
    assert p2["attempt"] == 2
    assert "do not retry" in p2["recovery_instructions"].lower()

    # 3. Soft empty-result interception in after_tool_callback
    fake_tool2 = SimpleNamespace(name="filing_search")
    p3 = await plugin.after_tool_callback(
        tool=fake_tool2,
        tool_args={"q": "nonexistent"},
        tool_context=fake_ctx,
        result={"status": "ok", "results": []},
    )
    assert p3 is not None
    assert p3["status"] == "error_recoverable"
    assert p3["error_category"] == "empty_results"
    assert "broaden" in p3["recovery_instructions"].lower()

    # 4. Healthy tool response passes through unmodified (returns None)
    p4 = await plugin.after_tool_callback(
        tool=fake_tool2,
        tool_args={"q": "alphabet"},
        tool_context=fake_ctx,
        result={"status": "ok", "results": [{"revenue": 350}]},
    )
    assert p4 is None

    # 5. Model error callback records recovery metadata and returns None for retry layer
    model_ctx = SimpleNamespace(invocation_id="inv-rec-1", agent_name="planner", state={})
    model_res = await plugin.on_model_error_callback(
        callback_context=model_ctx,
        llm_request=SimpleNamespace(model="gemini-helium"),
        error=ValueError("Invalid schema parameter"),
    )
    assert model_res is None
    assert len(plugin.get_recovery_events("inv-rec-1")) == 4

    assert classify_error("HTTP 400 Bad Request: missing required argument") == "invalid_arguments"
    assert classify_error("503 Service Unavailable") == "upstream_error"
    assert redact_text("clean text", redactor=redactor).redacted_count == 0
    assert PiiRedactionPlugin(redactor=redactor).default_engine == "regex_fallback"


@pytest.mark.asyncio
async def test_observability_scrubs_error_spans_and_progress_store_hydrates_on_cold_resume(
    tmp_path,
) -> None:
    from app.config import AgentSettings
    from app.observability import ObservabilityPlugin
    from app.progress_store import ProgressStore

    cfg = AgentSettings(
        gcp_project_id="",
        gcp_region="us-central1",
        gemini_model_id="gemini-helium",
        gemini_model_location="global",
        use_vertexai=True,
        agent_engine_id="",
        reports_bucket_name="",
        firestore_database="",
        enable_telemetry=False,
        disable_gcp_storage=True,
        local_artifacts_dir=str(tmp_path),
        max_review_iterations=2,
        max_parallel_subtopics=5,
        enable_cloud_dlp=False,
    )
    redactor = PiiRedactor(project_id="", enable_cloud_dlp=False)
    obs = ObservabilityPlugin(cfg, redactor=redactor)

    inv_ctx = SimpleNamespace(branch="root")
    cb_ctx = SimpleNamespace(
        invocation_id="inv-err-pii",
        agent_name="planner",
        state={"report_id": "rep_err"},
        _invocation_context=inv_ctx,
    )
    agent = SimpleNamespace(name="planner")
    tool = SimpleNamespace(name="search_tool")

    await obs.before_agent_callback(agent=agent, callback_context=cb_ctx)
    await obs.on_agent_error_callback(
        agent=agent,
        callback_context=cb_ctx,
        error=RuntimeError("Failed for victim@example.com SSN 123-45-6789"),
    )
    await obs.before_model_callback(
        callback_context=cb_ctx, llm_request=SimpleNamespace(model="gemini-helium")
    )
    await obs.on_model_error_callback(
        callback_context=cb_ctx,
        llm_request=SimpleNamespace(model="gemini-helium"),
        error=RuntimeError("Quota error for 415-555-0199"),
    )
    await obs.before_tool_callback(tool=tool, tool_args={}, tool_context=cb_ctx)
    await obs.on_tool_error_callback(
        tool=tool,
        tool_args={},
        tool_context=cb_ctx,
        error=RuntimeError("Tool token Bearer secret_token_1234567890abcdef rejected"),
    )

    telemetry = obs.get_telemetry(invocation_id="inv-err-pii")
    assert len(telemetry.spans) == 3
    for sp in telemetry.spans:
        assert sp.error is not None
        assert "victim@example.com" not in sp.error
        assert "123-45-6789" not in sp.error
        assert "415-555-0199" not in sp.error
        assert "secret_token_1234567890abcdef" not in sp.error
    assert telemetry.pii_redactions_count >= 4

    # Verify cold-container ProgressStore hydrates prior Firestore events before appending approval
    store = ProgressStore(cfg)
    writes: list[dict[str, Any]] = []
    store._write_doc = lambda rid, payload: writes.append(payload)  # type: ignore[method-assign]
    store._read_doc = lambda rid: {  # type: ignore[method-assign]
        "stages": [
            {"id": "planning", "label": "Planning", "status": "running", "detail": "Prior stage"},
        ],
        "recalled_memories": ["Prefers CFO tables"],
        "review_iteration": 0,
        "agent_events": [
            {
                "id": "evt_prior_01",
                "timestamp": "2026-03-01T00:00:00Z",
                "from_agent": "planner",
                "to_agent": "plan_approval_gate",
                "node_id": "plan_approval_gate",
                "kind": "approval",
                "label": "Awaiting Human Plan Confirmation",
                "detail": "Prior HITL pause event",
                "status": "running",
            }
        ],
    }

    store.record_plan_approved(report_id="rep_cold_hyd", notes="Go", edited=True, subtopics_count=3)
    assert len(writes) == 1
    events_written = writes[0]["agent_events"]
    assert len(events_written) == 2
    assert events_written[0]["id"] == "evt_prior_01"
    assert events_written[1]["label"] == "Research Plan Approved by User"
