"use client";

import React from "react";
import { Award, Clock, MessageSquare, ShieldAlert, TrendingUp } from "lucide-react";
import { cn } from "@/lib/utils";

interface VendorRankingCardProps {
  ranking?: Record<string, any> | null;
  onFollowUp?: (prompt: string) => void;
}

export function VendorRankingCard({ ranking, onFollowUp }: VendorRankingCardProps) {
  if (!ranking || !Array.isArray(ranking.ranked_vendors) || ranking.ranked_vendors.length === 0) {
    return null;
  }

  const rows = ranking.ranked_vendors as Record<string, any>[];
  const weights = ranking.weights || { on_time_delivery_pct: 60, communication_responsiveness_pct: 40 };
  const best = ranking.best_vendor as Record<string, any> | undefined;
  const worst = ranking.lowest_vendor as Record<string, any> | undefined;

  return (
    <div
      data-testid="chat-vendor-ranking-card"
      className="overflow-hidden rounded-card border border-sand bg-white shadow-soft"
    >
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-sand bg-beige/55 px-4 py-3">
        <div>
          <h4 className="font-heading text-sm font-bold text-navy flex items-center gap-1.5">
            <Award className="h-4 w-4 text-gold-ink" />
            <span>Project Vendor Performance Ranking</span>
          </h4>
          <p className="text-[11px] text-ink-muted">
            Evaluated {ranking.total_associated_vendors} project-associated suppliers
            {Number(ranking.excluded_shortlist_count || 0) > 0
              ? ` · ${ranking.excluded_shortlist_count} non-contracted shortlist bidders excluded`
              : ""}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5 text-[10.5px] font-medium">
          <span className="rounded-full border border-sand bg-white px-2.5 py-0.5 text-navy">
            {weights.on_time_delivery_pct}% On-Time Delivery
          </span>
          <span className="rounded-full border border-sand bg-white px-2.5 py-0.5 text-navy">
            {weights.communication_responsiveness_pct}% Communication Speed
          </span>
        </div>
      </div>

      {/* Top & Risk Summary Strip */}
      {(best || (ranking.insufficient_evidence_count || 0) > 0) && (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 border-b border-sand/70 bg-paper px-4 py-2.5 text-xs">
          {best && (
            <div className="flex items-start gap-2">
              <TrendingUp className="mt-0.5 h-3.5 w-3.5 shrink-0 text-status-success" />
              <div className="min-w-0">
                <span className="text-[10.5px] font-semibold uppercase tracking-wider text-status-success">
                  Top Performer
                </span>
                <p className="font-semibold text-navy truncate">
                  #{best.rank} {best.vendor_name} ({best.overall_score}/100)
                </p>
              </div>
            </div>
          )}
          {worst && worst.vendor_id !== best?.vendor_id && (
            <div className="flex items-start gap-2">
              <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-status-warning-ink" />
              <div className="min-w-0">
                <span className="text-[10.5px] font-semibold uppercase tracking-wider text-status-warning-ink">
                  Lowest / Action Needed
                </span>
                <p className="font-semibold text-navy truncate">
                  #{worst.rank} {worst.vendor_name} ({worst.overall_score}/100 · {worst.evidence_label})
                </p>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Ranked Table / Stacked Responsive Rows */}
      <div className="divide-y divide-sand/60">
        {rows.map((v) => {
          const isInsufficient = v.evidence_tier === "INSUFFICIENT_EVIDENCE";
          const isConfirmed = v.evidence_tier === "CONFIRMED";
          const tone = isInsufficient ? "risk" : v.delayed_deliveries > 0 && v.avg_delay_days >= 14 ? "warning" : "success";

          return (
            <div
              key={v.vendor_id}
              className={cn(
                "px-4 py-2.5 text-xs flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2",
                isInsufficient && "bg-status-warning-bg/25"
              )}
            >
              <div className="min-w-0 space-y-0.5">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="inline-flex h-5 w-6 items-center justify-center rounded bg-navy font-mono text-[10.5px] font-bold text-white">
                    #{v.rank}
                  </span>
                  <span className="font-semibold text-navy">{v.vendor_name}</span>
                  <span className="font-mono text-[10.5px] text-ink-muted">({v.vendor_id})</span>
                  <span
                    className={cn(
                      "rounded-full px-2 py-0.5 text-[10px] font-semibold",
                      isConfirmed
                        ? "bg-status-success-bg text-status-success"
                        : isInsufficient
                        ? "bg-status-risk-bg text-status-risk"
                        : "bg-status-warning-bg text-status-warning-ink"
                    )}
                  >
                    {v.evidence_label}
                  </span>
                </div>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-ink-muted">
                  <span className="inline-flex items-center gap-1">
                    <Clock className="h-3 w-3 text-gold-ink" />
                    On-time: <strong className="text-navy">{v.on_time_display}</strong> ({v.on_time_deliveries}/{v.total_eligible_deliveries} deliv.
                    {v.avg_delay_days > 0 ? `, avg ${v.avg_delay_days}d late` : ""})
                  </span>
                  <span className="inline-flex items-center gap-1">
                    <MessageSquare className="h-3 w-3 text-gold-ink" />
                    Reply: <strong className="text-navy">{v.avg_response_time_display}</strong> · {v.behavior_label}
                    {v.unanswered_requests > 0 ? ` (${v.unanswered_requests} unanswered)` : ""}
                  </span>
                </div>
              </div>

              <div className="flex items-center gap-2 shrink-0">
                <div className="text-right">
                  <span className="block font-mono text-sm font-bold text-navy">{v.overall_score}</span>
                  <span className="block text-[9.5px] text-ink-muted">/ 100</span>
                </div>
                <div className="h-2 w-16 overflow-hidden rounded-full bg-sand/70">
                  <div
                    className={cn(
                      "h-full rounded-full",
                      tone === "success" ? "bg-status-success" : tone === "warning" ? "bg-gold" : "bg-status-risk"
                    )}
                    style={{ width: `${Math.max(4, Math.min(100, Number(v.overall_score || 0)))}%` }}
                  />
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {/* Quick Follow-Up Actions */}
      {onFollowUp && (
        <div className="flex flex-wrap items-center gap-1.5 border-t border-sand bg-paper px-4 py-2.5">
          {[
            "Why is the first vendor better?",
            "Why is the last vendor performing poorly?",
            "What caused their delivery delays?",
            "Draft a follow-up email to the lowest-performing vendor.",
          ].map((chip) => (
            <button
              key={chip}
              type="button"
              onClick={() => onFollowUp(chip)}
              className="rounded-full border border-sand bg-beige/70 px-2.5 py-1 text-[11px] font-medium text-navy hover:border-navy/40 hover:bg-white cursor-pointer"
            >
              {chip}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
