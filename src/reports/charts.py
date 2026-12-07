"""Server-side high-DPI Matplotlib chart renderer for the Executive PDF Report (INR + DM Sans / Plus Jakarta Sans).

Produces 5 clean architectural light-theme visuals encoded as PNG data URIs:
  1. s_curve           — Planned vs. actual progress S-curve
  2. gantt             — Critical-path Gantt with honest earliest/likely/latest ranges
  3. delay_by_cause    — Delay attribution bar chart (days of delay by root cause)
  4. budget_vs_actual  — Budget vs. committed vs. spent vs. forecast by package (₹ Crore, excl. GST)
  5. vendor_spend      — Spend concentration by vendor with reliability status color (₹ Cr / L)
"""
from __future__ import annotations

import base64
import io
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # Headless non-interactive backend
import matplotlib.dates as mdates
import matplotlib.font_manager as fm
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import numpy as np

from src.schemas.executive_report import ExecutiveReport
from src.utils.formatting import format_indian_date, format_inr_compact

# Register embedded Plus Jakarta Sans & DM Sans TTFs (both verified with native U+20B9 ₹ glyph)
_FONTS_DIR = Path(__file__).resolve().parent / "fonts"
for _ttf in (
    "dm_sans_400.ttf",
    "dm_sans_500.ttf",
    "dm_sans_600.ttf",
    "plus_jakarta_sans_600.ttf",
    "plus_jakarta_sans_700.ttf",
    "plus_jakarta_sans_800.ttf",
):
    _fp = _FONTS_DIR / _ttf
    if _fp.exists():
        fm.fontManager.addfont(str(_fp))

plt.rcParams["font.family"] = "sans-serif"
plt.rcParams["font.sans-serif"] = ["DM Sans", "Plus Jakarta Sans", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

# Architectural Navy / Warm Beige / Soft Gold print palette
INK = "#1F2A37"
MUTED = "#5B6675"
GRID = "#E4DAC8"
RULE = "#D4C6AE"
SLATE = "#12263F"
NAVY = "#12263F"
GOLD = "#C9A24B"
GREEN = "#2F7D5B"
AMBER = "#C98A1B"
RED = "#B4402F"
PAPER = "#FBF8F2"


def _apply_print_style(ax: plt.Axes) -> None:
    ax.set_facecolor("#FFFFFF")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color(RULE)
    ax.spines["bottom"].set_color(RULE)
    ax.tick_params(colors=MUTED, labelsize=8)
    ax.grid(axis="both", linestyle="--", linewidth=0.55, color=GRID, alpha=0.9)
    ax.set_axisbelow(True)


def _fig_to_png_bytes(fig: plt.Figure, dpi: int = 210) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, bbox_inches="tight", facecolor="#FFFFFF")
    plt.close(fig)
    return buf.getvalue()


def _fig_to_data_uri(fig: plt.Figure, dpi: int = 210) -> str:
    b64 = base64.b64encode(_fig_to_png_bytes(fig, dpi=dpi)).decode("ascii")
    return f"data:image/png;base64,{b64}"


def render_completion_donut_chart(report: ExecutiveReport) -> str:
    actual = max(0.0, min(100.0, report.work_completed.overall_actual_pct))
    planned = max(0.0, min(100.0, report.work_completed.overall_planned_pct))
    rem = max(0.0, 100.0 - actual)

    fig, ax = plt.subplots(figsize=(3.4, 2.7))
    ax.set_facecolor("#FFFFFF")
    wedges, _ = ax.pie(
        [actual, rem],
        startangle=90,
        counterclock=False,
        colors=[NAVY, "#EFE7D8"],
        wedgeprops=dict(width=0.34, edgecolor="#FFFFFF", linewidth=1.8),
    )
    ax.text(0, 0.08, f"{actual:.1f}%", ha="center", va="center", fontsize=17, fontweight=700, color=NAVY)
    ax.text(0, -0.18, f"of {planned:.1f}% planned", ha="center", va="center", fontsize=7.6, color=MUTED)
    ax.set_title("Overall Project Completion", fontsize=9.2, fontweight=600, color=NAVY, pad=6)
    ax.set_aspect("equal")
    return _fig_to_data_uri(fig)


