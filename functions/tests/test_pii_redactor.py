"""Unit tests for Cloud DLP + deterministic regex PII redaction across API & Worker."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

from api.pii_redactor import DLP_INFO_TYPES, PiiRedactor as ApiPiiRedactor
from api.storage import LocalResearchStore
from api.telemetry import record_local_log
from worker.pii_redactor import PiiRedactor as WorkerPiiRedactor


def test_deterministic_regex_redacts_all_supported_pii_types():
    redactor = ApiPiiRedactor(enable_cloud_dlp=False)
    synthetic_api_key = "".join(["AI", "za", "SyTest", "0123456789" * 3])
    sample = (
        "Contact jane.doe@example.com or +1 (415) 555-0199, SSN 123-45-6789, "
        "card 4111-1111-1111-1111, IP 203.0.113.42, passport #AB1234567, "
        f"key {synthetic_api_key} and Bearer super_secret_bearer_token_99."
    )
    res = redactor.redact_text(sample)
    assert res.engine == "regex_fallback"
    assert res.redacted_count >= 8
    assert "jane.doe@example.com" not in res.text
    assert "555-0199" not in res.text
    assert "123-45-6789" not in res.text
    assert "4111-1111-1111-1111" not in res.text
    assert "203.0.113.42" not in res.text
    assert "AB1234567" not in res.text
    assert synthetic_api_key not in res.text
    assert "super_secret_bearer_token_99" not in res.text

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

    # Worker standalone redactor achieves identical scrubbing
    w_res = WorkerPiiRedactor(enable_cloud_dlp=False).redact_text(sample)
    assert w_res.text == res.text


def test_redactor_preserves_dates_and_structural_ids():
    redactor = ApiPiiRedactor(enable_cloud_dlp=False)
    payload = {
        "report_id": "rep_a1b2c3d4e5f6",
        "timestamp": "2026-12-30T15:30:00Z",
        "trace_id": "11112222333344445555666677778888",
        "message": "Published report on 2026-12-30 for analyst@acme.org with note ok",
        "nested": {"contact": "555-234-5678", "count": 42},
    }
    cleaned, count, findings, engine = redactor.redact_structure(payload)
    assert engine == "regex_fallback"
    assert count == 2
    assert findings.get("EMAIL_ADDRESS") == 1
    assert findings.get("PHONE_NUMBER") == 1
    assert cleaned["report_id"] == "rep_a1b2c3d4e5f6"
    assert cleaned["timestamp"] == "2026-12-30T15:30:00Z"
    assert "2026-12-30" in cleaned["message"]
    assert "analyst@acme.org" not in cleaned["message"]
    assert "[REDACTED_EMAIL_ADDRESS]" in cleaned["message"]
    assert cleaned["nested"]["contact"] == "[REDACTED_PHONE_NUMBER]"
    assert cleaned["nested"]["count"] == 42


def test_cloud_dlp_primary_engine_and_automatic_fallback():
    mock_dlp = MagicMock()
    mock_dlp.deidentify_content.return_value = SimpleNamespace(
        item=SimpleNamespace(value="Contact [REDACTED_EMAIL_ADDRESS] for follow-up"),
        overview=SimpleNamespace(
            transformation_summaries=[
                SimpleNamespace(
                    info_type=SimpleNamespace(name="EMAIL_ADDRESS"),
                    results=[SimpleNamespace(count=1)],
                )
            ]
        ),
    )

    redactor = ApiPiiRedactor(
        project_id="prod-project-123",
        enable_cloud_dlp=True,
        dlp_client=mock_dlp,
    )
    res = redactor.redact_text("Contact bob@company.com for follow-up")
    assert res.engine == "cloud_dlp"
    assert res.text == "Contact [REDACTED_EMAIL_ADDRESS] for follow-up"
    assert res.redacted_count == 1
    assert res.findings_by_type["EMAIL_ADDRESS"] == 1
    req = mock_dlp.deidentify_content.call_args.kwargs["request"]
    assert req["parent"] == "projects/prod-project-123"
    configured_types = {it["name"] for it in req["inspect_config"]["info_types"]}
    assert configured_types == set(DLP_INFO_TYPES)

    # Automatic fallback when Cloud DLP throws an error
    failing_dlp = MagicMock()
    failing_dlp.deidentify_content.side_effect = RuntimeError("DLP quota timeout")
    fallback_redactor = ApiPiiRedactor(
        project_id="prod-project-123",
        enable_cloud_dlp=True,
        dlp_client=failing_dlp,
    )
    fb_res = fallback_redactor.redact_text("Email alice@corp.io or SSN 123-45-6789")
    assert fb_res.engine == "regex_fallback"
    assert "alice@corp.io" not in fb_res.text
    assert "123-45-6789" not in fb_res.text
    assert "[REDACTED_EMAIL_ADDRESS]" in fb_res.text
    assert "[REDACTED_US_SOCIAL_SECURITY_NUMBER]" in fb_res.text


def test_api_logs_and_memory_endpoints_scrub_pii(api_client, local_store: LocalResearchStore):
    # Inject raw PII into local log buffer and memory store
    record_local_log(
        {
            "insert_id": "raw_pii_log",
            "timestamp": "2026-12-30T21:00:00Z",
            "severity": "INFO",
            "service": "research-api",
            "trace_id": "abcd1234",
            "message": "User secret.user@domain.com called with SSN 123-45-6789",
            "json_payload": {"caller_phone": "415-555-8899"},
        }
    )
    local_store._memories.setdefault("pii-tester", []).append(
        {
            "id": "mem_raw",
            "fact": "Reach researcher at private.email@example.com or 192.168.10.20",
            "topic": "Contact",
            "updated_at": "2026-12-30T21:00:00Z",
        }
    )

    logs_resp = api_client.get("/api/observability/logs?q=REDACTED")
    # Fetch all logs and verify the injected log has zero raw PII
    all_logs = api_client.get("/api/observability/logs?limit=50").get_json()
    assert all_logs["pii_redacted"] is True
    assert all_logs["dlp_engine"] == "regex_fallback"
    assert all_logs["pii_redaction"]["enabled"] is True
    assert all_logs["pii_redaction"]["total_redacted"] >= 3
    pii_entries = [e for e in all_logs["logs"] if e["insert_id"] == "raw_pii_log"]
    assert len(pii_entries) == 1
    assert "secret.user@domain.com" not in pii_entries[0]["message"]
    assert "123-45-6789" not in pii_entries[0]["message"]
    assert "[REDACTED_EMAIL_ADDRESS]" in pii_entries[0]["message"]
    assert pii_entries[0]["json_payload"]["caller_phone"] == "[REDACTED_PHONE_NUMBER]"
    assert logs_resp.status_code == 200

    mem_resp = api_client.get("/api/memory?user_id=pii-tester")
    assert mem_resp.status_code == 200
    mem_data = mem_resp.get_json()
    assert mem_data["pii_redacted"] is True
    assert mem_data["dlp_engine"] == "regex_fallback"
    assert mem_data["pii_redaction"]["enabled"] is True
    assert "private.email@example.com" not in mem_data["memories"][0]["fact"]
    assert "192.168.10.20" not in mem_data["memories"][0]["fact"]
    assert "[REDACTED_EMAIL_ADDRESS]" in mem_data["memories"][0]["fact"]
    assert "[REDACTED_IP_ADDRESS]" in mem_data["memories"][0]["fact"]


def test_cloud_dlp_batch_table_scrubs_many_logs_in_single_rpc():
    """Verify redact_structure & redact_texts_batch collapse dozens of leaf strings into 1 DLP Table RPC."""

    def _mock_deidentify(request, timeout=None):  # noqa: ARG001
        table = request["item"]["table"]
        out_rows = []
        redactions = 0
        for row in table["rows"]:
            val = row["values"][0]["string_value"]
            if "secret@corp.com" in val:
                val = val.replace("secret@corp.com", "[REDACTED_EMAIL_ADDRESS]")
                redactions += 1
            if "203.0.113.9" in val:
                val = val.replace("203.0.113.9", "[REDACTED_IP_ADDRESS]")
                redactions += 1
            out_rows.append(SimpleNamespace(values=[SimpleNamespace(string_value=val)]))
        return SimpleNamespace(
            item=SimpleNamespace(table=SimpleNamespace(rows=out_rows)),
            overview=SimpleNamespace(
                transformation_summaries=[
                    SimpleNamespace(
                        info_type=SimpleNamespace(name="EMAIL_ADDRESS"),
                        results=[SimpleNamespace(count=redactions)],
                    )
                ]
            ),
        )

    mock_dlp = MagicMock()
    mock_dlp.deidentify_content.side_effect = _mock_deidentify

    redactor = ApiPiiRedactor(
        project_id="prod-project-123",
        enable_cloud_dlp=True,
        dlp_client=mock_dlp,
    )

    # 30 log entries with 60+ leaf strings and repeated IP/UA values
    logs_batch = [
        {
            "insert_id": f"log_{i}",
            "timestamp": "2026-12-30T21:20:00Z",
            "severity": "INFO",
            "service": "research-api",
            "message": f"Request {i} from secret@corp.com",
            "json_payload": {
                "http_request": {
                    "remoteIp": "203.0.113.9",
                    "userAgent": "Mozilla/5.0 Chrome/130",
                }
            },
        }
        for i in range(30)
    ]

    cleaned, total_redacted, _, engine = redactor.redact_structure(logs_batch)
    assert engine == "cloud_dlp"
    # MUST be exactly 1 single Cloud DLP Table RPC for all 30 log entries!
    assert mock_dlp.deidentify_content.call_count == 1
    assert total_redacted >= 30
    assert all("secret@corp.com" not in item["message"] for item in cleaned)
    assert all("[REDACTED_EMAIL_ADDRESS]" in item["message"] for item in cleaned)
    assert all(
        item["json_payload"]["http_request"]["remoteIp"] == "[REDACTED_IP_ADDRESS]"
        for item in cleaned
    )

    # Also test chunking when max_rows_per_chunk is smaller than unique strings
    mock_dlp.reset_mock()
    many = [f"unique message #{i} for secret@corp.com" for i in range(10)]
    out_many, cnt_many, _, eng_many = redactor.redact_texts_batch(many, max_rows_per_chunk=4)
    assert eng_many == "cloud_dlp"
    assert mock_dlp.deidentify_content.call_count == 3  # 4 + 4 + 2 rows
    assert cnt_many == 10
    assert all("secret@corp.com" not in s for s in out_many)
