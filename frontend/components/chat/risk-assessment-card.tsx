"use client";

import React, { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Layers,
  ShieldAlert,
  UserCheck,
} from "lucide-react";
import { cn, formatINR } from "@/lib/utils";

interface RiskAssessmentCardProps {
  assessment?: Record<string, any> | null;
  onFollowUp?: (prompt: string) => void;
  hideFinancialStrip?: boolean;
}

const SEV_STYLES: Record<string, string> = {
  CRITICAL: "bg-status-risk-bg text-status-risk border border-status-risk/20",
  HIGH: "bg-[#FFF7ED] text-[#C2410C] border border-[#FDBA74]/50",
  MEDIUM: "bg-status-warning-bg text-status-warning-ink border border-status-warning/25",
  LOW: "bg-status-success-bg text-status-success border border-status-success/25",
};

const SEV_BORDER: Record<string, string> = {
  CRITICAL: "border-l-[3px] border-l-status-risk",
  HIGH: "border-l-[3px] border-l-[#EA580C]",
  MEDIUM: "border-l-[3px] border-l-status-warning",
  LOW: "border-l-[3px] border-l-status-success",
};

const CAT_LABELS: Record<string, string> = {
  SCHEDULE_CASCADE: "Procurement & Submittal Dependency",
  APPROVAL_BLOCKER: "Missing Approval / Compliance Gate",
  COST_OVERRUN: "Budget & Cost Overrun",
  PRICE_HIKE: "Supplier Price Escalation",
  VENDOR_RELIABILITY: "Vendor Reliability",
  SAFETY_COMPLIANCE: "Safety & Spec Compliance",
};

const fmtCompact = (val: unknown) =>
  formatINR(Number(val || 0), { compact: true, decimals: 2, fixedDecimals: true });

