"use client";

import React, { useState } from "react";
import { motion } from "framer-motion";
import {
  AlertTriangle,
  BookOpen,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Copy,
  Download,
  Eye,
  FileSpreadsheet,
  FileText,
  HelpCircle,
  History,
  Mail,
  Send,
  Sparkles,
  Volume2,
  VolumeX,
  XCircle,
} from "lucide-react";
import {
  ChatQueryResponse,
  ProjectHighlightTarget,
  ReportCardPayload,
  VendorEmailDraftApproval,
  downloadReportFile,
} from "@/lib/chat-api";
import { BidLevelingComparisonCard } from "@/components/chat/bid-comparison-card";
import { FinancialOverviewCard } from "@/components/chat/financial-overview-card";
import { RiskAssessmentCard } from "@/components/chat/risk-assessment-card";
import { SourcingCardActions, SourcingChatSection } from "@/components/chat/sourcing-cards";
import { VendorRankingCard } from "@/components/chat/vendor-ranking-card";
import { cn, formatINR, formatIndianDate } from "@/lib/utils";
import {
  SourceChip,
  StatusChip,
  confidenceWord,
} from "@/components/ui-primitives";
import {
  extractLeadSummary,
  normCitation,
  renderRichInline,
  StructuredTextBulletin,
} from "@/components/chat/structured-bulletin";
import { VendorApprovalCard } from "@/components/chat/vendor-approval-card";

export { VendorApprovalCard };

export interface ChatTurnItem {
  id: string;
  role: "user" | "assistant" | "confirmation";
  timestamp: string;
  text?: string;
  response?: ChatQueryResponse;
  confirmation?: {
    status: "SENT" | "REJECTED" | "SKIPPED_DUPLICATE" | "NEEDS_HUMAN_REVIEW";
    text: string;
    waitingStatus?: string | null;
    logId?: number | null;
    vendorId: string;
    vendorName: string;
  };
}

