"""Metrics serialization and publication-quality matplotlib visualization generator."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mtick

from shopper_risk_backtester.backtester import BacktestResult

ACTION_COLORS: dict[str, str] = {
    "KEEP": "#15803D",
    "TUNE": "#D97706",
    "RETIRE": "#DC2626",
}

NAVY = "#1B365D"
SLATE = "#475569"
GRID_COLOR = "#E2E8F0"


def _fmt_usd(val: float) -> str:
    return f"-${abs(val):,.0f}" if val < 0 else f"${val:,.0f}"


def _apply_style() -> None:
    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "axes.edgecolor": "#CBD5E1",
            "axes.linewidth": 0.9,
            "axes.titlesize": 12,
            "axes.titleweight": "bold",
            "axes.labelsize": 10,
            "xtick.labelsize": 9,
            "ytick.labelsize": 9,
            "figure.facecolor": "white",
            "axes.facecolor": "white",
        }
    )


def save_metrics_json(result: BacktestResult, output_path: Path) -> Path:
    """Write deterministic JSON metrics artifact."""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = result.to_metrics_dict()
    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return output_path


def plot_rule_net_value_scorecard(result: BacktestResult, output_path: Path) -> Path:
    """Figure 1: Standalone Net Economic Value ($) by rule + Precision vs False-Decline Rate."""
    _apply_style()
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    rows = list(result.rule_scorecard)
    labels = [f"{r['rule_id']}: {r['rule_name']}" for r in rows]
    net_vals = [float(r["net_economic_value_usd"]) for r in rows]
    precs = [float(r["precision"]) * 100.0 for r in rows]
    fdrs = [float(r["false_decline_rate"]) * 100.0 for r in rows]
    actions = [str(r["action_recommendation"]) for r in rows]
    colors = [ACTION_COLORS[a] for a in actions]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14.5, 5.8), gridspec_kw={"width_ratios": [1.35, 1.0]})
    y = np.arange(len(rows))

    # Left panel: Horizontal Net Economic Value bars
    bars = ax1.barh(y, net_vals, color=colors, height=0.58, edgecolor="#1E293B", linewidth=0.6)
    ax1.axvline(0, color="#0F172A", linewidth=1.0)
    ax1.set_yticks(y)
    ax1.set_yticklabels(labels)
    ax1.invert_yaxis()
    ax1.xaxis.set_major_formatter(mtick.StrMethodFormatter("${x:,.0f}"))
    ax1.set_xlabel("Standalone Net Economic Value ($)")
    ax1.set_title("Standalone Net Economic Value by Fraud Rule (OOT Days 46-75)", color=NAVY, pad=10)
    ax1.grid(axis="x", linestyle="--", color=GRID_COLOR, alpha=0.9)
    ax1.set_axisbelow(True)

    span = max(abs(min(net_vals)), abs(max(net_vals)), 1.0)
    ax1.set_xlim(min(net_vals) - 0.44 * span, max(net_vals) + 0.36 * span)

    for bar, val, act in zip(bars, net_vals, actions):
        offset = 0.025 * span if val >= 0 else -0.025 * span
        ha = "left" if val >= 0 else "right"
        ax1.text(
            val + offset,
            bar.get_y() + bar.get_height() / 2.0,
            f"{_fmt_usd(val)} [{act}]",
            va="center",
            ha=ha,
            fontsize=8.6,
            fontweight="bold",
            color=ACTION_COLORS[act],
        )

    # Right panel: Precision (%) vs False-Decline Rate (%) scatter with non-overlapping callouts
    label_offsets: dict[str, tuple[int, int, str]] = {
        "R01": (16, 12, "left"),
        "R05": (16, -2, "left"),
        "R02": (18, -14, "left"),
        "R04": (18, -22, "left"),
        "R03": (12, 4, "left"),
        "R06": (-14, 14, "right"),
    }
    for idx, r in enumerate(rows):
        size = max(95.0, min(620.0, float(r["hits"]) * 1.35))
        ax2.scatter(
            fdrs[idx],
            precs[idx],
            s=size,
            color=colors[idx],
            alpha=0.88,
            edgecolors="#0F172A",
            linewidth=0.9,
            zorder=4,
        )
        ox, oy, ha = label_offsets.get(r["rule_id"], (10, 6, "left"))
        ax2.annotate(
            f"{r['rule_id']} ({r['hits']} hits)",
            (fdrs[idx], precs[idx]),
            xytext=(ox, oy),
            textcoords="offset points",
            fontsize=8.6,
            fontweight="bold",
            color="#0F172A",
            ha=ha,
            va="center",
            arrowprops={"arrowstyle": "-", "color": "#94A3B8", "lw": 0.8},
        )

    keep_prec = result.metadata["governance"]["min_keep_precision"] * 100.0
    keep_fdr = result.metadata["governance"]["max_keep_false_decline_rate"] * 100.0
    ax2.axhline(keep_prec, color=SLATE, linestyle=":", linewidth=1.1, label=f"KEEP Precision Floor ({keep_prec:.0f}%)")
    ax2.axvline(keep_fdr, color="#B45309", linestyle="--", linewidth=1.1, label=f"KEEP FD Rate Cap ({keep_fdr:.2f}%)")
    ax2.set_xlabel("False-Decline Rate (% of Legitimate Orders)")
    ax2.set_ylabel("Rule Precision (% Confirmed Fraud)")
    ax2.set_title("Precision vs. Customer Friction (Bubble Size = Alerts)", color=NAVY, pad=10)
    ax2.set_ylim(-5, 105)
    ax2.set_xlim(-0.15, max(fdrs) * 1.25 + 0.3)
    ax2.grid(True, linestyle="--", color=GRID_COLOR, alpha=0.8)
    ax2.legend(loc="upper right", fontsize=8, frameon=True)

    fig.suptitle(
        "BNPL Fraud Rule Scorecard & Governance Classification",
        fontsize=14,
        fontweight="bold",
        color=NAVY,
        y=0.99,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    fig.savefig(output_path, dpi=180, bbox_inches="tight")
    plt.close(fig)
    return output_path


def plot_marginal_lift_and_overlap(result: BacktestResult, output_path: Path) -> Path:
    """Figure 2: Leave-One-Out Marginal Net Value vs Standalone + Pairwise Jaccard Overlap Heatmap."""
    _apply_style()
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    scorecard = result.rule_scorecard
    rule_ids = [r["rule_id"] for r in scorecard]
    standalone_vals = [float(r["net_economic_value_usd"]) for r in scorecard]
    marginal_vals = [float(r["marginal_net_value_usd"]) for r in scorecard]

    jaccard = result.overlap_matrix["jaccard"]
    shared = result.overlap_matrix["shared_hits"]
    mat = np.array([[float(jaccard[a][b]) for b in rule_ids] for a in rule_ids])
    cnt_mat = np.array([[int(shared[a][b]) for b in rule_ids] for a in rule_ids])

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14.5, 5.8), gridspec_kw={"width_ratios": [1.2, 1.0]})

    # Left panel: Grouped bars comparing Standalone vs Leave-One-Out Marginal Net Value
    x = np.arange(len(rule_ids))
    w = 0.36
    ax1.bar(x - w / 2, standalone_vals, width=w, label="Standalone Net Value ($)", color="#3B82F6", edgecolor="#1E293B", linewidth=0.5)
    ax1.bar(x + w / 2, marginal_vals, width=w, label="Leave-One-Out Marginal Value ($)", color="#0F766E", edgecolor="#1E293B", linewidth=0.5)
    ax1.axhline(0, color="#0F172A", linewidth=1.0)
    ax1.set_xticks(x)
    ax1.set_xticklabels(rule_ids, fontweight="bold")
    ax1.yaxis.set_major_formatter(mtick.StrMethodFormatter("${x:,.0f}"))
    ax1.set_ylabel("Net Economic Value ($)")
    ax1.set_title("Standalone vs. Leave-One-Out Marginal Dollar Contribution", color=NAVY, pad=10)
    ax1.grid(axis="y", linestyle="--", color=GRID_COLOR, alpha=0.9)
    ax1.set_axisbelow(True)
    ax1.legend(loc="upper right", fontsize=9, frameon=True)

    y_min = min(min(standalone_vals), min(marginal_vals), 0.0)
    y_max = max(max(standalone_vals), max(marginal_vals), 1.0)
    y_span = y_max - y_min
    ax1.set_ylim(y_min - 0.14 * y_span, y_max + 0.12 * y_span)

    for idx, (sv, mv) in enumerate(zip(standalone_vals, marginal_vals)):
        ax1.text(
            idx + w / 2 + 0.03,
            mv + (0.015 * y_span if mv >= 0 else -0.02 * y_span),
            _fmt_usd(mv),
            ha="left" if mv >= 0 else "center",
            va="bottom" if mv >= 0 else "top",
            fontsize=7.8,
            fontweight="bold",
            color="#991B1B" if mv < 0 else "#0F766E",
        )

    # Right panel: Pairwise Jaccard Overlap Heatmap with shared hit annotations
    im = ax2.imshow(mat, cmap="Blues", vmin=0.0, vmax=1.0)
    ax2.set_xticks(np.arange(len(rule_ids)))
    ax2.set_yticks(np.arange(len(rule_ids)))
    ax2.set_xticklabels(rule_ids, fontweight="bold")
    ax2.set_yticklabels(rule_ids, fontweight="bold")
    ax2.set_title("Pairwise Rule Overlap (Jaccard % & Shared Hits)", color=NAVY, pad=10)

    for i in range(len(rule_ids)):
        for j in range(len(rule_ids)):
            val = mat[i, j]
            cnt = cnt_mat[i, j]
            txt_color = "white" if val >= 0.48 else "#0F172A"
            ax2.text(
                j,
                i,
                f"{val * 100:.1f}%\n({cnt})",
                ha="center",
                va="center",
                fontsize=8.2,
                fontweight="bold" if i == j or val >= 0.10 else "normal",
                color=txt_color,
            )

    cbar = fig.colorbar(im, ax=ax2, fraction=0.046, pad=0.04)
    cbar.set_label("Jaccard Similarity")

    fig.suptitle(
        "Incremental Rule Attribution & Stack Redundancy Diagnostics",
        fontsize=14,
        fontweight="bold",
        color=NAVY,
        y=0.99,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    fig.savefig(output_path, dpi=180, bbox_inches="tight")
    plt.close(fig)
    return output_path


def plot_threshold_sensitivity_frontier(result: BacktestResult, output_path: Path) -> Path:
    """Figure 3: Multi-panel Shadow-Mode Sensitivity Frontier (Net Value $ & FD Rate %)."""
    _apply_style()
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in result.threshold_sensitivity:
        grouped.setdefault(row["rule_id"], []).append(row)

    rule_ids = list(grouped.keys())
    n_panels = len(rule_ids)
    ncols = 2
    nrows = max(1, (n_panels + 1) // 2)
    fig, axes = plt.subplots(nrows, ncols, figsize=(14.0, 4.6 * nrows))
    axes_flat = np.atleast_1d(axes).ravel()

    for ax, rid in zip(axes_flat, rule_ids):
        pts = grouped[rid]
        xs = [float(p["param_value"]) for p in pts]
        nets = [float(p["net_economic_value_usd"]) for p in pts]
        fdrs = [float(p["false_decline_rate"]) * 100.0 for p in pts]
        title = f"{rid}: {pts[0]['rule_name']}"
        xlabel = pts[0]["sweep_label"]

        l1 = ax.plot(xs, nets, marker="o", linewidth=2.2, color=NAVY, label="Net Economic Value ($)")
        ax.axhline(0, color="#94A3B8", linestyle="--", linewidth=0.9)
        ax.yaxis.set_major_formatter(mtick.StrMethodFormatter("${x:,.0f}"))
        ax.set_xlabel(xlabel)
        ax.set_ylabel("Net Economic Value ($)", color=NAVY)
        ax.tick_params(axis="y", labelcolor=NAVY)
        ax.set_title(title, color=NAVY, pad=8)
        ax.grid(True, linestyle="--", color=GRID_COLOR, alpha=0.8)

        # Mark default & optimal points
        def_pts = [p for p in pts if p["is_default"]]
        if def_pts:
            dp = def_pts[0]
            ax.scatter(
                [dp["param_value"]],
                [dp["net_economic_value_usd"]],
                s=110,
                color="#D97706",
                zorder=5,
                edgecolors="#0F172A",
                label=f"Current Default ({dp['param_value']:g})",
            )
        best_p = max(pts, key=lambda p: float(p["net_economic_value_usd"]))
        if not best_p["is_default"] and best_p["net_economic_value_usd"] > 0:
            ax.scatter(
                [best_p["param_value"]],
                [best_p["net_economic_value_usd"]],
                s=125,
                marker="*",
                color="#15803D",
                zorder=6,
                edgecolors="#0F172A",
                label=f"Optimal Shadow ({best_p['param_value']:g})",
            )

        ax_r = ax.twinx()
        l2 = ax_r.plot(
            xs,
            fdrs,
            marker="s",
            linestyle="--",
            linewidth=1.8,
            color="#DC2626",
            alpha=0.85,
            label="False-Decline Rate (%)",
        )
        ax_r.set_ylabel("False-Decline Rate (%)", color="#DC2626")
        ax_r.tick_params(axis="y", labelcolor="#DC2626")

        handles1, labels1 = ax.get_legend_handles_labels()
        handles2, labels2 = ax_r.get_legend_handles_labels()
        leg_loc = "lower center" if rid == "R06" else "best"
        ax.legend(handles1 + handles2, labels1 + labels2, loc=leg_loc, fontsize=7.8, frameon=True)

    for extra_ax in axes_flat[n_panels:]:
        extra_ax.set_visible(False)

    fig.suptitle(
        "Shadow-Mode Parameter Sensitivity Frontier: Economic Value vs. Customer Friction",
        fontsize=14,
        fontweight="bold",
        color=NAVY,
        y=0.99,
    )
    fig.tight_layout(rect=[0, 0, 1, 0.95])
    fig.savefig(output_path, dpi=180, bbox_inches="tight")
    plt.close(fig)
    return output_path


def generate_all_reports(
    result: BacktestResult,
    reports_dir: Path,
    figures_dir: Path,
) -> dict[str, Path]:
    """Generate metrics.json and all 3 matplotlib figures."""
    reports_dir = Path(reports_dir)
    figures_dir = Path(figures_dir)
    reports_dir.mkdir(parents=True, exist_ok=True)
    figures_dir.mkdir(parents=True, exist_ok=True)

    metrics_path = save_metrics_json(result, reports_dir / "metrics.json")
    fig1 = plot_rule_net_value_scorecard(result, figures_dir / "rule_net_value_scorecard.png")
    fig2 = plot_marginal_lift_and_overlap(result, figures_dir / "marginal_lift_and_overlap.png")
    fig3 = plot_threshold_sensitivity_frontier(result, figures_dir / "threshold_sensitivity_frontier.png")

    return {
        "metrics_json": metrics_path,
        "fig_scorecard": fig1,
        "fig_marginal_overlap": fig2,
        "fig_sensitivity": fig3,
    }
