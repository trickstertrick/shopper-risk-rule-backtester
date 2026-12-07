"""Executive-grade automated Excel decision report generator using openpyxl."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from shopper_risk_backtester.backtester import BacktestResult

# Executive Navy & Slate Theme
NAVY = "1B365D"
SLATE = "334155"
ICE = "EEF2F7"
WHITE = "FFFFFF"
BORDER_COLOR = "CBD5E1"
KPI_BG = "F8FAFC"
MUTED_TEXT = "475569"

ACTION_STYLES: dict[str, tuple[str, str]] = {
    "KEEP": ("DCFCE7", "166534"),    # Soft green fill, dark green font
    "TUNE": ("FEF3C7", "92400E"),    # Soft amber fill, dark amber font
    "RETIRE": ("FEE2E2", "991B1B"),  # Soft red fill, dark red font
}

THIN_SIDE = Side(style="thin", color=BORDER_COLOR)
MED_NAVY = Side(style="medium", color=NAVY)
CELL_BORDER = Border(left=THIN_SIDE, right=THIN_SIDE, top=THIN_SIDE, bottom=THIN_SIDE)
KPI_BORDER = Border(left=MED_NAVY, right=THIN_SIDE, top=THIN_SIDE, bottom=THIN_SIDE)

FMT_INT = "#,##0"
FMT_USD = "$#,##0.00;($#,##0.00);$0.00"
FMT_USD_WHOLE = "$#,##0;($#,##0);$0"
FMT_PCT = "0.00%"
FMT_DEC1 = "0.0"


def _style_banner(ws: Worksheet, title: str, subtitle: str, max_col: int) -> None:
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_col)
    c1 = ws.cell(row=1, column=1, value=title)
    c1.font = Font(name="Calibri", size=15, bold=True, color=WHITE)
    c1.fill = PatternFill("solid", fgColor=NAVY)
    c1.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 30

    c2 = ws.cell(row=2, column=1, value=subtitle)
    c2.font = Font(name="Calibri", size=10, italic=True, color="E2E8F0")
    c2.fill = PatternFill("solid", fgColor=SLATE)
    c2.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[2].height = 20


def _style_header_row(ws: Worksheet, row_idx: int, headers: list[str], start_col: int = 1) -> None:
    fill = PatternFill("solid", fgColor=NAVY)
    font = Font(name="Calibri", size=10, bold=True, color=WHITE)
    ws.row_dimensions[row_idx].height = 26
    for offset, text in enumerate(headers):
        cell = ws.cell(row=row_idx, column=start_col + offset, value=text)
        cell.fill = fill
        cell.font = font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = CELL_BORDER


def _autofit_columns(ws: Worksheet, min_width: float = 10.0, max_width: float = 42.0) -> None:
    for col_cells in ws.columns:
        col_letter = get_column_letter(col_cells[0].column)
        best = min_width
        for cell in col_cells:
            if cell.row in (1, 2):
                continue
            val = cell.value
            if val is None:
                continue
            text = str(val)
            # Account for formatted numeric display width
            if isinstance(val, (int, float)):
                length = max(10, len(f"{val:,.2f}") + 3)
            else:
                lines = text.splitlines()
                length = (max(len(line) for line in lines) if lines else 0) + 3
            best = max(best, length)
        ws.column_dimensions[col_letter].width = min(max_width, best)


def _interpolate_blue_hex(value: float) -> str:
    """Map [0.0, 1.0] to a crisp blue heatmap fill color (light ice to deep navy-blue)."""
    v = max(0.0, min(1.0, float(value)))
    r = int(round(248 - v * (248 - 30)))
    g = int(round(250 - v * (250 - 64)))
    b = int(round(252 - v * (252 - 175)))
    return f"{r:02X}{g:02X}{b:02X}"


def _build_executive_summary(wb: Workbook, result: BacktestResult) -> None:
    ws = wb.active
    ws.title = "Executive Summary"
    ws.views.sheetView[0].showGridLines = True

    oot = result.dataset_summary["backtest_oot"]
    active = result.active_stack_metrics
    rec = result.recommended_stack_metrics
    tuned = result.tuned_recommended_stack_metrics
    split = result.metadata["split"]
    econ = result.metadata["economics"]

    _style_banner(
        ws,
        "Shopper Risk Operations — BNPL Fraud Rule Backtest & Governance Audit",
        (
            f"Out-of-Time Evaluation: Days {split['calibration_days'] + 1}-{split['total_days']} "
            f"({split['backtest_window'][0][:10]} to {split['backtest_window'][1][:10]}) | "
            f"Pay-in-4 Economics: {econ['chargeback_loss_ratio']:.0%} CB Loss, "
            f"${econ['dispute_fee_usd']:.0f} Dispute Fee, {econ['merchant_margin_rate']:.1%} MDR, "
            f"${econ['false_decline_ltv_usd']:.0f} LTV Churn"
        ),
        max_col=8,
    )

    # KPI Cards (2 rows x 3 cards across columns A-H)
    kpi_specs = [
        ("OOT GMV ($)", oot["gmv_usd"], FMT_USD_WHOLE, f"{oot['transactions']:,} OOT orders"),
        (
            "Baseline Fraud Loss ($)",
            oot["baseline_fraud_loss_usd"],
            FMT_USD_WHOLE,
            f"{oot['fraud_transactions']:,} fraud tx ({oot['fraud_rate']:.2%})",
        ),
        (
            "Active Stack Savings ($)",
            active["chargeback_saved_usd"],
            FMT_USD_WHOLE,
            f"{active['recall']:.1%} fraud recall ({active['fpd_recall']:.1%} FPD)",
        ),
        (
            "Active Stack Net Value ($)",
            active["net_economic_value_usd"],
            FMT_USD_WHOLE,
            f"After ${active['false_decline_cost_usd']:,.0f} FD cost",
        ),
        (
            "Active False-Decline Rate",
            active["false_decline_rate"],
            FMT_PCT,
            f"{active['false_declines']:,} legit orders blocked",
        ),
        (
            "Post-Governance Net Value ($)",
            tuned["net_economic_value_usd"],
            FMT_USD_WHOLE,
            f"+${tuned['net_value_lift_vs_active_usd']:,.0f} lift vs active stack",
        ),
    ]

    for idx, (label, val, num_fmt, subtext) in enumerate(kpi_specs):
        row_base = 4 if idx < 3 else 8
        col_start = 1 + (idx % 3) * 3
        col_end = min(col_start + 1, 8)
        if idx % 3 == 2:
            col_start, col_end = 7, 8

        ws.merge_cells(start_row=row_base, start_column=col_start, end_row=row_base, end_column=col_end)
        ws.merge_cells(start_row=row_base + 1, start_column=col_start, end_row=row_base + 1, end_column=col_end)
        ws.merge_cells(start_row=row_base + 2, start_column=col_start, end_row=row_base + 2, end_column=col_end)

        c_lbl = ws.cell(row=row_base, column=col_start, value=label)
        c_lbl.font = Font(name="Calibri", size=9, bold=True, color=MUTED_TEXT)
        c_lbl.fill = PatternFill("solid", fgColor=KPI_BG)
        c_lbl.alignment = Alignment(horizontal="left", vertical="center", indent=1)

        c_val = ws.cell(row=row_base + 1, column=col_start, value=val)
        c_val.font = Font(name="Calibri", size=16, bold=True, color=NAVY)
        c_val.number_format = num_fmt
        c_val.fill = PatternFill("solid", fgColor=KPI_BG)
        c_val.alignment = Alignment(horizontal="left", vertical="center", indent=1)

        c_sub = ws.cell(row=row_base + 2, column=col_start, value=subtext)
        c_sub.font = Font(name="Calibri", size=9, italic=True, color=SLATE)
        c_sub.fill = PatternFill("solid", fgColor=KPI_BG)
        c_sub.alignment = Alignment(horizontal="left", vertical="center", indent=1)

        for rr in range(row_base, row_base + 3):
            for cc in range(col_start, col_end + 1):
                ws.cell(row=rr, column=cc).border = KPI_BORDER if cc == col_start else CELL_BORDER

        ws.row_dimensions[row_base].height = 18
        ws.row_dimensions[row_base + 1].height = 26
        ws.row_dimensions[row_base + 2].height = 17

    # Governance Recommendations Table
    sec_row = 12
    ws.merge_cells(start_row=sec_row, start_column=1, end_row=sec_row, end_column=8)
    sec_cell = ws.cell(row=sec_row, column=1, value="Governance Action Summary & Rule Economics (OOT Days 46-75)")
    sec_cell.font = Font(name="Calibri", size=11, bold=True, color=NAVY)
    ws.row_dimensions[sec_row].height = 22

    headers = [
        "Rule ID",
        "Rule Name",
        "Action",
        "Precision",
        "FD Rate",
        "Standalone Net Value ($)",
        "Marginal Net Value ($)",
        "Governance Rationale",
    ]
    header_row = 13
    _style_header_row(ws, header_row, headers)

    for offset, row in enumerate(result.rule_scorecard):
        r_idx = header_row + 1 + offset
        ws.row_dimensions[r_idx].height = 26
        stripe = PatternFill("solid", fgColor=ICE if offset % 2 == 1 else WHITE)
        vals = [
            row["rule_id"],
            row["rule_name"],
            row["action_recommendation"],
            row["precision"],
            row["false_decline_rate"],
            row["net_economic_value_usd"],
            row["marginal_net_value_usd"],
            row["rationale"],
        ]
        for c_idx, val in enumerate(vals, start=1):
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            cell.font = Font(name="Calibri", size=10)
            cell.fill = stripe
            cell.border = CELL_BORDER
            if c_idx == 1:
                cell.alignment = Alignment(horizontal="center", vertical="center")
                cell.font = Font(name="Calibri", size=10, bold=True, color=NAVY)
            elif c_idx == 3:
                bg, fg = ACTION_STYLES[str(val)]
                cell.fill = PatternFill("solid", fgColor=bg)
                cell.font = Font(name="Calibri", size=10, bold=True, color=fg)
                cell.alignment = Alignment(horizontal="center", vertical="center")
            elif c_idx in (4, 5):
                cell.number_format = FMT_PCT
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif c_idx in (6, 7):
                cell.number_format = FMT_USD
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif c_idx == 8:
                cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")

    # Stack comparison mini-table
    comp_start = header_row + len(result.rule_scorecard) + 2
    ws.cell(row=comp_start, column=1, value="Stack Strategy Comparison").font = Font(
        name="Calibri", size=11, bold=True, color=NAVY
    )
    _style_header_row(
        ws,
        comp_start + 1,
        [
            "Stack Configuration",
            "Hits",
            "Precision",
            "Fraud Recall",
            "FD Rate",
            "Fraud Saved ($)",
            "FD Cost ($)",
            "Net Economic Value ($)",
        ],
    )
    stack_rows = [
        ("Current Active Stack (R01-R06)", active),
        ("Retire-Only Stack (Drop RETIRE)", rec),
        ("Recommended Stack (Drop RETIRE + Tune TUNE)", tuned),
    ]
    for offset, (label, metrics) in enumerate(stack_rows):
        r_idx = comp_start + 2 + offset
        ws.row_dimensions[r_idx].height = 21
        is_best = offset == 2
        fill = PatternFill("solid", fgColor="DCFCE7" if is_best else (ICE if offset % 2 == 1 else WHITE))
        font = Font(name="Calibri", size=10, bold=is_best, color="166534" if is_best else "0F172A")
        vals = [
            label,
            metrics["hits"],
            metrics["precision"],
            metrics["recall"],
            metrics["false_decline_rate"],
            metrics["chargeback_saved_usd"],
            metrics["false_decline_cost_usd"],
            metrics["net_economic_value_usd"],
        ]
        fmts = [None, FMT_INT, FMT_PCT, FMT_PCT, FMT_PCT, FMT_USD, FMT_USD, FMT_USD]
        for c_idx, (val, fmt) in enumerate(zip(vals, fmts), start=1):
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            cell.fill = fill
            cell.font = font
            cell.border = CELL_BORDER
            if fmt:
                cell.number_format = fmt
                cell.alignment = Alignment(horizontal="right", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")

    # Embedded BarChart: Standalone vs Marginal Net Economic Value ($) by Rule
    chart = BarChart()
    chart.type = "col"
    chart.grouping = "clustered"
    chart.style = 10
    chart.title = "Net Economic Value ($) by Rule: Standalone vs Leave-One-Out Marginal"
    chart.y_axis.title = "Net Economic Value ($)"
    chart.x_axis.title = "Fraud Rule"
    chart.y_axis.number_format = "$#,##0"

    data_ref = Reference(
        ws,
        min_col=6,
        max_col=7,
        min_row=header_row,
        max_row=header_row + len(result.rule_scorecard),
    )
    cats_ref = Reference(
        ws,
        min_col=1,
        min_row=header_row + 1,
        max_row=header_row + len(result.rule_scorecard),
    )
    chart.add_data(data_ref, titles_from_data=True)
    chart.set_categories(cats_ref)
    chart.width = 22
    chart.height = 11
    chart.legend.position = "b"
    ws.add_chart(chart, f"A{comp_start + 6}")

    _autofit_columns(ws, min_width=12.0, max_width=46.0)
    ws.column_dimensions["H"].width = 48.0


def _build_rule_scorecard(wb: Workbook, result: BacktestResult) -> None:
    ws = wb.create_sheet("Rule Scorecard")
    ws.views.sheetView[0].showGridLines = True

    headers = [
        "Rule ID",
        "Rule Name",
        "Category",
        "Hits",
        "Hit Rate",
        "True Positives",
        "False Declines",
        "Precision",
        "Recall",
        "FPD Recall",
        "FD Rate",
        "Chargeback Saved ($)",
        "False Decline Cost ($)",
        "Net Economic Value ($)",
        "Marginal Net Value ($)",
        "Action",
    ]
    _style_banner(
        ws,
        "Rule Scorecard — Out-of-Time Backtest Performance (Days 46-75)",
        "Standalone rule economics, fraud/FPD recall, leave-one-out marginal lift, and governance actions.",
        max_col=len(headers),
    )
    header_row = 4
    _style_header_row(ws, header_row, headers)

    for offset, r in enumerate(result.rule_scorecard):
        row_idx = header_row + 1 + offset
        ws.row_dimensions[row_idx].height = 22
        stripe = PatternFill("solid", fgColor=ICE if offset % 2 == 1 else WHITE)
        vals = [
            r["rule_id"],
            r["rule_name"],
            r["category"],
            r["hits"],
            r["hit_rate"],
            r["true_positives"],
            r["false_declines"],
            r["precision"],
            r["recall"],
            r["fpd_recall"],
            r["false_decline_rate"],
            r["chargeback_saved_usd"],
            r["false_decline_cost_usd"],
            r["net_economic_value_usd"],
            r["marginal_net_value_usd"],
            r["action_recommendation"],
        ]
        fmts = [
            None, None, None, FMT_INT, FMT_PCT, FMT_INT, FMT_INT,
            FMT_PCT, FMT_PCT, FMT_PCT, FMT_PCT, FMT_USD, FMT_USD, FMT_USD, FMT_USD, None,
        ]
        for c_idx, (val, fmt) in enumerate(zip(vals, fmts), start=1):
            cell = ws.cell(row=row_idx, column=c_idx, value=val)
            cell.fill = stripe
            cell.font = Font(name="Calibri", size=10, bold=(c_idx == 1))
            cell.border = CELL_BORDER
            if c_idx == 1:
                cell.alignment = Alignment(horizontal="center", vertical="center")
            elif c_idx == len(headers):
                bg, fg = ACTION_STYLES[str(val)]
                cell.fill = PatternFill("solid", fgColor=bg)
                cell.font = Font(name="Calibri", size=10, bold=True, color=fg)
                cell.alignment = Alignment(horizontal="center", vertical="center")
            elif fmt:
                cell.number_format = fmt
                cell.alignment = Alignment(horizontal="right", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")

    # Summary rows: Active Stack & Recommended Stack
    summary_specs = [
        ("ACTIVE", "Active Stack (Union R01-R06)", "Portfolio Stack", result.active_stack_metrics, "BASELINE"),
        (
            "REC_STACK",
            "Recommended Stack (Drop RETIRE)",
            "Post-Retirement",
            result.recommended_stack_metrics,
            "KEEP",
        ),
        (
            "TUNED_REC",
            "Tuned Recommended Stack",
            "Post-Governance",
            result.tuned_recommended_stack_metrics,
            "KEEP",
        ),
    ]
    base_summary_row = header_row + 1 + len(result.rule_scorecard)
    for offset, (code, label, cat, m, badge) in enumerate(summary_specs):
        row_idx = base_summary_row + offset
        ws.row_dimensions[row_idx].height = 23
        fill = PatternFill("solid", fgColor="E2E8F0" if offset == 0 else "EFF6FF")
        vals = [
            code,
            label,
            cat,
            m["hits"],
            m["hit_rate"],
            m["true_positives"],
            m["false_declines"],
            m["precision"],
            m["recall"],
            m["fpd_recall"],
            m["false_decline_rate"],
            m["chargeback_saved_usd"],
            m["false_decline_cost_usd"],
            m["net_economic_value_usd"],
            m.get("net_value_lift_vs_active_usd", 0.0),
            badge,
        ]
        fmts = [
            None, None, None, FMT_INT, FMT_PCT, FMT_INT, FMT_INT,
            FMT_PCT, FMT_PCT, FMT_PCT, FMT_PCT, FMT_USD, FMT_USD, FMT_USD, FMT_USD, None,
        ]
        for c_idx, (val, fmt) in enumerate(zip(vals, fmts), start=1):
            cell = ws.cell(row=row_idx, column=c_idx, value=val)
            cell.fill = fill
            cell.font = Font(name="Calibri", size=10, bold=True, color=NAVY)
            cell.border = CELL_BORDER
            if fmt:
                cell.number_format = fmt
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif c_idx in (1, len(headers)):
                cell.alignment = Alignment(horizontal="center", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")

    ws.freeze_panes = "A5"
    _autofit_columns(ws, min_width=11.0, max_width=34.0)


def _build_marginal_lift_and_overlap(wb: Workbook, result: BacktestResult) -> None:
    ws = wb.create_sheet("Marginal Lift & Overlap")
    ws.views.sheetView[0].showGridLines = True

    lift_headers = [
        "Rule ID",
        "Rule Name",
        "Standalone Hits",
        "Unique Hits",
        "Unique Share",
        "Marginal Fraud Caught",
        "Marginal False Declines",
        "Marginal CB Saved ($)",
        "Marginal FD Cost ($)",
        "Marginal Net Value ($)",
        "Stack Net Value w/o Rule ($)",
    ]
    _style_banner(
        ws,
        "Leave-One-Out Marginal Lift & Pairwise Rule Overlap Matrix",
        "Measures true incremental dollar contribution of each rule when removed from the active stack.",
        max_col=len(lift_headers),
    )

    header_row = 4
    _style_header_row(ws, header_row, lift_headers)
    for offset, m in enumerate(result.marginal_lift):
        r_idx = header_row + 1 + offset
        ws.row_dimensions[r_idx].height = 22
        stripe = PatternFill("solid", fgColor=ICE if offset % 2 == 1 else WHITE)
        vals = [
            m["rule_id"],
            m["rule_name"],
            m["standalone_hits"],
            m["unique_hits"],
            m["unique_hit_share"],
            m["marginal_fraud_caught"],
            m["marginal_false_declines"],
            m["marginal_chargeback_saved_usd"],
            m["marginal_false_decline_cost_usd"],
            m["marginal_net_value_usd"],
            m["stack_net_value_without_rule_usd"],
        ]
        fmts = [
            None, None, FMT_INT, FMT_INT, FMT_PCT, FMT_INT, FMT_INT,
            FMT_USD, FMT_USD, FMT_USD, FMT_USD,
        ]
        for c_idx, (val, fmt) in enumerate(zip(vals, fmts), start=1):
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            cell.fill = stripe
            cell.font = Font(name="Calibri", size=10, bold=(c_idx in (1, 10)))
            cell.border = CELL_BORDER
            if c_idx == 10 and isinstance(val, (int, float)):
                if val < 0:
                    cell.fill = PatternFill("solid", fgColor="FEE2E2")
                    cell.font = Font(name="Calibri", size=10, bold=True, color="991B1B")
                else:
                    cell.fill = PatternFill("solid", fgColor="DCFCE7")
                    cell.font = Font(name="Calibri", size=10, bold=True, color="166534")
            if fmt:
                cell.number_format = fmt
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif c_idx == 1:
                cell.alignment = Alignment(horizontal="center", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")

    # Pairwise Jaccard Overlap Matrix with Heatmap Shading
    rule_ids = result.overlap_matrix["rule_ids"]
    jaccard = result.overlap_matrix["jaccard"]
    shared = result.overlap_matrix["shared_hits"]

    j_title_row = header_row + len(result.marginal_lift) + 3
    ws.cell(row=j_title_row, column=1, value="Pairwise Rule Overlap — Jaccard Similarity Heatmap").font = Font(
        name="Calibri", size=11, bold=True, color=NAVY
    )
    j_header_row = j_title_row + 1
    _style_header_row(ws, j_header_row, ["Rule ID"] + rule_ids)

    for i, rid_a in enumerate(rule_ids):
        r_idx = j_header_row + 1 + i
        ws.row_dimensions[r_idx].height = 22
        lbl = ws.cell(row=r_idx, column=1, value=rid_a)
        lbl.fill = PatternFill("solid", fgColor=NAVY)
        lbl.font = Font(name="Calibri", size=10, bold=True, color=WHITE)
        lbl.alignment = Alignment(horizontal="center", vertical="center")
        lbl.border = CELL_BORDER
        for j, rid_b in enumerate(rule_ids):
            val = float(jaccard[rid_a][rid_b])
            cell = ws.cell(row=r_idx, column=2 + j, value=val)
            cell.number_format = FMT_PCT
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = CELL_BORDER
            bg_hex = _interpolate_blue_hex(val)
            cell.fill = PatternFill("solid", fgColor=bg_hex)
            cell.font = Font(
                name="Calibri",
                size=10,
                bold=(i == j or val >= 0.15),
                color=WHITE if val >= 0.45 else "0F172A",
            )

    # Pairwise Shared Hit Counts Table (placed beside Jaccard or cleanly below)
    s_title_row = j_header_row + len(rule_ids) + 3
    ws.cell(row=s_title_row, column=1, value="Pairwise Shared Hit Counts (|Rule A ∩ Rule B|)").font = Font(
        name="Calibri", size=11, bold=True, color=NAVY
    )
    s_header_row = s_title_row + 1
    _style_header_row(ws, s_header_row, ["Rule ID"] + rule_ids)
    for i, rid_a in enumerate(rule_ids):
        r_idx = s_header_row + 1 + i
        ws.row_dimensions[r_idx].height = 21
        lbl = ws.cell(row=r_idx, column=1, value=rid_a)
        lbl.fill = PatternFill("solid", fgColor=SLATE)
        lbl.font = Font(name="Calibri", size=10, bold=True, color=WHITE)
        lbl.alignment = Alignment(horizontal="center", vertical="center")
        lbl.border = CELL_BORDER
        for j, rid_b in enumerate(rule_ids):
            cnt = int(shared[rid_a][rid_b])
            cell = ws.cell(row=r_idx, column=2 + j, value=cnt)
            cell.number_format = FMT_INT
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = CELL_BORDER
            cell.fill = PatternFill("solid", fgColor="DBEAFE" if (i != j and cnt > 0) else (ICE if i == j else WHITE))
            cell.font = Font(name="Calibri", size=10, bold=(i == j))

    ws.freeze_panes = "A5"
    _autofit_columns(ws, min_width=11.0, max_width=32.0)


def _build_threshold_sensitivity(wb: Workbook, result: BacktestResult) -> None:
    ws = wb.create_sheet("Threshold Sensitivity")
    ws.views.sheetView[0].showGridLines = True

    headers = [
        "Rule ID",
        "Rule Name",
        "Parameter",
        "Candidate Value",
        "Prod Default",
        "Hits",
        "Precision",
        "Recall",
        "False Declines",
        "FD Rate",
        "Chargeback Saved ($)",
        "FD Cost ($)",
        "Net Economic Value ($)",
        "Delta vs Default ($)",
    ]
    _style_banner(
        ws,
        "Shadow-Mode Threshold Sensitivity Sweeps (OOT Days 46-75)",
        "Evaluates candidate parameter thresholds in shadow mode to identify optimal net-value tuning points.",
        max_col=len(headers),
    )

    header_row = 4
    _style_header_row(ws, header_row, headers)

    r03_row_start: int | None = None
    r03_row_end: int | None = None

    for offset, row in enumerate(result.threshold_sensitivity):
        r_idx = header_row + 1 + offset
        ws.row_dimensions[r_idx].height = 21
        if row["rule_id"] == "R03":
            if r03_row_start is None:
                r03_row_start = r_idx
            r03_row_end = r_idx

        is_def = bool(row["is_default"])
        fill = PatternFill("solid", fgColor="FEF3C7" if is_def else (ICE if offset % 2 == 1 else WHITE))
        vals = [
            row["rule_id"],
            row["rule_name"],
            row["sweep_label"],
            row["param_value"],
            "DEFAULT" if is_def else "",
            row["hits"],
            row["precision"],
            row["recall"],
            row["false_declines"],
            row["false_decline_rate"],
            row["chargeback_saved_usd"],
            row["false_decline_cost_usd"],
            row["net_economic_value_usd"],
            row["delta_net_value_vs_default_usd"],
        ]
        fmts = [
            None, None, None, "#,##0.0", None, FMT_INT, FMT_PCT, FMT_PCT,
            FMT_INT, FMT_PCT, FMT_USD, FMT_USD, FMT_USD, FMT_USD,
        ]
        for c_idx, (val, fmt) in enumerate(zip(vals, fmts), start=1):
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            cell.fill = fill
            cell.font = Font(name="Calibri", size=10, bold=(is_def or c_idx == 1))
            cell.border = CELL_BORDER
            if fmt:
                cell.number_format = fmt
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif c_idx in (1, 5):
                cell.alignment = Alignment(horizontal="center", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")

    # Embedded chart for primary TUNE candidate (R03 24h Spend Velocity)
    chart_anchor_row = header_row + len(result.threshold_sensitivity) + 3
    if r03_row_start is not None and r03_row_end is not None:
        # BarChart of Net Economic Value ($) across R03 thresholds
        bar_chart = BarChart()
        bar_chart.type = "col"
        bar_chart.style = 10
        bar_chart.title = "R03 (24h Spend Velocity): Net Economic Value ($) by Threshold"
        bar_chart.x_axis.title = "Min 24h Cumulative Spend ($)"
        bar_chart.y_axis.title = "Net Economic Value ($)"
        bar_chart.y_axis.number_format = "$#,##0"

        net_ref = Reference(ws, min_col=13, min_row=r03_row_start, max_row=r03_row_end)
        cats_ref = Reference(ws, min_col=4, min_row=r03_row_start, max_row=r03_row_end)
        bar_chart.add_data(net_ref, titles_from_data=False)
        bar_chart.series[0].title = None
        bar_chart.set_categories(cats_ref)
        bar_chart.legend = None
        bar_chart.width = 16
        bar_chart.height = 10
        ws.add_chart(bar_chart, f"A{chart_anchor_row}")

        # Companion LineChart of False-Decline Rate across R03 thresholds
        line_chart = LineChart()
        line_chart.style = 12
        line_chart.title = "R03 (24h Spend Velocity): False-Decline Rate (%) by Threshold"
        line_chart.x_axis.title = "Min 24h Cumulative Spend ($)"
        line_chart.y_axis.title = "False-Decline Rate"
        line_chart.y_axis.number_format = "0.00%"

        fdr_ref = Reference(ws, min_col=10, min_row=r03_row_start, max_row=r03_row_end)
        line_chart.add_data(fdr_ref, titles_from_data=False)
        line_chart.set_categories(cats_ref)
        line_chart.legend = None
        line_chart.width = 16
        line_chart.height = 10
        ws.add_chart(line_chart, f"H{chart_anchor_row}")

    ws.freeze_panes = "A5"
    _autofit_columns(ws, min_width=11.0, max_width=32.0)


def _build_flagged_case_sample(wb: Workbook, result: BacktestResult) -> None:
    ws = wb.create_sheet("Flagged Case Sample")
    ws.views.sheetView[0].showGridLines = True

    headers = [
        "tx_id",
        "event_ts",
        "shopper_id",
        "merchant_category",
        "card_type",
        "order_amount_usd",
        "account_age_days",
        "avs_match",
        "shipping_billing_dist_km",
        "triggered_rules",
        "rule_count",
        "is_fraud",
        "first_payment_default",
        "chargeback_amount_usd",
        "Analyst_Disposition",
        "Review_Notes",
    ]
    _style_banner(
        ws,
        f"Flagged Case Sample — Top {len(result.flagged_case_sample)} Highest-Exposure OOT Alerts",
        "Sorted by order_amount_usd descending with auto-filter enabled and QA disposition columns for analyst review.",
        max_col=len(headers),
    )

    header_row = 4
    _style_header_row(ws, header_row, headers)

    # Highlight QA analyst columns in header with distinct slate tint
    qa_fill = PatternFill("solid", fgColor="0F766E")
    for qa_col in (len(headers) - 1, len(headers)):
        ws.cell(row=header_row, column=qa_col).fill = qa_fill

    qa_cell_fill = PatternFill("solid", fgColor="F0FDFA")
    for offset, row in enumerate(result.flagged_case_sample):
        r_idx = header_row + 1 + offset
        ws.row_dimensions[r_idx].height = 20
        stripe = PatternFill("solid", fgColor=ICE if offset % 2 == 1 else WHITE)
        vals = [
            row["tx_id"],
            row["event_ts"],
            row["shopper_id"],
            row["merchant_category"],
            row["card_type"],
            row["order_amount_usd"],
            row["account_age_days"],
            row["avs_match"],
            row["shipping_billing_dist_km"],
            row["triggered_rules"],
            row["rule_count"],
            row["is_fraud"],
            row["first_payment_default"],
            row["chargeback_amount_usd"],
            row["Analyst_Disposition"],
            row["Review_Notes"],
        ]
        fmts = [
            None, None, None, None, None, FMT_USD, FMT_INT, FMT_INT,
            FMT_DEC1, None, FMT_INT, FMT_INT, FMT_INT, FMT_USD, None, None,
        ]
        for c_idx, (val, fmt) in enumerate(zip(vals, fmts), start=1):
            cell = ws.cell(row=r_idx, column=c_idx, value=val)
            cell.fill = qa_cell_fill if c_idx >= len(headers) - 1 else stripe
            cell.font = Font(name="Calibri", size=10)
            cell.border = CELL_BORDER
            if fmt:
                cell.number_format = fmt
                cell.alignment = Alignment(horizontal="right", vertical="center")
            elif c_idx in (1, 5, 10):
                cell.alignment = Alignment(horizontal="center", vertical="center")
            else:
                cell.alignment = Alignment(horizontal="left", vertical="center")

    last_row = header_row + len(result.flagged_case_sample)
    last_col_letter = get_column_letter(len(headers))
    ws.auto_filter.ref = f"A{header_row}:{last_col_letter}{last_row}"
    ws.freeze_panes = "A5"
    _autofit_columns(ws, min_width=11.0, max_width=28.0)
    ws.column_dimensions[get_column_letter(len(headers) - 1)].width = 22.0
    ws.column_dimensions[get_column_letter(len(headers))].width = 30.0


def generate_excel_report(result: BacktestResult, output_path: Path) -> Path:
    """Create the 5-sheet executive Excel decision workbook and save to output_path."""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    _build_executive_summary(wb, result)
    _build_rule_scorecard(wb, result)
    _build_marginal_lift_and_overlap(wb, result)
    _build_threshold_sensitivity(wb, result)
    _build_flagged_case_sample(wb, result)

    wb.save(output_path)
    return output_path