def render_package_completion_bar_chart(report: ExecutiveReport) -> str:
    pkgs = sorted(report.work_completed.packages, key=lambda p: p.actual_pct, reverse=False)
    labels = [p.package_name[:26] for p in pkgs]
    actual = [p.actual_pct for p in pkgs]
    planned = [p.planned_pct for p in pkgs]

    fig, ax = plt.subplots(figsize=(7.2, 3.2))
    _apply_print_style(ax)
    ax.grid(axis="y", visible=False)
    y = np.arange(len(labels))
    ax.barh(y + 0.17, planned, height=0.30, color="#D4C6AE", label="Planned %")
    bars = ax.barh(y - 0.17, actual, height=0.32, color=NAVY, label="Actual %")
    for bar, val in zip(bars, actual):
        ax.text(val + 1.2, bar.get_y() + bar.get_height() / 2, f"{val:.0f}%", va="center", fontsize=7.2, fontweight=600, color=INK)
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=7.4, color=INK)
    ax.set_xlim(0, 114)
    ax.set_xlabel("% Complete", fontsize=8.3, color=NAVY, fontweight=600)
    ax.set_title("Completion by Package — Planned vs. Actual (%)", fontsize=9.2, fontweight=600, color=NAVY, loc="left", pad=8)
    ax.legend(loc="lower right", frameon=True, facecolor="#FFFFFF", edgecolor=RULE, fontsize=7.3)
    return _fig_to_data_uri(fig)


def render_floors_diagram_chart(report: ExecutiveReport) -> str:
    floors = sorted(report.work_completed.floors, key=lambda f: f.floor_number)
    fig, ax = plt.subplots(figsize=(4.4, 3.1))
    ax.set_facecolor("#FFFFFF")
    ax.axis("off")

    if not floors:
        ax.text(0.5, 0.5, "Floor data not available", ha="center", va="center", fontsize=9, color=MUTED)
        return _fig_to_data_uri(fig)

    n = len(floors)
    bar_w = 0.54
    x0 = 0.05
    step_h = 0.78 / max(1, n)
    gap = step_h * 0.14
    rect_h = step_h - gap

    for idx, fl in enumerate(floors):
        y = 0.08 + idx * step_h
        if fl.status == "BUILT":
            fc, ec, hatch, txt_col = NAVY, NAVY, None, "#FFFFFF"
        elif fl.status == "IN_PROGRESS":
            fc, ec, hatch, txt_col = "#F7E4BA", GOLD, "///", NAVY
        else:
            fc, ec, hatch, txt_col = PAPER, "#8A95A5", None, NAVY

        rect = mpatches.FancyBboxPatch(
            (x0, y),
            bar_w,
            rect_h,
            boxstyle="round,pad=0.006,rounding_size=0.012",
            facecolor=fc,
            edgecolor=ec,
            linewidth=1.2,
            hatch=hatch,
        )
        ax.add_patch(rect)
        ax.text(
            x0 + bar_w / 2,
            y + rect_h / 2,
            f"{fl.short_label} · {fl.pct_complete:.0f}%",
            ha="center",
            va="center",
            fontsize=7.6,
            fontweight=600,
            color=txt_col,
        )
        delay_tag = f" · {fl.delay_count} delay" if fl.delay_count else ""
        ax.text(
            x0 + bar_w + 0.03,
            y + rect_h / 2,
            f"{fl.plain_status}{delay_tag}",
            ha="left",
            va="center",
            fontsize=7.3,
            color=RED if fl.delay_count else MUTED,
            fontweight=600 if fl.delay_count else 400,
        )

    ax.set_xlim(0, 1.0)
    ax.set_ylim(0, 1.0)
    ax.set_title(
        f"Floors Built vs. Remaining ({report.work_completed.floors_built} of {report.work_completed.floors_total} Built)",
        fontsize=9.0,
        fontweight=600,
        color=NAVY,
        loc="left",
        pad=4,
    )
    legend_handles = [
        mpatches.Patch(facecolor=NAVY, edgecolor=NAVY, label="Built"),
        mpatches.Patch(facecolor="#F7E4BA", edgecolor=GOLD, hatch="///", label="In progress"),
        mpatches.Patch(facecolor=PAPER, edgecolor="#8A95A5", label="Remaining"),
    ]
    ax.legend(handles=legend_handles, loc="lower left", bbox_to_anchor=(0.02, -0.04), ncol=3, frameon=False, fontsize=7.0)
    return _fig_to_data_uri(fig)


