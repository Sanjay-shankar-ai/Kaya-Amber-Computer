"use client";

import React, { useState } from "react";
import { BookOpen, ChevronDown, ChevronUp } from "lucide-react";
import { BidLevelingComparisonPayload } from "@/lib/chat-api";
import { cn, formatINR, formatIndianDate } from "@/lib/utils";
import { SourceChip } from "@/components/ui-primitives";
import { SourceRef } from "@/lib/types";

function normCite(c: any, idx: number): SourceRef {
  return {
    id: c.id || `${c.document}-${c.locator}-${idx}`,
    source_type: c.source_type || "json",
    document: c.document || "project.json",
    locator: c.locator || "",
    excerpt: c.excerpt || "",
    verified: c.verified !== false,
  };
}

/**
 * Interactive leveled bid comparison matrix for N bids across differing scopes,
 * exclusions, spec deviations, and per-number source citations.
 */
export function BidLevelingComparisonCard({
  comparison,
}: {
  comparison: BidLevelingComparisonPayload;
}) {
  const [expandedBids, setExpandedBids] = useState<Record<string, boolean>>({});
  const [showCommonScope, setShowCommonScope] = useState(false);

  const toggleBidCites = (bidId: string) => {
    setExpandedBids((prev) => ({ ...prev, [bidId]: !prev[bidId] }));
  };

  return (
    <div
      data-testid="bid-leveling-comparison-card"
      className="mt-3 rounded-control border border-sand bg-paper p-3.5 space-y-3"
    >
      {/* Header + Package Baseline KPIs */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-sand/80 pb-2.5">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-heading text-xs font-bold uppercase tracking-wider text-navy">
              Leveled Bid Comparison · {comparison.package_id}
            </span>
            <span className="rounded-pill bg-beige px-2 py-0.5 text-[10.5px] font-semibold text-navy">
              {comparison.bid_count} bids compared
            </span>
          </div>
          <p className="mt-1 text-[11px] text-ink-muted">
            Budget Cap:{" "}
            <strong className="font-mono text-navy">
              {formatINR(comparison.budget_limit_inr)}
            </strong>{" "}
            (excl. GST) · Target Delivery:{" "}
            <strong className="font-mono text-navy">
              {formatIndianDate(comparison.target_date)}
            </strong>
          </p>
        </div>

        <button
          type="button"
          onClick={() => setShowCommonScope((v) => !v)}
          className="inline-flex items-center gap-1 rounded-control border border-sand bg-beige/60 px-2.5 py-1 text-[11px] font-medium text-navy hover:bg-beige cursor-pointer"
        >
          <span>
            {showCommonScope
              ? "Hide baseline scope"
              : `Common scope (${comparison.common_scope_items.length})`}
          </span>
          {showCommonScope ? (
            <ChevronUp className="h-3 w-3" />
          ) : (
            <ChevronDown className="h-3 w-3" />
          )}
        </button>
      </div>

      {showCommonScope && comparison.common_scope_items.length > 0 && (
        <div className="rounded-control border border-sand/80 bg-beige/40 p-2.5 text-[11px] space-y-1.5">
          <p className="font-semibold text-navy">Mandatory Common Scope Baseline:</p>
          <ul className="list-disc pl-4 space-y-0.5 text-ink">
            {comparison.common_scope_items.map((item, idx) => (
              <li key={idx}>{item}</li>
            ))}
          </ul>
          {comparison.cited_numbers.length > 0 && (
            <div className="flex flex-wrap gap-1.5 pt-1">
              {comparison.cited_numbers.flatMap((cn) =>
                cn.citations.map((c, cidx) => (
                  <SourceChip key={`${cn.metric}-${cidx}`} citation={normCite(c, cidx)} compact />
                ))
              )}
            </div>
          )}
        </div>
      )}

      {/* Leveled Bid Rows */}
      <div className="space-y-2.5">
        {comparison.bids.map((row) => {
          const isWinner =
            comparison.recommended_vendor_id === row.vendor_id &&
            row.spec_flags.length === 0 &&
            row.missing_fields.length === 0;
          const showCites = Boolean(expandedBids[row.bid_id]);
          const hasDeviations = row.spec_flags.length > 0;
          const isIncomplete = row.missing_fields.length > 0;

          return (
            <div
              key={row.bid_id}
              data-testid={`bid-row-${row.bid_id}`}
              className={cn(
                "rounded-control border p-3 transition-colors space-y-2",
                isWinner
                  ? "border-status-success/45 border-l-[3px] border-l-status-success bg-status-success-bg/35"
                  : hasDeviations
                  ? "border-status-risk/35 border-l-[3px] border-l-status-risk bg-status-risk-bg/25"
                  : isIncomplete
                  ? "border-status-warning/40 border-l-[3px] border-l-status-warning bg-status-warning-bg/35"
                  : "border-sand bg-beige/30"
              )}
            >
              {/* Top Row: Rank, Bid & Vendor, Status, Prices */}
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="inline-flex h-5 items-center rounded-pill bg-navy px-2 font-mono text-[10.5px] font-semibold text-white">
                      #{row.rank} · {row.bid_id}
                    </span>
                    <span className="text-xs font-semibold text-navy">{row.vendor_name}</span>
                    {row.model_number && (
                      <span className="font-mono text-[10.5px] text-ink-muted">
                        {row.model_number}
                      </span>
                    )}
                  </div>
                  <p
                    className={cn(
                      "mt-1 text-[11px] font-medium",
                      isWinner
                        ? "text-status-success"
                        : hasDeviations
                        ? "text-status-risk"
                        : isIncomplete
                        ? "text-status-warning-ink"
                        : "text-ink-muted"
                    )}
                  >
                    {row.status_label} · Scope completeness {row.scope_completeness_pct.toFixed(0)}%
                  </p>
                </div>

                {/* Numeric Price Summary */}
                <div className="grid grid-cols-3 gap-2 text-right text-[11px]">
                  <div>
                    <span className="block text-[10px] text-ink-muted">Base Bid</span>
                    <strong className="font-mono text-navy">
                      {row.base_price_inr != null ? formatINR(row.base_price_inr) : "N/A"}
                    </strong>
                  </div>
                  <div>
                    <span className="block text-[10px] text-ink-muted">Excl. Add</span>
                    <strong
                      className={cn(
                        "font-mono",
                        row.exclusions_add_inr > 0 ? "text-status-warning-ink" : "text-ink-muted"
                      )}
                    >
                      {row.exclusions_add_inr > 0 ? `+${formatINR(row.exclusions_add_inr)}` : "₹0"}
                    </strong>
                  </div>
                  <div>
                    <span className="block text-[10px] text-ink-muted">Leveled Total</span>
                    <strong
                      className={cn(
                        "font-mono",
                        row.within_budget === false ? "text-status-risk" : "text-navy"
                      )}
                    >
                      {row.leveled_price_inr != null ? formatINR(row.leveled_price_inr) : "N/A"}
                    </strong>
                  </div>
                </div>
              </div>

              {/* Delivery & Budget Delta Line */}
              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-ink-muted">
                <span>
                  Delivery:{" "}
                  <strong className="text-navy">
                    {row.quoted_delivery_date
                      ? formatIndianDate(row.quoted_delivery_date)
                      : "TBD / Missing"}
                  </strong>
                  {row.meets_target_date === true && " (Meets target)"}
                  {row.meets_target_date === false && " (Misses target)"}
                </span>
                {row.budget_delta_inr != null && (
                  <span className="font-mono">
                    vs Cap: {formatINR(row.budget_delta_inr, { signed: true })}
                  </span>
                )}
              </div>

              {/* Spec Deviations & Missing Data */}
              {(row.spec_flags.length > 0 || row.missing_fields.length > 0) && (
                <div className="space-y-1 text-[11px]">
                  {row.spec_flags.map((flg, fidx) => (
                    <p key={fidx} className="text-status-risk font-medium">
                      • {flg}
                    </p>
                  ))}
                  {row.missing_fields.map((mf, midx) => (
                    <p key={midx} className="text-status-warning-ink">
                      • Missing: {mf}
                    </p>
                  ))}
                </div>
              )}

              {/* Itemized Exclusions + Source Citations */}
              {row.exclusions.length > 0 && (
                <div className="rounded-control border border-sand/70 bg-paper/80 p-2 space-y-1.5">
                  <p className="text-[10.5px] font-semibold uppercase tracking-wider text-ink-muted">
                    Scope Exclusions ({row.exclusions.length})
                  </p>
                  {row.exclusions.map((ex, eidx) => (
                    <div
                      key={eidx}
                      className="text-[11px] space-y-1 border-t border-sand/50 pt-1 first:border-t-0 first:pt-0"
                    >
                      <div className="flex flex-wrap items-baseline justify-between gap-2">
                        <span className="text-ink flex-1 min-w-[200px]">{ex.item}</span>
                        <span className="font-mono font-semibold text-navy shrink-0">
                          {ex.estimated_add_cost_inr != null
                            ? `+${formatINR(ex.estimated_add_cost_inr)}`
                            : "Unpriced"}
                        </span>
                      </div>
                      <div className="flex flex-wrap gap-1">
                        <SourceChip citation={normCite(ex.citation, eidx)} compact />
                        {ex.allowance_citation && (
                          <SourceChip
                            citation={normCite(ex.allowance_citation, eidx + 100)}
                            compact
                          />
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {/* Per-Number Citations Drawer */}
              <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
                <button
                  type="button"
                  onClick={() => toggleBidCites(row.bid_id)}
                  className="inline-flex items-center gap-1 text-[11px] font-medium text-gold-ink hover:underline cursor-pointer"
                >
                  <BookOpen className="h-3 w-3" />
                  <span>
                    {showCites
                      ? "Hide cited numbers"
                      : `Cite every number (${row.cited_numbers.length})`}
                  </span>
                  {showCites ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                </button>
              </div>

              {showCites && row.cited_numbers.length > 0 && (
                <div className="rounded-control border border-sand/80 bg-paper p-2.5 space-y-2 text-[11px]">
                  {row.cited_numbers.map((cn, nidx) => (
                    <div
                      key={`${cn.metric}-${nidx}`}
                      className="space-y-1 border-b border-sand/50 pb-1.5 last:border-b-0 last:pb-0"
                    >
                      <div className="flex flex-wrap items-baseline justify-between gap-2">
                        <span className="font-medium text-navy">{cn.label}</span>
                        <span className="font-mono font-semibold text-navy">{cn.value_display}</span>
                      </div>
                      {cn.formula && (
                        <p className="font-mono text-[10.5px] text-ink-muted">{cn.formula}</p>
                      )}
                      {cn.citations.length > 0 && (
                        <div className="flex flex-wrap gap-1">
                          {cn.citations.map((c, cidx) => (
                            <SourceChip key={cidx} citation={normCite(c, cidx)} compact />
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