export const ChatTurnView = React.memo(function ChatTurnView({
  turn,
  draftStates,
  onApproveDrafts,
  onOpenReport,
  onHighlightTarget,
  onOpenAuditLog,
  onFollowUp,
  sourcingActions,
  editorial = false,
}: {
  turn: ChatTurnItem;
  draftStates: Record<string, VendorEmailDraftApproval>;
  onApproveDrafts: (
    decisions: {
      approval_id: string;
      decision: "send" | "reject";
      edited_subject?: string;
      edited_body?: string;
    }[]
  ) => Promise<void>;
  onOpenReport: (card: ReportCardPayload) => void;
  onHighlightTarget: (target: ProjectHighlightTarget) => void;
  onOpenAuditLog?: () => void;
  onFollowUp?: (prompt: string) => void;
  sourcingActions?: SourcingCardActions;
  editorial?: boolean;
}) {
  const [showDetails, setShowDetails] = useState(false);
  const [showHeaderSources, setShowHeaderSources] = useState(false);
  const [showOtherDelays, setShowOtherDelays] = useState(false);
  const [showDraftCards, setShowDraftCards] = useState(
    () => turn.response?.intent === "vendor_followup_email" || !turn.response?.structured_card
  );
  const [submittingBatch, setSubmittingBatch] = useState(false);
  const [copied, setCopied] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [downloadingFmt, setDownloadingFmt] = useState<"pdf" | "docx" | null>(null);
  const [downloadErr, setDownloadErr] = useState<string | null>(null);
  const draftsContainerRef = React.useRef<HTMLDivElement | null>(null);

  const handleDownloadReport = async (fmt: "pdf" | "docx") => {
    const card = res?.report_card;
    if (!card || downloadingFmt) return;
    const targetUrl = fmt === "pdf" ? card.pdf_url : card.docx_url;
    if (!targetUrl) return;
    setDownloadErr(null);
    setDownloadingFmt(fmt);
    try {
      const dlName = (fmt === "pdf" && card.filename) ? card.filename : `${card.report_id}.${fmt}`;
      await downloadReportFile(targetUrl, dlName, card.state_hash);
    } catch (err: any) {
      setDownloadErr(err?.message || `Could not download ${fmt.toUpperCase()} report.`);
    } finally {
      setDownloadingFmt(null);
    }
  };

  /* 1. User Bubble (Navy) */
  if (turn.role === "user") {
    return (
      <div className="flex justify-end scroll-mt-6">
        <div
          className={cn(
            "bg-navy text-white shadow-soft",
            editorial
              ? "max-w-[82%] rounded-2xl px-4 py-2.5"
              : "max-w-[88%] rounded-card px-4 py-3"
          )}
        >
          <p className="whitespace-pre-wrap text-sm leading-relaxed">{turn.text}</p>
          {!editorial && (
            <p className="mt-1 text-right text-[10px] text-beige/70">{turn.timestamp}</p>
          )}
        </div>
      </div>
    );
  }

  /* 2. Sent / Rejected / Vendor Reply Confirmation Bubble */
  if (turn.role === "confirmation" && turn.confirmation) {
    const cf = turn.confirmation;
    const ok = cf.status === "SENT" || cf.status === "SKIPPED_DUPLICATE";
    return (
      <motion.div
        initial={{ opacity: 0, y: 5 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.16 }}
        data-testid="chat-confirmation-card"
        className={cn(
          "rounded-card border p-3.5 shadow-soft",
          ok
            ? "border-status-success/30 border-l-[3px] border-l-status-success bg-status-success-bg/55"
            : cf.status === "REJECTED"
            ? "border-sand bg-white"
            : "border-status-warning/35 border-l-[3px] border-l-status-warning bg-status-warning-bg/50"
        )}
      >
        <div className="flex items-start justify-between gap-2.5 text-xs sm:text-sm">
          <div className="flex items-start gap-2">
            {ok ? (
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-status-success" />
            ) : cf.status === "REJECTED" ? (
              <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-ink-muted" />
            ) : (
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-status-warning-ink" />
            )}
            <div>
              <p className="font-medium text-navy">{cf.text}</p>
              {cf.waitingStatus && (
                <p className="mt-1 text-xs text-ink-muted">{cf.waitingStatus}</p>
              )}
            </div>
          </div>
          <span className="shrink-0 text-[10px] text-ink-muted">{turn.timestamp}</span>
        </div>
      </motion.div>
    );
  }

  /* 3. Assistant Grounded Paper Card (Brief first + expandable "Show details") */
  const res = turn.response;
  if (!res) return null;

  const liveDrafts = (res.email_drafts || []).map((d) => draftStates[d.approval_id] || d);
  const actionablePending = liveDrafts.filter(
    (d) => d.status === "PENDING" && !d.missing_contact
  );

  const visibleStepsTaken = (res.steps_taken || []).filter(
    (s) => !/\b(WAITING_HUMAN|VERIFIED|PostgresSaver|JOB-\w+|Unified\s+\d)\b|^S\d+\s*[·:]/i.test(s)
  );
  const visibleScopeNote =
    res.scope_note && !/\b(LangGraph Orchestrator|PostgresSaver|JOB-\w+)\b/i.test(res.scope_note)
      ? res.scope_note
      : null;

  const hasStructuredDeck = Boolean(
    res.risk_assessment?.prioritized_risks?.length ||
      res.vendor_ranking?.ranked_vendors?.length ||
      res.sourcing_result?.options?.length
  );

  const hasExpandableDetails = Boolean(
    res.details_text ||
      hasStructuredDeck ||
      visibleStepsTaken.length > 0 ||
      (!res.structured_card && res.materials_table && res.materials_table.length > 0) ||
      (res.vendors_table && res.vendors_table.length > 0) ||
      res.bid_comparison ||
      res.cost_summary ||
      (res.citations && res.citations.length > 0)
  );

  const revealAndScrollToDrafts = () => {
    setShowDraftCards(true);
    window.setTimeout(() => {
      draftsContainerRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }, 60);
  };

  const handleSendAll = async () => {
    if (actionablePending.length === 0) return;
    setSubmittingBatch(true);
    try {
      await onApproveDrafts(
        actionablePending.map((d) => ({ approval_id: d.approval_id, decision: "send" as const }))
      );
    } finally {
      setSubmittingBatch(false);
    }
  };

  const handleCopyAnswer = async () => {
    try {
      await navigator.clipboard.writeText(res.answer_text || "");
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {}
  };

  const handleToggleSpeak = () => {
    if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
    if (speaking) {
      window.speechSynthesis.cancel();
      setSpeaking(false);
      return;
    }
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(res.answer_text || "");
    utter.onend = () => setSpeaking(false);
    utter.onerror = () => setSpeaking(false);
    setSpeaking(true);
    window.speechSynthesis.speak(utter);
  };

  const sc = res.structured_card;
  const confWord = confidenceWord(res.confidence.score);
  const isLowConfidence = res.confidence.score < 0.7;
  const citeCount = res.citations?.length || 0;
  const livePendingNotice =
    actionablePending.length > 0
      ? `${actionablePending.length} follow-up email${actionablePending.length === 1 ? "" : "s"} waiting for your approval`
      : null;

  return (
    <motion.div
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.18 }}
      className="space-y-4 scroll-mt-6"
    >
      {/* Clean Paper Reply Card OR Open Editorial Container */}
      <div
        className={cn(
          editorial
            ? "space-y-4 py-1"
            : "space-y-4 rounded-card border border-sand bg-white p-4 sm:p-5 shadow-soft"
        )}
      >
        {/* Message Header: Amber Avatar + Name + Timestamp + Expandable "Based on N sources" */}
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-muted">
          <div className="flex items-center gap-2">
            <span
              className="flex h-6 w-6 shrink-0 items-center justify-center rounded-control bg-navy font-heading text-xs font-bold text-gold shadow-soft"
              aria-hidden="true"
            >
              A
            </span>
            <span className="font-semibold text-navy">Amber</span>
            <span aria-hidden="true">·</span>
            <span>{turn.timestamp}</span>
          </div>

          <div className="flex items-center gap-2">
            {citeCount > 0 && (
              <button
                type="button"
                onClick={() => setShowHeaderSources((v) => !v)}
                className="inline-flex items-center gap-1 rounded-full border border-sand bg-beige/70 px-2.5 py-0.5 text-[11px] font-medium text-navy hover:border-navy/40 cursor-pointer"
              >
                <BookOpen className="h-3 w-3 text-gold-ink" />
                <span>Based on {citeCount} source{citeCount === 1 ? "" : "s"}</span>
                {showHeaderSources ? (
                  <ChevronUp className="h-3 w-3" />
                ) : (
                  <ChevronDown className="h-3 w-3" />
                )}
              </button>
            )}
          </div>
        </div>

        {/* Inline Header Sources Strip */}
        {showHeaderSources && citeCount > 0 && (
          <div className="rounded-control border border-sand bg-paper/70 p-2.5 flex flex-wrap gap-1.5">
            {res.citations.map((c, idx) => (
              <SourceChip key={idx} citation={normCitation(c, idx)} compact />
            ))}
          </div>
        )}

        {/* Explicit Top Notice ONLY if Whole-Answer Confidence is Low */}
        {isLowConfidence && (
          <div className="rounded-control border border-status-risk/35 bg-status-risk-bg px-3 py-2 text-xs text-status-risk">
            <strong>{confWord}:</strong> {res.confidence.rationale}
          </div>
        )}

        {visibleScopeNote && (
          <p
            className={cn(
              "text-xs text-ink-muted",
              editorial
                ? "border-l-2 border-gold/60 pl-2.5 py-0.5"
                : "rounded-control border border-sand bg-paper px-3 py-1.5"
            )}
          >
            {visibleScopeNote}
          </p>
        )}

        {/* STRUCTURED ANSWER CARD (delay_analysis & materials_status) */}
        {sc ? (
          <div data-testid="structured-delay-card" className="space-y-4">
            {/* 1. VERDICT LINE */}
            <p className="text-[15px] font-semibold leading-snug text-navy">
              {sc.verdict_line}
            </p>

            {/* 2. KEY NUMBERS ROW (3-4 small tiles) */}
            {sc.key_numbers.length > 0 && (
              <div
                className={cn(
                  "grid gap-2.5",
                  sc.key_numbers.length >= 4
                    ? "grid-cols-2 sm:grid-cols-4"
                    : "grid-cols-3"
                )}
              >
                {sc.key_numbers.map((tile) => (
                  <div
                    key={tile.label}
                    className={cn(
                      "rounded-control border border-sand bg-paper px-3 py-2",
                      tile.tone === "risk" && "border-l-[3px] border-l-status-risk",
                      tile.tone === "warning" && "border-l-[3px] border-l-status-warning",
                      tile.tone === "success" && "border-l-[3px] border-l-status-success"
                    )}
                  >
                    <span className="block text-[11px] text-ink-muted">{tile.label}</span>
                    <strong className="mt-0.5 block font-heading text-sm sm:text-base font-bold text-navy">
                      {tile.value}
                    </strong>
                  </div>
                ))}
              </div>
            )}

            {/* 3. WHAT IS DRIVING THE DELAY (Top 3) */}
            {sc.top_drivers.length > 0 && (
              <div className="space-y-2">
                <h4 className="text-xs font-semibold uppercase tracking-wider text-ink-muted">
                  What is driving the delay (Top {sc.top_drivers.length})
                </h4>
                <div className="space-y-2.5">
                  {sc.top_drivers.map((item) => {
                    const tier = item.impact_tier || (item.drives_finish_date ? "drives_finish" : "watch");
                    return (
                      <div
                        key={item.material_id}
                        className={cn(
                          "rounded-card border border-sand bg-paper/75 p-3 space-y-1.5",
                          tier === "drives_finish" && "border-l-[3px] border-l-status-risk",
                          tier === "watch" && "border-l-[3px] border-l-status-warning"
                        )}
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="min-w-0">
                            <span className="font-semibold text-sm text-navy">
                              {item.material_name}
                            </span>{" "}
                            <span className="font-mono text-[11px] text-ink-muted">
                              ({item.material_id})
                            </span>
                          </div>
                          <div className="flex items-center gap-1.5 shrink-0">
                            {item.days_late > 0 && (
                              <span className="font-mono text-xs font-semibold text-status-risk">
                                +{item.days_late}d late
                              </span>
                            )}
                            <span
                              className={cn(
                                "rounded-full px-2 py-0.5 text-[10px] font-semibold",
                                tier === "drives_finish"
                                  ? "bg-status-risk-bg text-status-risk"
                                  : tier === "watch"
                                  ? "bg-status-warning-bg text-status-warning-ink"
                                  : "bg-beige text-ink-muted"
                              )}
                            >
                              {tier === "drives_finish"
                                ? "Drives the finish date"
                                : tier === "watch"
                                ? "Watch"
                                : "Has float"}
                            </span>
                          </div>
                        </div>

                        <p className="text-xs text-ink-muted">
                          Vendor:{" "}
                          <strong className="font-semibold text-navy">
                            {item.vendor_name || "No vendor linked"}
                          </strong>
                          {item.vendor_id && item.vendor_id !== "No vendor linked" && (
                            <span className="ml-1 font-mono text-[11px] text-ink-muted">
                              ({item.vendor_id})
                            </span>
                          )}
                        </p>

                        <p className="text-xs text-ink leading-relaxed">{item.reason}</p>

                        {item.citations && item.citations.length > 0 && (
                          <div className="flex flex-wrap gap-1.5 pt-0.5">
                            {item.citations.slice(0, 2).map((c, cidx) => (
                              <SourceChip key={cidx} citation={normCitation(c, cidx)} compact />
                            ))}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {/* 4. OTHER DELAYS (Collapsed List) */}
            {sc.other_items.length > 0 && (
              <div className="rounded-control border border-sand bg-beige/40">
                <button
                  type="button"
                  onClick={() => setShowOtherDelays((v) => !v)}
                  className="flex w-full items-center justify-between px-3 py-2 text-xs font-medium text-navy hover:bg-beige/80 cursor-pointer"
                >
                  <span>Other delays &amp; tracked items ({sc.other_items.length})</span>
                  {showOtherDelays ? (
                    <ChevronUp className="h-3.5 w-3.5 text-gold-ink" />
                  ) : (
                    <ChevronDown className="h-3.5 w-3.5 text-gold-ink" />
                  )}
                </button>
                {showOtherDelays && (
                  <div className="border-t border-sand divide-y divide-sand/70 px-3 py-1">
                    {sc.other_items.map((item) => {
                      const tier = item.impact_tier || (item.is_delayed_or_at_risk ? "watch" : "has_float");
                      return (
                        <div key={item.material_id} className="py-2 space-y-1 text-xs">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <div className="min-w-0 truncate">
                              <span className="font-medium text-navy">{item.material_name}</span>{" "}
                              <span className="font-mono text-[10.5px] text-ink-muted">
                                ({item.material_id})
                              </span>
                              <span className="text-ink-muted">
                                {" "}
                                · {item.vendor_name || "No vendor linked"}
                                {item.vendor_id && item.vendor_id !== "No vendor linked"
                                  ? ` (${item.vendor_id})`
                                  : ""}
                              </span>
                            </div>
                            <div className="flex items-center gap-1.5 shrink-0">
                              <span className="font-mono text-[11px] text-ink-muted">
                                {item.days_late > 0
                                  ? `+${item.days_late}d late`
                                  : `${item.float_days}d float`}
                              </span>
                              <span
                                className={cn(
                                  "rounded-full px-2 py-0.5 text-[10px] font-medium",
                                  tier === "watch"
                                    ? "bg-status-warning-bg text-status-warning-ink"
                                    : "bg-beige text-ink-muted"
                                )}
                              >
                                {tier === "watch" ? "Watch" : "Has float"}
                              </span>
                            </div>
                          </div>
                          {item.citations && item.citations.length > 0 && (
                            <div className="flex flex-wrap gap-1">
                              {item.citations.slice(0, 1).map((c, cidx) => (
                                <SourceChip key={cidx} citation={normCitation(c, cidx)} compact />
                              ))}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            {/* 5. WHAT WE DON'T KNOW YET (Suspected Causes) */}
            {sc.suspected_causes.length > 0 && (
              <div
                data-testid="suspected-causes-box"
                className="rounded-control border border-dashed border-sand-strong bg-beige/45 p-3 space-y-2"
              >
                <div className="flex items-center gap-1.5 text-xs font-semibold text-navy">
                  <HelpCircle className="h-3.5 w-3.5 text-gold-ink shrink-0" />
                  <span>What we don&apos;t know yet ({sc.suspected_causes.length} suspected, unconfirmed)</span>
                </div>
                <div className="space-y-1.5">
                  {sc.suspected_causes.map((su, idx) => (
                    <div key={`${su.material_id || su.material_name}-${idx}`} className="text-xs space-y-1">
                      <p className="text-ink">
                        <strong className="text-navy">{su.material_name}</strong>
                        {su.material_id && (
                          <span className="ml-1 font-mono text-[10.5px] text-ink-muted">
                            ({su.material_id})
                          </span>
                        )}
                        <span className="text-ink-muted">
                          {" "}
                          · {su.vendor_name || "No vendor linked"}
                          {su.vendor_id ? ` (${su.vendor_id})` : ""}
                        </span>
                      </p>
                      <p className="text-[11px] text-ink-muted">{su.missing_evidence}</p>
                      {su.citations && su.citations.length > 0 && (
                        <div className="flex flex-wrap gap-1">
                          {su.citations.slice(0, 1).map((c, cidx) => (
                            <SourceChip key={cidx} citation={normCitation(c, cidx)} compact />
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        ) : (
          /* Structured Enterprise Visual Presentation (avoid duplicating cards as walls of text) */
          <div className="space-y-4">
            {hasStructuredDeck ? (
              <p className="text-sm leading-relaxed text-ink">
                {renderRichInline(extractLeadSummary(res.answer_text))}
              </p>
            ) : (
              <StructuredTextBulletin text={res.answer_text} editorial={editorial} />
            )}
            {res.risk_assessment && res.risk_assessment.prioritized_risks?.length ? (
              <>
                <RiskAssessmentCard
                  assessment={res.risk_assessment}
                  onFollowUp={onFollowUp}
                  hideFinancialStrip={Boolean(res.risk_assessment.show_financial_overview)}
                />
                {res.risk_assessment.show_financial_overview &&
                (res.risk_assessment.financial_summary || res.risk_assessment.schedule_summary) ? (
                  <FinancialOverviewCard
                    projectName={res.risk_assessment.project_name}
                    financialSummary={res.risk_assessment.financial_summary}
                    scheduleSummary={res.risk_assessment.schedule_summary}
                    exposureBreakdown={res.risk_assessment.exposure_breakdown}
                  />
                ) : null}
              </>
            ) : res.cost_summary ? (
              <FinancialOverviewCard costSummary={res.cost_summary} />
            ) : null}
            {res.bid_comparison && res.bid_comparison.bids.length > 0 && (
              <BidLevelingComparisonCard comparison={res.bid_comparison} />
            )}
          </div>
        )}

        {/* Confidence Reason Line (shown once at bottom when Medium/High; omitted on casual greetings) */}
        {!isLowConfidence && res.intent !== "conversational" && (
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-sand/70 pt-2.5 text-xs">
            <div className="flex items-center gap-2 min-w-0">
              <span
                className={cn(
                  "h-2 w-2 shrink-0 rounded-full",
                  res.confidence.score >= 0.85 ? "bg-status-success" : "bg-status-warning"
                )}
                aria-hidden="true"
              />
              <span className="text-ink">
                <strong
                  className={cn(
                    "font-semibold",
                    res.confidence.score >= 0.85
                      ? "text-status-success"
                      : "text-status-warning-ink"
                  )}
                >
                  {confWord}:
                </strong>{" "}
                <span className="text-ink-muted">{res.confidence.rationale}</span>
              </span>
            </div>
          </div>
        )}

        {/* Action Row: Copy · Read aloud · Show details · Show [item] on project view */}
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-muted">
          <div className="flex flex-wrap items-center gap-1">
            <button
              type="button"
              onClick={() => void handleCopyAnswer()}
              title="Copy response"
              aria-label="Copy response"
              className="inline-flex h-7 items-center gap-1 rounded-control px-2 text-[11px] font-medium text-ink-muted hover:bg-beige hover:text-navy cursor-pointer"
            >
              {copied ? <Check className="h-3.5 w-3.5 text-status-success" /> : <Copy className="h-3.5 w-3.5" />}
              <span>{copied ? "Copied" : "Copy"}</span>
            </button>
            <button
              type="button"
              onClick={handleToggleSpeak}
              title={speaking ? "Stop reading aloud" : "Read response aloud"}
              aria-label={speaking ? "Stop reading aloud" : "Read response aloud"}
              className="inline-flex h-7 items-center gap-1 rounded-control px-2 text-[11px] font-medium text-ink-muted hover:bg-beige hover:text-navy cursor-pointer"
            >
              {speaking ? (
                <>
                  <VolumeX className="h-3.5 w-3.5 text-status-risk" />
                  <span>Stop</span>
                </>
              ) : (
                <>
                  <Volume2 className="h-3.5 w-3.5" />
                  <span>Read aloud</span>
                </>
              )}
            </button>
            {hasExpandableDetails && (
              <button
                type="button"
                onClick={() => setShowDetails((v) => !v)}
                className="inline-flex h-7 items-center gap-1 rounded-control px-2 text-[11px] font-medium text-navy hover:bg-beige cursor-pointer"
              >
                {showDetails ? (
                  <>
                    <ChevronUp className="h-3.5 w-3.5 text-gold-ink" />
                    <span>Hide details</span>
                  </>
                ) : (
                  <>
                    <ChevronDown className="h-3.5 w-3.5 text-gold-ink" />
                    <span>Show details</span>
                  </>
                )}
              </button>
            )}
            {res.highlight_target && (
              <button
                type="button"
                onClick={() => onHighlightTarget(res.highlight_target!)}
                className="inline-flex h-7 items-center gap-1 rounded-control border border-gold/50 bg-beige/60 px-2.5 text-[11px] font-medium text-navy hover:bg-beige cursor-pointer"
              >
                <Eye className="h-3.5 w-3.5 text-gold-ink" />
                <span>Show {res.highlight_target.id} on project view</span>
              </button>
            )}
            {res.scope_note === "audit_log_requested" && onOpenAuditLog && (
              <button
                type="button"
                onClick={onOpenAuditLog}
                className="inline-flex h-7 items-center gap-1 rounded-control border border-gold/50 bg-beige/60 px-2.5 text-[11px] font-medium text-navy hover:bg-beige cursor-pointer"
              >
                <History className="h-3.5 w-3.5 text-gold-ink" />
                <span>Open Audit Log &amp; Downloads</span>
              </button>
            )}
          </div>
        </div>

        {/* Expandable Details Region: Real Steps Amber Checked + Data Breakdown */}
        {showDetails && (
          <div className="mt-2 space-y-3 border-t border-sand pt-3 text-xs">
            {visibleStepsTaken.length > 0 && (
              <div className="rounded-control border border-sand bg-paper p-3 space-y-1.5">
                <p className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                  Analysis checks
                </p>
                <ul className="space-y-1">
                  {visibleStepsTaken.map((step, sidx) => (
                    <li key={sidx} className="flex items-start gap-2 text-xs text-ink">
                      <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0 text-status-success" />
                      <span>{step}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {res.details_text && visibleStepsTaken.length === 0 && (
              <div className="rounded-control border border-sand bg-paper p-3">
                <StructuredTextBulletin text={res.details_text} compact />
              </div>
            )}

            {/* Compact Materials List for non-structured responses */}
            {!sc && res.materials_table && res.materials_table.length > 0 && (
              <div className="space-y-2">
                {res.materials_table.map((m) => (
                  <div
                    key={m.material_id}
                    className={cn(
                      "rounded-control border border-sand p-3",
                      m.is_delayed_or_at_risk ? "bg-status-warning-bg/35" : "bg-paper"
                    )}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                      <span className="font-semibold text-navy">
                        {m.material_name}{" "}
                        <span className="font-mono text-[11px] font-normal text-ink-muted">
                          ({m.material_id})
                        </span>
                      </span>
                      <StatusChip
                        label={
                          m.days_late > 0
                            ? `${m.days_late} days late`
                            : m.plain_status || m.status.replace("_", " ")
                        }
                        tone={m.is_delayed_or_at_risk ? "risk" : "success"}
                      />
                    </div>
                    <p className="mt-1 text-[11px] text-ink-muted">
                      Vendor: <strong className="text-navy">{m.vendor_name}</strong>{" "}
                      <span className="font-mono">(vendor {m.vendor_id})</span> · Expected:{" "}
                      <span className="font-mono">{formatIndianDate(m.expected_delivery_range)}</span>
                    </p>
                    <p className="mt-1 text-[11px] text-ink leading-snug">{m.reason}</p>
                  </div>
                ))}
              </div>
            )}

            {/* Vendors & Saved Contacts List */}
            {res.vendors_table && res.vendors_table.length > 0 && (
              <div className="space-y-2">
                {res.vendors_table.map((v: any, idx: number) => (
                  <div
                    key={`${v.vendor_id || v.vendor_name}-${idx}`}
                    className="rounded-control border border-sand bg-paper p-3"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-navy">
                        {v.vendor_name}{" "}
                        {v.vendor_id && (
                          <span className="font-mono text-[11px] font-normal text-ink-muted">
                            (vendor {v.vendor_id})
                          </span>
                        )}
                      </span>
                      {Number(v.total_po_value_inr || 0) > 0 && (
                        <span className="font-mono text-navy">
                          {formatINR(v.total_po_value_inr, { compact: true })}
                        </span>
                      )}
                    </div>
                    {(v.contact_person || v.email || v.phone) && (
                      <p className="mt-1 text-[11px] text-navy">
                        {v.contact_person && v.contact_person !== "Data not available" && (
                          <span>
                            Contact: <strong>{v.contact_person}</strong> ·{" "}
                          </span>
                        )}
                        {v.email && v.email !== "Data not available" && (
                          <span className="font-mono">{v.email}</span>
                        )}
                        {v.phone && v.phone !== "Data not available" && (
                          <span className="font-mono"> · {v.phone}</span>
                        )}
                      </p>
                    )}
                    <p className="mt-1 text-[11px] text-ink-muted">
                      {v.on_time_display && v.on_time_display !== "Data not available" && (
                        <>
                          On-time rate: <strong>{v.on_time_display}</strong> ·{" "}
                        </>
                      )}
                      {v.prior_history_note}
                    </p>
                  </div>
                ))}
              </div>
            )}

            {/* Full Text Summary when Visual Cards Replaced Duplicate Prose */}
            {hasStructuredDeck && res.answer_text && (
              <div className="rounded-control border border-sand bg-paper p-3 space-y-1.5">
                <p className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">Full synthesized narrative</p>
                <StructuredTextBulletin text={res.answer_text} compact />
              </div>
            )}

            {/* Sources */}
            {res.citations && res.citations.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {res.citations.slice(0, res.bid_comparison ? 40 : 8).map((c, idx) => (
                  <SourceChip key={idx} citation={normCitation(c, idx)} compact />
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {/* AMBER SUGGESTS + PENDING SYNC + 3 FOLLOW-UP CHIPS */}
      {sc && (
        <div className="space-y-3">
          {livePendingNotice && !showDraftCards && (
            <div
              data-testid="pending-approvals-in-thread"
              className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-gold/60 bg-status-warning-bg/75 px-3.5 py-2 text-xs text-navy"
            >
              <span className="font-medium">{livePendingNotice}</span>
              <button
                type="button"
                onClick={revealAndScrollToDrafts}
                className="rounded-control bg-navy px-3 py-1 text-[11px] font-semibold text-white hover:bg-navy-hover cursor-pointer"
              >
                Review them
              </button>
            </div>
          )}

          <div
            data-testid="amber-suggests-box"
            className="rounded-card border border-sand bg-paper p-3.5 shadow-soft space-y-2.5"
          >
            <div className="flex items-start gap-2">
              <Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-gold-ink" />
              <div>
                <p className="text-xs font-semibold text-navy">Amber suggests</p>
                <p className="text-xs text-ink-muted leading-snug">{sc.amber_suggests_text}</p>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {sc.suggested_actions.map((act) => {
                if (act.action_id === "draft_emails") {
                  return (
                    <button
                      key={act.action_id}
                      type="button"
                      onClick={revealAndScrollToDrafts}
                      className="btn-primary px-3 py-1.5 text-xs cursor-pointer"
                    >
                      <Mail className="h-3.5 w-3.5 text-gold" />
                      <span>
                        {showDraftCards ? "Review email drafts" : act.label}
                        {actionablePending.length > 0 ? ` (${actionablePending.length})` : ""}
                      </span>
                    </button>
                  );
                }
                return (
                  <button
                    key={act.action_id}
                    type="button"
                    onClick={() => act.query && onFollowUp?.(act.query)}
                    className="btn-subtle px-3 py-1.5 text-xs cursor-pointer"
                  >
                    <span>{act.label}</span>
                  </button>
                );
              })}
            </div>
          </div>

          {sc.follow_up_chips.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {sc.follow_up_chips.map((chip) => (
                <button
                  key={chip}
                  type="button"
                  onClick={() => onFollowUp?.(chip)}
                  className="rounded-full border border-sand bg-beige/70 px-3 py-1 text-xs font-medium text-navy transition-colors hover:border-navy/40 hover:bg-paper cursor-pointer"
                >
                  {chip}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      <SourcingChatSection res={res} actions={sourcingActions} />
      <VendorRankingCard ranking={res.vendor_ranking} onFollowUp={onFollowUp} />

      {/* On-Demand Report Card (Preview + Download PDF + Download DOCX) */}
      {res.report_card && (
        <div
          data-testid="chat-report-card"
          className="overflow-hidden rounded-card border border-sand bg-white shadow-card"
        >
          <div className="bg-navy px-4 py-3.5 text-beige flex items-center justify-between gap-2">
            <div className="min-w-0">
              <p className="font-mono text-[11px] text-gold truncate">
                {res.report_card.report_id} · {formatIndianDate(res.report_card.report_date)}
                {res.report_card.file_size_bytes ? ` · ${Math.max(1, Math.round(res.report_card.file_size_bytes / 1024))} KB` : ""}
              </p>
              <h3 className="mt-0.5 font-heading text-base font-bold text-white">
                {res.report_card.title
                  ? `${res.report_card.title}${res.report_card.project_name ? ` — ${res.report_card.project_name}` : ""}`
                  : res.report_card.report_id.startsWith("RPT-BIDS-")
                  ? "Vendor Bid Comparison Report"
                  : "Project Alpha Report (A4)"}
              </h3>
            </div>
            <StatusChip
              label={res.report_card.verdict === "ON TRACK" ? "On track" : res.report_card.verdict === "AT RISK" ? "At risk" : "Delayed"}
              tone={
                res.report_card.verdict === "DELAYED"
                  ? "risk"
                  : res.report_card.verdict === "AT RISK"
                  ? "warning"
                  : "success"
              }
            />
          </div>
          <div className="h-[2px] w-full bg-gold" />

          <div className="p-4 space-y-3">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-xs">
              {res.report_card.kpis.slice(0, 4).map((k) => (
                <div key={k.label} className="min-w-0 rounded-control border border-sand bg-paper p-2.5">
                  <span className="block text-[11px] text-ink-muted">{k.label}</span>
                  <strong className="mt-0.5 block font-heading text-sm sm:text-base font-bold text-navy leading-snug break-words">
                    {k.value}
                  </strong>
                </div>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-2 pt-1">
              <button
                type="button"
                onClick={() => onOpenReport(res.report_card!)}
                className="btn-secondary px-3 py-1.5 text-xs cursor-pointer"
              >
                <FileText className="h-3.5 w-3.5 text-gold-ink" />
                <span>Preview</span>
              </button>
              <button
                type="button"
                disabled={downloadingFmt !== null}
                onClick={() => void handleDownloadReport("pdf")}
                className="btn-primary px-3 py-1.5 text-xs cursor-pointer"
              >
                <Download className="h-3.5 w-3.5" />
                <span>{downloadingFmt === "pdf" ? "Downloading PDF..." : "Download PDF"}</span>
              </button>
              {res.report_card.docx_url && (
                <button
                  type="button"
                  disabled={downloadingFmt !== null}
                  onClick={() => void handleDownloadReport("docx")}
                  className="btn-secondary px-3 py-1.5 text-xs cursor-pointer"
                >
                  <FileSpreadsheet className="h-3.5 w-3.5 text-navy" />
                  <span>{downloadingFmt === "docx" ? "Downloading DOCX..." : "Download DOCX"}</span>
                </button>
              )}
            </div>
            {downloadErr && (
              <p className="text-[11px] text-status-risk">{downloadErr}</p>
            )}
          </div>
        </div>
      )}

      {/* RFQ Quote Barrier Status Card (Internal execution trails & job IDs kept strictly in developer logs) */}
      {res.rfq_barrier && (
        <div className="rounded-card border border-sand bg-beige/60 px-3.5 py-2.5 text-[11px]">
          <div className="text-ink-muted">
            RFQ Status <strong>{res.rfq_barrier.rfq_batch_id}</strong>:{" "}
            {(res.rfq_barrier.received_vendor_ids || []).length}/{(res.rfq_barrier.expected_vendor_ids || []).length} vendor quotes ·{" "}
            <strong>{res.rfq_barrier.status}</strong>
          </div>
        </div>
      )}

      {/* Vendor Follow-Up Email Approval Cards (opened via Draft emails / Review them or immediately on follow-up intent) */}
      {liveDrafts.length > 0 && showDraftCards && (
        <div ref={draftsContainerRef} className="space-y-2.5 scroll-mt-6">
          {actionablePending.length > 1 && (
            <div className="flex items-center justify-between gap-2 rounded-card border border-sand bg-paper px-3.5 py-2.5 text-xs">
              <span className="font-medium text-navy">
                {actionablePending.length} follow-up emails ready
              </span>
              <button
                type="button"
                disabled={submittingBatch}
                onClick={() => void handleSendAll()}
                className="btn-primary px-3 py-1.5 text-xs cursor-pointer"
              >
                <Send className="h-3.5 w-3.5" />
                <span>{submittingBatch ? "Sending..." : "Send all"}</span>
              </button>
            </div>
          )}

          {liveDrafts.map((draft) => (
            <VendorApprovalCard
              key={draft.approval_id}
              draft={draft}
              onDecide={onApproveDrafts}
            />
          ))}
        </div>
      )}
    </motion.div>
  );
});