def render_products_stacked_bar_chart(report: ExecutiveReport) -> str:
    all_mats = (
        report.materials_status.delivered
        + report.materials_status.in_transit
        + report.materials_status.ordered
        + report.materials_status.submittal_pending
        + report.materials_status.yet_to_buy
    )
    # Sort by material_id descending so MAT-001 appears at top
    all_mats = sorted(all_mats, key=lambda m: m.material_id, reverse=True)
    labels = [f"{m.item[:24]} ({m.material_id})" for m in all_mats]
    y = np.arange(len(all_mats))

    def _pct(num: int, den: int) -> float:
        return (num / den) * 100.0 if den > 0 else 0.0

    p_inst = np.array([_pct(m.qty_installed, m.qty_needed) for m in all_mats])
    p_site = np.array([_pct(m.qty_on_site, m.qty_needed) for m in all_mats])
    p_tran = np.array([_pct(m.qty_in_transit, m.qty_needed) for m in all_mats])
    p_ord = np.array([_pct(m.qty_ordered, m.qty_needed) for m in all_mats])
    p_buy = np.array([_pct(m.qty_to_buy, m.qty_needed) for m in all_mats])

    fig, ax = plt.subplots(figsize=(7.4, 4.7))
    _apply_print_style(ax)
    ax.grid(axis="y", visible=False)

    h = 0.62
    ax.barh(y, p_inst, height=h, color=NAVY, label="Used / Installed")
    ax.barh(y, p_site, left=p_inst, height=h, color=GREEN, label="Available on site")
    ax.barh(y, p_tran, left=p_inst + p_site, height=h, color="#3B82A6", label="On the way")
    ax.barh(y, p_ord, left=p_inst + p_site + p_tran, height=h, color=GOLD, label="Ordered")
    ax.barh(y, p_buy, left=p_inst + p_site + p_tran + p_ord, height=h, color=RED, alpha=0.88, label="Still to buy")

    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=6.9, color=INK)
    ax.set_xlim(0, 102)
    ax.set_xlabel("% of Required Quantity", fontsize=8.3, color=NAVY, fontweight=600)
    ax.set_title("Products Pipeline — Installed vs. On Site vs. On the Way vs. Ordered vs. Still to Buy", fontsize=9.0, fontweight=600, color=NAVY, loc="left", pad=22)
    ax.legend(loc="lower left", bbox_to_anchor=(0.0, 1.01), ncol=5, frameon=False, fontsize=6.8, handlelength=1.2, columnspacing=0.9)
    return _fig_to_data_uri(fig)


def render_delay_by_vendor_chart(report: ExecutiveReport) -> str:
    vendors = list(reversed(report.delay_analysis.delay_by_vendor))
    if not vendors:
        fig, ax = plt.subplots(figsize=(7.2, 2.2))
        ax.text(0.5, 0.5, "No vendor delays recorded", ha="center", va="center", color=MUTED)
        ax.axis("off")
        return _fig_to_data_uri(fig)

    labels = [f"{v.vendor_name[:26]} ({v.vendor_id})" for v in vendors]
    days_vals = [v.total_days_late for v in vendors]
    crit_vals = [v.critical_impact_days for v in vendors]
    colors = [AMBER if v.contains_suspected else RED for v in vendors]

    fig, ax = plt.subplots(figsize=(7.2, 2.65))
    _apply_print_style(ax)
    ax.grid(axis="y", visible=False)

    y = np.arange(len(labels))
    bars = ax.barh(y + 0.16, days_vals, height=0.32, color=colors, label="Total item-days late")
    ax.barh(y - 0.18, crit_vals, height=0.30, color=NAVY, label="Finish-date impact (days)")
    for bar, val, vobj in zip(bars, days_vals, vendors):
        tag = " (incl. suspected)" if vobj.contains_suspected else ""
        ax.text(val + 0.8, bar.get_y() + bar.get_height() / 2, f"{val}d{tag}", va="center", fontsize=7.4, fontweight=600, color=INK)

    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=7.6, color=INK)
    ax.set_xlim(0, max(days_vals + [10]) * 1.32)
    ax.set_xlabel("Days", fontsize=8.4, color=NAVY, fontweight=600)
    ax.set_title("Delay Attribution by Vendor (Days Late & Project Finish Impact)", fontsize=9.4, fontweight=600, color=NAVY, loc="left", pad=8)
    ax.legend(loc="lower right", frameon=True, facecolor="#FFFFFF", edgecolor=RULE, fontsize=7.4)
    return _fig_to_data_uri(fig)


