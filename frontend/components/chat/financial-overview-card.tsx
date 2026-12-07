"use client";

import React, { useState } from "react";
import { ArrowRight, Building2, CalendarClock, ChevronDown, ChevronUp } from "lucide-react";
import { cn } from "@/lib/utils";
import { formatINR, formatPrettyDate } from "@/lib/formatters";

interface FinancialOverviewCardProps {
  projectName?: string | null;
  financialSummary?: Record<string, any> | null;
  scheduleSummary?: Record<string, any> | null;
  exposureBreakdown?: Record<string, any> | null;
  costSummary?: Record<string, any> | null;
}

const fmtCrL = (val: number | null | undefined) =>
  val == null || Number.isNaN(Number(val))
    ? "Not available"
    : formatINR(Number(val), { compact: true, decimals: 2, fixedDecimals: true });

const fmtFull = (val: number | null | undefined) =>
  val == null || Number.isNaN(Number(val)) ? undefined : formatINR(Number(val));

export function FinancialOverviewCard({
  projectName,
  financialSummary,
  scheduleSummary,
  exposureBreakdown,
  costSummary,
}: FinancialOverviewCardProps) {
  const [showComposition, setShowComposition] = useState(false);

  const fs = financialSummary || costSummary;
  if (!fs) return null;

  const approved = fs.total_budget_inr != null ? Number(fs.total_budget_inr) : null;
  const committed =
    fs.committed_po_inr != null
      ? Number(fs.committed_po_inr)
      : fs.committed_inr != null
      ? Number(fs.committed_inr)
      : null;
  const paid = fs.spent_to_date_inr != null ? Number(fs.spent_to_date_inr) : null;
  const remainingScope =
    fs.remaining_estimated_costs_inr != null ? Number(fs.remaining_estimated_costs_inr) : null;
  const uncommitted =
    fs.uncommitted_budget_inr != null
      ? Number(fs.uncommitted_budget_inr)
      : fs.remaining_budget_inr != null
      ? Number(fs.remaining_budget_inr)
      : approved != null && committed != null
      ? Math.max(0, approved - committed)
      : null;
  const baselineForecast =
    fs.forecast_at_completion_inr != null ? Number(fs.forecast_at_completion_inr) : null;
  const directOverrun =
    fs.direct_package_overrun_inr != null ? Number(fs.direct_package_overrun_inr) : null;
  const delayExposure =
    fs.delay_exposure_likely_inr != null
      ? Number(fs.delay_exposure_likely_inr)
      : exposureBreakdown?.critical_path_delay_exposure_inr != null
      ? Number(exposureBreakdown.critical_path_delay_exposure_inr)
      : null;
  const effectiveForecast =
    fs.effective_forecast_with_delay_inr != null
      ? Number(fs.effective_forecast_with_delay_inr)
      : baselineForecast;
  const headroomWithDelay =
    approved != null && effectiveForecast != null ? approved - effectiveForecast : null;
  const baselineHeadroom =
    approved != null && baselineForecast != null ? approved - baselineForecast : null;

  const committedPct =
    approved && approved > 0 && committed != null
      ? Math.min(100, Math.max(0, (committed / approved) * 100))
      : null;

  const overrunPkgs = (Array.isArray(fs.overrun_packages) ? fs.overrun_packages : []) as Record<
    string,
    any
  >[];

  // Parse "Project Alpha — 24MW Tier III Data Center" cleanly into title & subtitle
  const rawName = (projectName || "Project Financial Overview").trim();
  const parts = rawName.split(/\s+[—-]\s+/);
  const titleMain = parts[0] ? `${parts[0]} — Financial Overview` : "Financial Overview";
  const subtitleText =
    parts.length > 1 ? parts.slice(1).join(" · ") : "All amounts excluding GST";

  const ss = scheduleSummary || {};
  const hasSchedule = Boolean(ss.contract_finish_date && ss.forecast_likely);
  const slipDays = Number(ss.critical_slip_days_likely || 0);

  // Stacked composition percentages (Committed + Remaining Open Scope + Baseline Headroom)
  const canShowAllocation =
    approved != null &&
    approved > 0 &&
    committed != null &&
    remainingScope != null &&
    baselineHeadroom != null;
  const segCommittedPct = canShowAllocation ? (committed! / approved!) * 100 : 0;
  const segOpenPct = canShowAllocation ? (remainingScope! / approved!) * 100 : 0;
  const segHeadroomPct = canShowAllocation
    ? Math.max(0, (baselineHeadroom! / approved!) * 100)
    : 0;

  return (
    <div
      data-testid="chat-financial-overview-card"
      className="overflow-hidden rounded-card border border-sand bg-white shadow-soft"
    >
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-sand/70 px-4 py-3.5 sm:px-5">
        <div className="min-w-0">
          <h4 className="flex items-center gap-2 font-heading text-sm sm:text-[15px] font-bold text-navy">
            <Building2 className="h-4 w-4 shrink-0 text-navy/80" />
            <span className="truncate">{titleMain}</span>
          </h4>
          <p className="mt-0.5 text-xs text-ink-muted">{subtitleText} · Excl. GST</p>
        </div>
        {canShowAllocation && (
          <button
            type="button"
            onClick={() => setShowComposition((v) => !v)}
            className="inline-flex items-center gap-1 rounded-full border border-sand bg-paper px-2.5 py-1 text-[11px] font-medium text-navy hover:bg-beige cursor-pointer"
          >
            <span>{showComposition ? "Hide allocation breakdown" : "Allocation breakdown"}</span>
            {showComposition ? (
              <ChevronUp className="h-3 w-3 text-gold-ink" />
            ) : (
              <ChevronDown className="h-3 w-3 text-gold-ink" />
            )}
          </button>
        )}
      </div>

      <div className="space-y-4 px-4 py-4 sm:px-5">
        {/* Primary 2x2 Budget & Spend Grid */}
        <div className="grid grid-cols-2 gap-x-4 gap-y-3.5">
          <div title={fmtFull(approved)}>
            <span className="block text-xs text-ink-muted">Approved budget</span>
            <strong className="mt-0.5 block font-heading text-lg sm:text-xl font-bold tracking-tight text-navy">
              {fmtCrL(approved)}
            </strong>
          </div>

          <div title={fmtFull(committed)}>
            <span className="block text-xs text-ink-muted">Committed POs</span>
            <strong className="mt-0.5 block font-heading text-lg sm:text-xl font-bold tracking-tight text-navy">
              {fmtCrL(committed)}
            </strong>
          </div>

          <div title={fmtFull(paid)}>
            <span className="block text-xs text-ink-muted">Paid to date</span>
            <strong className="mt-0.5 block font-heading text-lg sm:text-xl font-bold tracking-tight text-navy">
              {fmtCrL(paid)}
            </strong>
          </div>

          <div title={fmtFull(remainingScope ?? uncommitted)}>
            <span className="block text-xs text-ink-muted">
              {remainingScope != null ? "Remaining scope estimate" : "Uncommitted budget"}
            </span>
            <strong className="mt-0.5 block font-heading text-lg sm:text-xl font-bold tracking-tight text-navy">
              {fmtCrL(remainingScope ?? uncommitted)}
            </strong>
            {remainingScope != null && uncommitted != null && (
              <span className="block text-[10.5px] text-ink-muted">
                of {fmtCrL(uncommitted)} uncommitted (not free savings)
              </span>
            )}
          </div>
        </div>

        {/* Budget Committed Progress Bar */}
        {committedPct != null && (
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold text-navy">Budget committed</span>
              <span className="font-mono font-semibold text-navy">
                {committedPct.toFixed(2)}%
              </span>
            </div>
            <div className="h-2.5 w-full overflow-hidden rounded-full bg-beige">
              <div
                className="h-full rounded-full bg-navy transition-all duration-300"
                style={{ width: `${committedPct}%` }}
              />
            </div>
          </div>
        )}

        {/* Stacked Allocation Breakdown (Reference Image 2 Style) */}
        {showComposition && canShowAllocation && (
          <div className="rounded-control border border-sand bg-paper/70 p-3.5 space-y-2.5">
            <div className="flex items-baseline justify-between gap-2">
              <span className="text-xs font-semibold text-navy">
                Budget Allocation &amp; Open Scope Composition
              </span>
              <span className="font-mono text-xs font-bold text-navy">{fmtCrL(approved)}</span>
            </div>
            <div className="flex h-3 w-full overflow-hidden rounded-full bg-beige">
              <div
                className="h-full bg-navy"
                style={{ width: `${segCommittedPct}%` }}
                title={`Committed POs: ${fmtCrL(committed)}`}
              />
              <div
                className="h-full bg-[#7BA0C7]"
                style={{ width: `${segOpenPct}%` }}
                title={`Open scope estimate: ${fmtCrL(remainingScope)}`}
              />
              {segHeadroomPct > 0 && (
                <div
                  className="h-full bg-status-success"
                  style={{ width: `${segHeadroomPct}%` }}
                  title={`Baseline forecast headroom: ${fmtCrL(baselineHeadroom)}`}
                />
              )}
            </div>
            <div className="space-y-1 text-[11.5px]">
              <div className="flex items-center justify-between gap-2">
                <span className="flex items-center gap-2 text-ink">
                  <span className="h-2.5 w-2.5 rounded-full bg-navy" />
                  <span>Committed purchase orders</span>
                </span>
                <span className="font-mono font-semibold text-navy">{fmtCrL(committed)}</span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="flex items-center gap-2 text-ink">
                  <span className="h-2.5 w-2.5 rounded-full bg-[#7BA0C7]" />
                  <span>Estimated open procurement scope</span>
                </span>
                <span className="font-mono font-semibold text-navy">{fmtCrL(remainingScope)}</span>
              </div>
              <div className="flex items-center justify-between gap-2">
                <span className="flex items-center gap-2 text-ink">
                  <span className="h-2.5 w-2.5 rounded-full bg-status-success" />
                  <span>Baseline forecast headroom</span>
                </span>
                <span className="font-mono font-semibold text-navy">
                  {fmtCrL(baselineHeadroom)}
                </span>
              </div>
            </div>
          </div>
        )}

        {/* Secondary Exposure & Forecast Row */}
        {(directOverrun != null ||
          delayExposure != null ||
          effectiveForecast != null ||
          headroomWithDelay != null) && (
          <div className="grid grid-cols-2 gap-x-4 gap-y-3.5 border-t border-sand/70 pt-3.5">
            {directOverrun != null && (
              <div title={fmtFull(directOverrun)}>
                <span className="block text-xs text-ink-muted">Package overruns</span>
                <strong
                  className={cn(
                    "mt-0.5 block font-heading text-base sm:text-lg font-bold tracking-tight",
                    directOverrun > 0 ? "text-status-risk" : "text-navy"
                  )}
                >
                  {fmtCrL(directOverrun)}
                </strong>
                {overrunPkgs.length > 0 && (
                  <span className="block text-[10.5px] text-ink-muted truncate">
                    {overrunPkgs.map((p) => p.package_id).join(", ")}
                  </span>
                )}
              </div>
            )}

            {delayExposure != null && (
              <div title={fmtFull(delayExposure)}>
                <span className="block text-xs text-ink-muted">Delay exposure</span>
                <strong
                  className={cn(
                    "mt-0.5 block font-heading text-base sm:text-lg font-bold tracking-tight",
                    delayExposure > 0 ? "text-status-risk" : "text-navy"
                  )}
                >
                  {fmtCrL(delayExposure)}
                </strong>
                {fs.delay_cost_rate_per_day_inr != null && (
                  <span className="block text-[10.5px] text-ink-muted">
                    At {formatINR(Number(fs.delay_cost_rate_per_day_inr), { compact: true })}/day
                    non-overlapping
                  </span>
                )}
              </div>
            )}

            {effectiveForecast != null && (
              <div title={fmtFull(effectiveForecast)}>
                <span className="block text-xs text-ink-muted">
                  {delayExposure ? "Forecasted cost incl. delay" : "Forecast final cost"}
                </span>
                <strong className="mt-0.5 block font-heading text-base sm:text-lg font-bold tracking-tight text-navy">
                  {fmtCrL(effectiveForecast)}
                </strong>
              </div>
            )}

            {headroomWithDelay != null && (
              <div title={fmtFull(headroomWithDelay)}>
                <span className="block text-xs text-ink-muted">Projected budget headroom</span>
                <strong
                  className={cn(
                    "mt-0.5 block font-heading text-base sm:text-lg font-bold tracking-tight",
                    headroomWithDelay >= 0 ? "text-status-success" : "text-status-risk"
                  )}
                >
                  {fmtCrL(headroomWithDelay)}
                </strong>
              </div>
            )}
          </div>
        )}

        {/* Schedule Impact Sub-Card (Reference Image 3 Bottom Box) */}
        {hasSchedule && (
          <div
            data-testid="chat-schedule-impact-card"
            className="rounded-control border border-sand bg-paper/75 p-3.5 space-y-2"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-navy">
                <CalendarClock className="h-4 w-4 text-gold-ink" />
                <span>Schedule impact</span>
              </div>
              {slipDays > 0 && (
                <span className="rounded-full bg-status-risk-bg px-2.5 py-0.5 text-[11px] font-semibold text-status-risk">
                  {slipDays} days delayed
                </span>
              )}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 text-xs">
              <div>
                <span className="block text-[11px] text-ink-muted">Contract completion</span>
                <strong className="font-heading text-sm font-bold text-navy">
                  {formatPrettyDate(ss.contract_finish_date)}
                </strong>
              </div>

              <ArrowRight className="hidden sm:block h-4 w-4 shrink-0 text-ink-muted" />

              <div className="sm:text-right">
                <span className="block text-[11px] text-ink-muted">Forecast completion</span>
                <strong className="font-heading text-sm font-bold text-navy">
                  {formatPrettyDate(ss.forecast_likely)}
                </strong>
              </div>
            </div>

            {ss.forecast_earliest && ss.forecast_latest && (
              <p className="text-[10.5px] text-ink-muted border-t border-sand/60 pt-1.5">
                Forecast window: {formatPrettyDate(ss.forecast_earliest)} to{" "}
                {formatPrettyDate(ss.forecast_latest)} (
                +{ss.critical_slip_days_earliest ?? 0}d to +{ss.critical_slip_days_latest ?? 0}d ·
                overlapping activity delays not summed)
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