export function RiskAssessmentCard({
  assessment,
  onFollowUp,
  hideFinancialStrip = false,
}: RiskAssessmentCardProps) {
  const [expandedRisks, setExpandedRisks] = useState<Record<string, boolean>>({});

  if (
    !assessment ||
    !Array.isArray(assessment.prioritized_risks) ||
    assessment.prioritized_risks.length === 0
  ) {
    return null;
  }

  const risks = assessment.prioritized_risks as Record<string, any>[];
  const specialists = (assessment.specialists_contributed || []) as string[];
  const gaps = (assessment.missing_evidence_notes || []) as string[];
  const eb = (assessment.exposure_breakdown || {}) as Record<string, any>;

  const toggleDetails = (key: string) => {
    setExpandedRisks((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  return (
    <div
      data-testid="chat-risk-assessment-card"
      className="overflow-hidden rounded-card border border-sand bg-white shadow-soft"
    >
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-sand bg-beige/45 px-4 py-3 sm:px-5">
        <div className="min-w-0">
          <h4 className="flex items-center gap-1.5 font-heading text-sm font-bold text-navy">
            <ShieldAlert className="h-4 w-4 shrink-0 text-status-risk" />
            <span>Prioritized Project Risks (Top {risks.length})</span>
          </h4>
          {!hideFinancialStrip && (
            <p className="mt-0.5 text-[11px] text-ink-muted">
              {assessment.total_risks_identified} correlated risks
              {assessment.raw_findings_count
                ? ` (consolidated from ${assessment.raw_findings_count} findings)`
                : ""}{" "}
              · Deduplicated exposure{" "}
              <strong className="text-navy">
                {fmtCompact(assessment.deduplicated_exposure_inr)}
              </strong>
              {eb.critical_path_delay_exposure_inr != null &&
              eb.direct_package_overruns_inr != null
                ? ` (${fmtCompact(eb.critical_path_delay_exposure_inr)} delay + ${fmtCompact(
                    eb.direct_package_overruns_inr
                  )} overruns)`
                : ""}
            </p>
          )}
        </div>
        {specialists.length > 0 && (
          <span className="inline-flex items-center gap-1 rounded-full border border-sand bg-white px-2.5 py-0.5 text-[10.5px] font-medium text-navy shrink-0">
            <Layers className="h-3 w-3 text-gold-ink" />
            <span>{specialists.length} domains analyzed</span>
          </span>
        )}
      </div>

      {/* Risk Rows */}
      <div className="divide-y divide-sand/70">
        {risks.map((r) => {
          const rowKey = String(r.risk_id || r.entity_id || r.priority_rank);
          const sev = String(r.severity || "HIGH").toUpperCase();
          const corr = (r.correlated_records || r.linked_dependencies || []) as string[];
          const opts = (Array.isArray(r.mitigation_options) ? r.mitigation_options : []) as Record<
            string,
            any
          >[];
          const isOpen = Boolean(expandedRisks[rowKey]);
          const hasDetails = corr.length > 0 || opts.length > 0 || Boolean(r.entity_id);
          const slip = Number(r.schedule_impact_days || 0);
          const exp = Number(r.financial_exposure_inr || 0);

          return (
            <div
              key={rowKey}
              className={cn(
                "px-4 py-3.5 sm:px-5 text-xs space-y-2 transition-colors",
                SEV_BORDER[sev] || SEV_BORDER.HIGH
              )}
            >
              {/* Title + Impact Badges */}
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="inline-flex h-5 min-w-6 items-center justify-center rounded bg-navy px-1.5 font-mono text-[10.5px] font-bold text-white">
                      #{r.priority_rank}
                    </span>
                    <span
                      className={cn(
                        "rounded-full px-2 py-0.5 text-[10px] font-semibold",
                        SEV_STYLES[sev] || SEV_STYLES.HIGH
                      )}
                    >
                      {sev}
                    </span>
                    <span className="text-[11px] font-medium text-ink-muted">
                      {CAT_LABELS[r.category] || r.category}
                    </span>
                  </div>
                  <h5 className="font-heading text-[13px] font-bold text-navy leading-snug break-words">
                    {r.title}
                  </h5>
                </div>

                {(slip > 0 || exp > 0) && (
                  <div className="flex flex-wrap items-center gap-1.5 shrink-0 font-mono text-[11px]">
                    {slip > 0 && (
                      <span className="rounded-full bg-status-risk-bg px-2 py-0.5 font-semibold text-status-risk">
                        +{slip}d delay
                      </span>
                    )}
                    {exp > 0 && (
                      <span
                        title={formatINR(exp)}
                        className="rounded-full border border-sand bg-paper px-2 py-0.5 font-semibold text-navy"
                      >
                        {fmtCompact(exp)}
                      </span>
                    )}
                  </div>
                )}
              </div>

              {/* Root Cause */}
              <p className="text-xs text-ink leading-relaxed">
                <strong className="font-semibold text-navy">Root cause:</strong> {r.root_cause}
              </p>

              {/* Highlighted Recommendation & Owner */}
              <div className="rounded-control border border-sand/80 border-l-2 border-l-status-success bg-paper/75 px-3 py-2 space-y-1">
                <p className="text-xs text-ink flex items-start gap-1.5 leading-relaxed">
                  <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-status-success" />
                  <span>
                    <strong className="font-semibold text-navy">Recommended mitigation:</strong>{" "}
                    {r.mitigation}
                  </span>
                </p>
                {(r.immediate_next_action || r.owner) && (
                  <div className="flex flex-wrap items-center justify-between gap-2 pl-5 text-[11px] text-ink-muted">
                    {r.immediate_next_action && (
                      <span>
                        <strong className="text-navy">Next step:</strong>{" "}
                        {r.immediate_next_action}
                      </span>
                    )}
                    {r.owner && (
                      <span className="inline-flex items-center gap-1 rounded bg-white px-2 py-0.5 border border-sand/80 text-navy font-medium shrink-0">
                        <UserCheck className="h-3 w-3 text-gold-ink" />
                        <span>{r.owner}</span>
                      </span>
                    )}
                  </div>
                )}
              </div>

              {/* Collapsible Technical Identifiers & Alternatives */}
              {hasDetails && (
                <div>
                  <button
                    type="button"
                    onClick={() => toggleDetails(rowKey)}
                    className="inline-flex items-center gap-1 text-[11px] font-medium text-ink-muted hover:text-navy cursor-pointer"
                  >
                    <span>
                      {isOpen
                        ? "Hide supporting identifiers"
                        : `Supporting details (${corr.length} linked record${
                            corr.length === 1 ? "" : "s"
                          })`}
                    </span>
                    {isOpen ? (
                      <ChevronUp className="h-3 w-3 text-gold-ink" />
                    ) : (
                      <ChevronDown className="h-3 w-3 text-gold-ink" />
                    )}
                  </button>

                  {isOpen && (
                    <div className="mt-2 rounded-control border border-sand/70 bg-beige/35 p-2.5 space-y-2 text-[11px]">
                      {corr.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1">
                          <span className="text-ink-muted mr-1">Linked IDs:</span>
                          {corr.map((tag) => (
                            <span
                              key={tag}
                              className="rounded border border-sand bg-white px-1.5 py-0.5 font-mono text-[10px] text-navy"
                            >
                              {tag}
                            </span>
                          ))}
                        </div>
                      )}
                      {opts.length > 0 && (
                        <ul className="space-y-1 text-ink">
                          {opts.slice(0, 3).map((opt, oidx) => (
                            <li key={oidx} className="leading-snug">
                              <strong className="text-navy">
                                {opt.title || opt.label || `Option ${oidx + 1}`}:
                              </strong>{" "}
                              {opt.summary || opt.description || opt.action}
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Disclosed Limitations */}
      {gaps.length > 0 && (
        <div className="border-t border-sand bg-status-warning-bg/45 px-4 py-2.5 text-[11px] text-status-warning-ink sm:px-5">
          <strong>Data limitations:</strong> {gaps.join(" · ")}
        </div>
      )}

      {/* Quick Follow-Up Actions */}
      {onFollowUp && (
        <div className="flex flex-wrap items-center gap-1.5 border-t border-sand bg-paper px-4 py-2.5 sm:px-5">
          {[
            "Missing approvals.",
            "Which risk should I resolve first and why?",
            "Is there another way to resolve it without increasing the budget?",
          ].map((chip) => (
            <button
              key={chip}
              type="button"
              onClick={() => onFollowUp(chip)}
              className="inline-flex items-center gap-1 rounded-full border border-sand bg-beige/70 px-2.5 py-1 text-[11px] font-medium text-navy hover:border-navy/40 hover:bg-white cursor-pointer"
            >
              <AlertTriangle className="h-3 w-3 text-gold-ink" />
              <span>{chip}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