def render_s_curve_chart(report: ExecutiveReport) -> str:
    pts = report.work_completed.s_curve
    months = [p.month for p in pts]
    x = np.arange(len(months))
    planned = [p.planned_pct for p in pts]
    act_x = [i for i, p in enumerate(pts) if p.actual_pct is not None]
    act_y = [p.actual_pct for p in pts if p.actual_pct is not None]

    fig, ax = plt.subplots(figsize=(7.2, 2.85))
    _apply_print_style(ax)

    ax.plot(x, planned, color=NAVY, linewidth=2.0, linestyle="--", marker="o", markersize=3.5, label="Planned cumulative %")
    if act_x:
        ax.plot(act_x, act_y, color=GOLD, linewidth=2.6, marker="s", markersize=4.5, label="Actual earned %")
        ax.fill_between(act_x, act_y, [planned[i] for i in act_x], color="#FBECE9", alpha=0.7, label="Schedule variance")
        last_i = act_x[-1]
        ax.axvline(last_i, color=MUTED, linestyle=":", linewidth=1.0)
        ax.annotate(
            f"As of {format_indian_date(report.meta.report_date)}\nActual {act_y[-1]:.1f}% vs Plan {planned[last_i]:.1f}%",
            xy=(last_i, act_y[-1]),
            xytext=(min(last_i + 0.7, len(months) - 4.2), max(act_y[-1] + 18, 28)),
            fontsize=7.5,
            fontweight=600,
            color=NAVY,
            bbox=dict(boxstyle="round,pad=0.3", fc=PAPER, ec=GOLD, lw=0.9),
            arrowprops=dict(arrowstyle="->", color=GOLD, lw=1.0),
        )

    ax.set_xticks(x)
    ax.set_xticklabels(months, rotation=32, ha="right", fontsize=7.5)
    ax.set_ylim(0, 108)
    ax.set_ylabel("% Complete", fontsize=8.5, color=NAVY, fontweight=600)
    ax.set_title("Project Alpha Cumulative Progress S-Curve (Budget-Weighted EV)", fontsize=9.5, fontweight=600, color=NAVY, loc="left", pad=8)
    ax.legend(loc="upper left", frameon=True, facecolor="#FFFFFF", edgecolor=RULE, fontsize=7.5)
    return _fig_to_data_uri(fig)


