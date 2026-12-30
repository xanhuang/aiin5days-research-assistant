"""Pytest integration test executing the 7-scenario golden evaluation harness."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.eval.run_eval import run_offline_eval


@pytest.mark.asyncio
async def test_golden_eval_suite_passes_all_thresholds(tmp_path: Path) -> None:
    scorecard = await run_offline_eval(output_dir=tmp_path)

    assert scorecard["passed"] is True, f"Golden eval failed: {scorecard['failures']}"
    assert scorecard["result_line"].startswith("RESULT: PASS")
    assert scorecard["cases_total"] == 7
    assert scorecard["cases_passed"] == 7

    for metric_name, summary in scorecard["metrics"].items():
        assert summary["passed"] is True, (
            f"Metric {metric_name} missed threshold: {summary['mean']} < {summary['threshold']}"
        )

    # Verify JSON and Markdown artifacts were generated
    assert (tmp_path / "latest.json").exists()
    assert (tmp_path / "latest.md").exists()
