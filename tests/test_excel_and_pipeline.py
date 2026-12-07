"""End-to-end pipeline and Excel workbook verification tests."""

from __future__ import annotations

import json
from pathlib import Path

from openpyxl import load_workbook

from shopper_risk_backtester.config import PipelineConfig
from shopper_risk_backtester.pipeline import run_pipeline

EXPECTED_SHEETS = [
    "Executive Summary",
    "Rule Scorecard",
    "Marginal Lift & Overlap",
    "Threshold Sensitivity",
    "Flagged Case Sample",
]


def test_full_pipeline_and_excel_workbook_validation(tmp_path: Path) -> None:
    cfg = PipelineConfig(
        reports_dir=tmp_path / "reports",
        figures_dir=tmp_path / "reports" / "figures",
    )
    artifacts = run_pipeline(cfg)

    # 1. Verify JSON artifact
    assert artifacts.metrics_json.exists()
    metrics = json.loads(artifacts.metrics_json.read_text(encoding="utf-8"))
    assert metrics["dataset_summary"]["total_transactions"] == 32_000
    assert len(metrics["rule_scorecard"]) == 6
    assert len(metrics["marginal_lift"]) == 6
    assert len(metrics["threshold_sensitivity"]) >= 20
    assert metrics["flagged_case_sample_count"] == 50

    # 2. Verify all 3 PNG figures exist with valid PNG magic bytes
    for fig_path in (artifacts.fig_scorecard, artifacts.fig_marginal_overlap, artifacts.fig_sensitivity):
        assert fig_path.exists()
        raw = fig_path.read_bytes()
        assert len(raw) > 10_000
        assert raw[:8] == b"\x89PNG\r\n\x1a\n"

    # 3. Re-open Excel workbook with openpyxl and validate all 5 sheets, charts, formats, and filters
    assert artifacts.excel_workbook.exists()
    wb = load_workbook(artifacts.excel_workbook)
    assert wb.sheetnames == EXPECTED_SHEETS

    # Sheet 1: Executive Summary
    ws_exec = wb["Executive Summary"]
    assert len(ws_exec._charts) >= 1
    assert ws_exec["A1"].value is not None
    assert ws_exec["A5"].number_format.startswith("$")

    # Sheet 2: Rule Scorecard
    ws_sc = wb["Rule Scorecard"]
    assert ws_sc.freeze_panes == "A5"
    rule_ids_in_sheet = [ws_sc.cell(row=r, column=1).value for r in range(5, 11)]
    assert rule_ids_in_sheet == ["R01", "R02", "R03", "R04", "R05", "R06"]
    actions_in_sheet = [ws_sc.cell(row=r, column=16).value for r in range(5, 11)]
    assert set(actions_in_sheet) == {"KEEP", "TUNE", "RETIRE"}
    # Verify currency and percentage number formats on Scorecard
    assert "%" in ws_sc.cell(row=5, column=8).number_format
    assert "$" in ws_sc.cell(row=5, column=14).number_format

    # Sheet 3: Marginal Lift & Overlap
    ws_ml = wb["Marginal Lift & Overlap"]
    assert ws_ml.freeze_panes == "A5"
    assert [ws_ml.cell(row=r, column=1).value for r in range(5, 11)] == [
        "R01", "R02", "R03", "R04", "R05", "R06"
    ]
    assert "$" in ws_ml.cell(row=5, column=10).number_format
    # Jaccard matrix diagonal exists and is formatted as percentage
    assert ws_ml.cell(row=15, column=2).value == 1.0
    assert "%" in ws_ml.cell(row=15, column=2).number_format

    # Sheet 4: Threshold Sensitivity
    ws_ts = wb["Threshold Sensitivity"]
    assert ws_ts.freeze_panes == "A5"
    assert ws_ts.max_row >= 24
    assert len(ws_ts._charts) >= 1
    assert "$" in ws_ts.cell(row=5, column=13).number_format

    # Sheet 5: Flagged Case Sample
    ws_fc = wb["Flagged Case Sample"]
    assert ws_fc.freeze_panes == "A5"
    assert ws_fc.auto_filter.ref is not None
    # Header row 4 + 50 sample rows = 54
    assert ws_fc.max_row == 54
    assert ws_fc.cell(row=4, column=15).value == "Analyst_Disposition"
    assert ws_fc.cell(row=4, column=16).value == "Review_Notes"
    # Blank analyst QA columns ready for manual review
    assert ws_fc.cell(row=5, column=15).value in (None, "")
    assert ws_fc.cell(row=5, column=16).value in (None, "")
    wb.close()