def render_gantt_chart(report: ExecutiveReport) -> str:
    bars = list(reversed(report.delay_analysis.gantt_bars))
    fig, ax = plt.subplots(figsize=(7.4, 3.15))
    _apply_print_style(ax)
    ax.grid(axis="y", visible=False)

    y_pos = np.arange(len(bars))
    contract_dt = mdates.date2num(date.fromisoformat(report.cover.contract_finish_date))
    max_x = contract_dt

    for i, b in enumerate(bars):
        ps = mdates.date2num(date.fromisoformat(b.planned_start))
        pf = mdates.date2num(date.fromisoformat(b.planned_finish))
        fe = mdates.date2num(date.fromisoformat(b.forecast_earliest))
        fl = mdates.date2num(date.fromisoformat(b.forecast_likely))
        fmax = mdates.date2num(date.fromisoformat(b.forecast_latest))
        max_x = max(max_x, pf, fmax)

        base_color = "#D4C6AE" if not b.is_critical_path else "#94A3B8"
        ax.barh(i, max(5, pf - ps), left=ps, height=0.34, color=base_color, edgecolor=SLATE, linewidth=0.5)

        if fmax > fe:
            band_color = "#F3C6BE" if b.days_late > 0 and b.is_critical_path else "#F7E4BA" if b.days_late > 0 else "#C8E6D7"
            edge_color = RED if b.days_late > 0 and b.is_critical_path else AMBER if b.days_late > 0 else GREEN
            ax.barh(i, max(4, fmax - fe), left=fe, height=0.52, color=band_color, edgecolor=edge_color, linewidth=0.8, alpha=0.92)

        marker_col = RED if b.days_late > 0 and b.is_critical_path else AMBER if b.days_late > 0 else GREEN
        ax.plot(fl, i, marker="D", markersize=5.0, color=marker_col, markeredgecolor=NAVY, markeredgewidth=0.6, zorder=5)

        if b.days_late > 0:
            ax.text(max(fmax, pf) + 6, i, f"+{b.days_late}d", va="center", fontsize=7.2, fontweight=600, color=RED if b.is_critical_path else AMBER)

    ax.axvline(contract_dt, color=RED, linestyle="--", linewidth=1.2, zorder=4)
    ax.text(
        contract_dt + 4,
        len(bars) - 0.55,
        f"Contract Finish\n{format_indian_date(report.cover.contract_finish_date)}",
        color=RED,
        fontsize=7.0,
        fontweight=600,
        va="top",
    )

    cur_left, _ = ax.get_xlim()
    ax.set_xlim(cur_left, max_x + 52)
    ax.set_yticks(y_pos)
    ax.set_yticklabels([b.label for b in bars], fontsize=7.4, color=INK)
    ax.xaxis.set_major_locator(mdates.MonthLocator(interval=2))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %y"))
    ax.set_title("Critical-Path & Delayed Packages — Planned Baseline vs. Forecast Range", fontsize=9.2, fontweight=600, color=NAVY, loc="left", pad=22)

    legend_handles = [
        mpatches.Patch(facecolor="#94A3B8", edgecolor=SLATE, label="Planned baseline"),
        mpatches.Patch(facecolor="#F3C6BE", edgecolor=RED, label="Critical slip band"),
        mpatches.Patch(facecolor="#F7E4BA", edgecolor=AMBER, label="Non-critical slip"),
        plt.Line2D([0], [0], marker="D", color="w", markerfacecolor=RED, markeredgecolor=NAVY, markersize=5.5, label="Likely finish"),
    ]
    ax.legend(
        handles=legend_handles,
        loc="lower left",
        bbox_to_anchor=(0.0, 1.01),
        ncol=4,
        frameon=False,
        fontsize=7.0,
        handlelength=1.4,
        columnspacing=1.0,
    )
    return _fig_to_data_uri(fig)


def render_delay_cause_chart(report: ExecutiveReport) -> str:
    causes = list(reversed(report.delay_analysis.delay_by_cause))
    labels = [c.cause for c in causes]
    days_vals = [c.total_days_late for c in causes]
    crit_vals = [c.critical_impact_days for c in causes]
    colors = [AMBER if c.contains_suspected else GOLD for c in causes]

    fig, ax = plt.subplots(figsize=(7.2, 2.55))
    _apply_print_style(ax)
    ax.grid(axis="y", visible=False)

    y = np.arange(len(labels))
    bars = ax.barh(y + 0.16, days_vals, height=0.32, color=colors, label="Total item-days late")
    ax.barh(y - 0.18, crit_vals, height=0.30, color=NAVY, label="Finish-date impact (days)")

    for bar, val, cobj in zip(bars, days_vals, causes):
        tag = " (incl. suspected)" if cobj.contains_suspected else ""
        ax.text(val + 0.8, bar.get_y() + bar.get_height() / 2, f"{val}d{tag}", va="center", fontsize=7.5, fontweight=600, color=INK)

    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=7.8, color=INK)
    ax.set_xlim(0, max(days_vals + [10]) * 1.30)
    ax.set_xlabel("Days", fontsize=8.5, color=NAVY, fontweight=600)
    ax.set_title("Delay Attribution by Root Cause (Verified vs. Suspected Causes)", fontsize=9.5, fontweight=600, color=NAVY, loc="left", pad=8)
    ax.legend(loc="lower right", frameon=True, facecolor="#FFFFFF", edgecolor=RULE, fontsize=7.5)
    return _fig_to_data_uri(fig)


def render_budget_chart(report: ExecutiveReport) -> str:
    # Top 8 largest packages by budget, plotted in ₹ Crore (excl. GST)
    pkgs = sorted(report.cost_and_budget.packages, key=lambda p: p.budget_inr, reverse=True)[:8]
    pkgs = list(reversed(pkgs))
    labels = [p.package_name[:26] for p in pkgs]
    budget = [p.budget_inr / 1e7 for p in pkgs]
    committed = [p.committed_inr / 1e7 for p in pkgs]
    spent = [p.spent_inr / 1e7 for p in pkgs]
    forecast = [p.forecast_inr / 1e7 for p in pkgs]

    fig, ax = plt.subplots(figsize=(7.4, 3.4))
    _apply_print_style(ax)
    ax.grid(axis="y", visible=False)

    y = np.arange(len(labels))
    h = 0.20
    ax.barh(y + 1.5 * h, budget, height=h, color="#D4C6AE", edgecolor=SLATE, linewidth=0.4, label="Budget (₹ Cr)")
    ax.barh(y + 0.5 * h, forecast, height=h, color=GOLD, alpha=0.92, label="Forecast EAC (₹ Cr)")
    ax.barh(y - 0.5 * h, committed, height=h, color=NAVY, label="Committed POs (₹ Cr)")
    ax.barh(y - 1.5 * h, spent, height=h, color=GREEN, label="Spent / Paid (₹ Cr)")

    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=7.6, color=INK)
    ax.set_xlabel("INR (₹ Crore, excl. GST)", fontsize=8.5, color=NAVY, fontweight=600)
    ax.set_title("Package Financials — Budget vs. Forecast vs. Committed POs vs. Paid Spend (Top 8)", fontsize=9.2, fontweight=600, color=NAVY, loc="left", pad=8)
    ax.legend(loc="lower right", ncol=2, frameon=True, facecolor="#FFFFFF", edgecolor=RULE, fontsize=7.3)
    return _fig_to_data_uri(fig)


def render_vendor_spend_chart(report: ExecutiveReport) -> str:
    vlist = [v for v in report.vendors.directory if v.total_po_value_inr > 0]
    vlist = list(reversed(vlist))
    labels = [f"{v.vendor_name[:26]} ({v.po_count} PO)" for v in vlist]
    shares = [v.spend_share_pct for v in vlist]
    vals_compact = [format_inr_compact(v.total_po_value_inr) for v in vlist]
    bar_colors = [
        RED if v.reliability_flag == "AT_RISK"
        else AMBER if v.reliability_flag == "MONITOR"
        else GREEN if v.reliability_flag == "RELIABLE"
        else "#64748B"
        for v in vlist
    ]

    fig, ax = plt.subplots(figsize=(7.2, 2.95))
    _apply_print_style(ax)
    ax.grid(axis="y", visible=False)

    y = np.arange(len(labels))
    bars = ax.barh(y, shares, height=0.58, color=bar_colors, edgecolor=NAVY, linewidth=0.4)
    for bar, sh, val_lbl in zip(bars, shares, vals_compact):
        ax.text(sh + 0.6, bar.get_y() + bar.get_height() / 2, f"{sh:.1f}% ({val_lbl})", va="center", fontsize=7.4, fontweight=600, color=INK)

    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=7.6, color=INK)
    ax.set_xlim(0, max(shares + [15]) * 1.38)
    ax.set_xlabel("% Share of Total Committed PO Spend (excl. GST)", fontsize=8.5, color=NAVY, fontweight=600)
    ax.set_title("Vendor Spend Concentration & Reliability Standing (INR)", fontsize=9.5, fontweight=600, color=NAVY, loc="left", pad=8)

    legend_handles = [
        mpatches.Patch(facecolor=GREEN, edgecolor=NAVY, label="Reliable"),
        mpatches.Patch(facecolor=AMBER, edgecolor=NAVY, label="Monitor"),
        mpatches.Patch(facecolor=RED, edgecolor=NAVY, label="At risk"),
    ]
    ax.legend(handles=legend_handles, loc="lower right", frameon=True, facecolor="#FFFFFF", edgecolor=RULE, fontsize=7.3)
    return _fig_to_data_uri(fig)


def render_all_report_charts(report: ExecutiveReport) -> dict[str, str]:
    return {
        "completion_donut": render_completion_donut_chart(report),
        "package_completion_bar": render_package_completion_bar_chart(report),
        "s_curve": render_s_curve_chart(report),
        "floors_diagram": render_floors_diagram_chart(report),
        "products_stacked_bar": render_products_stacked_bar_chart(report),
        "budget_vs_actual": render_budget_chart(report),
        "delay_by_vendor": render_delay_by_vendor_chart(report),
        "delay_by_cause": render_delay_cause_chart(report),
        "gantt": render_gantt_chart(report),
        "vendor_spend": render_vendor_spend_chart(report),
    }


def decode_chart_data_uri(uri: str) -> bytes:
    """Extract raw PNG bytes from a data:image/png;base64,... URI for DOCX embedding."""
    _, b64 = uri.split(",", 1)
    return base64.b64decode(b64)
