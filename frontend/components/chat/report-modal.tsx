"use client";

import React, { useEffect, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { AlertTriangle, CheckCircle2, Download, FileSpreadsheet, X } from "lucide-react";
import { ReportCardPayload, downloadReportFile } from "@/lib/chat-api";
import { BidLevelingComparisonCard } from "@/components/chat/bid-comparison-card";
import { cn, formatINR, formatIndianDate } from "@/lib/utils";
import { SourceChip, StatusChip, confidenceWord } from "@/components/ui-primitives";
import { SourceRef } from "@/lib/types";

function toSourceRef(c: any, idx: number): SourceRef {
  return {
    id: `${c.document}-${c.locator}-${idx}`,
    source_type: c.source_type || "json",
    document: c.document || "project.json",
    locator: c.locator || "",
    excerpt: c.excerpt || "",
    verified: c.verified !== false,
  };
}

export function ReportViewerModal({
  reportCard,
  onClose,
}: {
  reportCard: ReportCardPayload | null;
  onClose: () => void;
}) {
  const [downloadingFmt, setDownloadingFmt] = useState<"pdf" | "docx" | null>(null);
  const [downloadErr, setDownloadErr] = useState<string | null>(null);

  useEffect(() => {
    if (!reportCard) return;
    setDownloadErr(null);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [reportCard, onClose]);

  const handleDownload = async (fmt: "pdf" | "docx") => {
    if (!reportCard || downloadingFmt) return;
    const targetUrl = fmt === "pdf" ? reportCard.pdf_url : reportCard.docx_url;
    if (!targetUrl) return;
    setDownloadErr(null);
    setDownloadingFmt(fmt);
    try {
      const dlName = (fmt === "pdf" && reportCard.filename) ? reportCard.filename : `${reportCard.report_id}.${fmt}`;
      await downloadReportFile(targetUrl, dlName, reportCard.state_hash);
    } catch (err: any) {
      setDownloadErr(err?.message || `Could not download ${fmt.toUpperCase()} report.`);
    } finally {
      setDownloadingFmt(null);
    }
  };

  const r = reportCard?.report_json;

  return (
    <AnimatePresence>
      {reportCard && r && (
        <>
          <motion.div
            key="rpt-backdrop"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={onClose}
            className="fixed inset-0 z-40 bg-navy-deep/40 backdrop-blur-[2px]"
            aria-hidden="true"
          />

          <motion.aside
            key="rpt-modal"
            role="dialog"
            aria-modal="true"
            aria-label="Project procurement report viewer"
            initial={{ x: "100%" }}
            animate={{ x: 0 }}
            exit={{ x: "100%" }}
            transition={{ duration: 0.2, ease: [0.2, 0, 0, 1] }}
            className="fixed right-0 top-0 bottom-0 z-50 flex w-full max-w-[920px] flex-col border-l border-sand bg-beige shadow-elevated"
          >
            {/* Top Bar */}
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-sand bg-paper px-5 py-3.5">
              <div className="min-w-0">
                <p className="font-mono text-xs text-ink-muted">
                  {reportCard.report_id} · {reportCard.simulated_day_range}
                </p>
                <h2 className="truncate font-heading text-lg font-bold text-navy">
                  {reportCard.title || (r.bid_comparison
                    ? `Vendor Bid Comparison · ${r.bid_comparison.package_id}`
                    : r.meta?.project_name || "Project Alpha Procurement Report")}
                </h2>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={downloadingFmt !== null}
                  onClick={() => void handleDownload("pdf")}
                  className="btn-primary px-3.5 py-2 text-xs cursor-pointer"
                >
                  <Download className="h-3.5 w-3.5" />
                  <span>{downloadingFmt === "pdf" ? "Downloading PDF..." : "Download PDF"}</span>
                </button>
                {reportCard.docx_url && (
                  <button
                    type="button"
                    disabled={downloadingFmt !== null}
                    onClick={() => void handleDownload("docx")}
                    className="btn-secondary px-3.5 py-2 text-xs cursor-pointer"
                  >
                    <FileSpreadsheet className="h-3.5 w-3.5 text-navy" />
                    <span>{downloadingFmt === "docx" ? "Downloading DOCX..." : "Download DOCX"}</span>
                  </button>
                )}
                <button
                  type="button"
                  onClick={onClose}
                  aria-label="Close report viewer"
                  className="flex h-9 w-9 items-center justify-center rounded-control border border-sand bg-white text-ink-muted hover:border-navy/40 hover:text-navy cursor-pointer"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              {downloadErr && (
                <p className="w-full text-[11px] text-status-risk">{downloadErr}</p>
              )}
            </div>

            {/* Paper Document Body */}
            <div className="flex-1 overflow-y-auto p-4 sm:p-6">
              <article className="mx-auto max-w-[820px] overflow-hidden rounded-card border border-sand bg-white shadow-card">
                {/* Navy Title Block + Thin Gold Rule */}
                <div className="bg-navy px-6 py-7 text-beige sm:px-8">
                  <div className="flex flex-wrap items-start justify-between gap-4">
                    <div>
                      <p className="text-xs font-medium text-gold">
                        Prepared by Amber Computer · {formatIndianDate(r.meta?.report_date)} · INR (excl. GST)
                      </p>
                      <h1 className="mt-1.5 font-heading text-2xl sm:text-3xl font-bold tracking-tight text-white">
                        {r.bid_comparison
                          ? `Vendor Bid Comparison & Cost Leveling (${r.bid_comparison.package_id})`
                          : r.meta?.project_name}
                      </h1>
                      <p className="mt-1 text-xs text-beige/75">
                        {reportCard.scope_confirmation}
                      </p>
                    </div>
                    <StatusChip
                      label={reportCard.verdict}
                      tone={
                        reportCard.verdict === "DELAYED"
                          ? "risk"
                          : reportCard.verdict === "AT RISK"
                          ? "warning"
                          : "success"
                      }
                    />
                  </div>
                  <div className="mt-5 h-[2px] w-full bg-gradient-to-r from-gold via-gold/40 to-transparent" />
                </div>

                {/* Verdict Banner */}
                <div
                  className={cn(
                    "flex flex-wrap items-center justify-between gap-3 border-b border-sand px-6 py-3.5 sm:px-8 text-sm",
                    reportCard.verdict === "DELAYED"
                      ? "bg-status-risk-bg text-status-risk"
                      : reportCard.verdict === "AT RISK"
                      ? "bg-status-warning-bg text-status-warning-ink"
                      : "bg-status-success-bg text-status-success"
                  )}
                >
                  <div className="flex items-start gap-2.5">
                    {reportCard.verdict === "ON TRACK" ? (
                      <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
                    ) : (
                      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                    )}
                    <div>
                      <p className="font-semibold">
                        Will it finish on time? {reportCard.will_finish_on_time}
                      </p>
                      <p className="text-xs opacity-90">
                        Forecast finish: <span className="font-mono">{formatIndianDate(reportCard.forecast_finish_range)}</span> · Contract:{" "}
                        <span className="font-mono">{formatIndianDate(reportCard.contract_finish_date)}</span>
                      </p>
                    </div>
                  </div>
                </div>

                <div className="p-6 sm:p-8 space-y-8 text-sm">
                  {/* KPIs */}
                  <div
                    className={cn(
                      "grid gap-3",
                      reportCard.kpis.length === 4
                        ? "sm:grid-cols-2"
                        : "sm:grid-cols-2 lg:grid-cols-5"
                    )}
                  >
                    {reportCard.kpis.map((k) => (
                      <div
                        key={k.label}
                        className="min-w-0 rounded-control border border-sand bg-paper p-3.5"
                      >
                        <span className="block text-[11px] font-medium text-ink-muted">
                          {k.label}
                        </span>
                        <strong className="mt-1 block font-heading text-base sm:text-lg font-bold text-navy leading-snug break-words">
                          {k.value}
                        </strong>
                        {k.delta && (
                          <span className="block text-[11px] text-ink-muted mt-0.5">{k.delta}</span>
                        )}
                      </div>
                    ))}
                  </div>

                  {/* Bid Leveling Matrix (for Bid Comparison Reports) */}
                  {r.bid_comparison && (
                    <section>
                      <PaperHeading title="Leveled Bid Comparison & Exclusions Matrix" />
                      <BidLevelingComparisonCard comparison={r.bid_comparison} />
                    </section>
                  )}

                  {/* Daily Project Progress Preview Section */}
                  {r.executive_summary && (
                    <section className="space-y-3">
                      <PaperHeading title={`Daily Executive Summary (${formatIndianDate(reportCard.report_date)})`} />
                      <p className="text-ink leading-relaxed">{r.executive_summary}</p>
                      {Array.isArray(r.planned_vs_actual) && r.planned_vs_actual.length > 0 && (
                        <div className="overflow-x-auto rounded-control border border-sand">
                          <table className="w-full border-collapse text-left text-xs">
                            <thead>
                              <tr className="border-b border-sand bg-beige/75 text-navy">
                                <th className="px-3 py-2 font-semibold">Task</th>
                                <th className="px-3 py-2 font-semibold">Plan / Actual</th>
                                <th className="px-3 py-2 font-semibold">Status</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-sand/70">
                              {r.planned_vs_actual.map((w: any) => (
                                <tr key={w.log_id} className="even:bg-paper">
                                  <td className="px-3 py-2 font-medium text-navy">{w.task_id}: {w.task_name}</td>
                                  <td className="px-3 py-2 font-mono">{w.planned_qty} / {w.actual_qty} {w.unit}</td>
                                  <td className="px-3 py-2">{String(w.completion_status).replace(/_/g, " ")}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      )}
                    </section>
                  )}

                  {/* Executive Narrative */}
                  {r.cover?.executive_summary_narrative && (
                    <section>
                      <PaperHeading title="Executive summary" />
                      <p className="mt-2.5 text-ink leading-relaxed">
                        {r.cover.executive_summary_narrative}
                      </p>
                    </section>
                  )}

                  {/* Work Completed */}
                  {r.work_completed && (
                    <section>
                      <PaperHeading title="Work completed" />
                      <p className="mt-2 text-xs text-ink-muted">
                        Actual <strong className="text-navy font-mono">{r.work_completed.overall_actual_pct}%</strong> vs. planned{" "}
                        <strong className="text-navy font-mono">{r.work_completed.overall_planned_pct}%</strong> — {r.work_completed.calculation_method}
                      </p>
                      <div className="mt-3 overflow-x-auto rounded-control border border-sand">
                        <table className="w-full border-collapse text-left text-xs">
                          <thead>
                            <tr className="border-b border-sand bg-beige/75 text-navy">
                              <th className="px-3 py-2 font-semibold">Package</th>
                              <th className="px-3 py-2 font-semibold text-right">Planned</th>
                              <th className="px-3 py-2 font-semibold text-right">Actual</th>
                              <th className="px-3 py-2 font-semibold">Status</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-sand/70">
                            {(r.work_completed.packages || []).slice(0, 8).map((p: any) => (
                              <tr key={p.package_id} className="even:bg-paper">
                                <td className="px-3 py-2 font-medium text-navy">{p.package_name}</td>
                                <td className="px-3 py-2 text-right font-mono">{p.planned_pct}%</td>
                                <td className="px-3 py-2 text-right font-mono font-semibold">{p.actual_pct}%</td>
                                <td className="px-3 py-2">
                                  <StatusChip
                                    label={String(p.status).replace("_", " ")}
                                    tone={p.status === "AT_RISK" ? "risk" : p.status === "SLIGHT_LAG" ? "warning" : "success"}
                                  />
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </section>
                  )}

                  {/* Delay Causes */}
                  {r.delay_analysis && (
                    <section>
                      <PaperHeading title="What is delaying the project and why" />
                      <div className="mt-3 space-y-2.5">
                        {(r.delay_analysis.known_causes || []).map((d: any) => (
                          <div key={d.delay_id} className="rounded-control border border-sand bg-paper p-3.5">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="font-medium text-navy">
                                <span className="font-mono text-xs text-ink-muted mr-1.5">{d.delay_id}</span>
                                {d.material_or_equipment}
                              </span>
                              <div className="flex items-center gap-1.5">
                                <StatusChip label={`${d.days_late} days late`} tone="risk" />
                                <span
                                  title={`${confidenceWord(d.confidence)} (${Math.round(d.confidence * 100)}%)`}
                                  className="text-xs text-ink-muted cursor-help"
                                >
                                  {confidenceWord(d.confidence)}
                                </span>
                              </div>
                            </div>
                            <p className="mt-1 text-xs text-ink-muted">{d.root_cause_detail}</p>
                            <div className="mt-2 flex flex-wrap gap-1.5">
                              {(d.citations || []).slice(0, 2).map((c: any, idx: number) => (
                                <SourceChip key={idx} citation={toSourceRef(c, idx)} compact />
                              ))}
                            </div>
                          </div>
                        ))}

                        {(r.delay_analysis.suspected_causes || []).map((d: any) => (
                          <div
                            key={d.delay_id}
                            className="rounded-control border border-status-warning/35 bg-status-warning-bg/50 p-3.5"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="font-medium text-navy">{d.material_or_equipment}</span>
                              <StatusChip label={`Needs human review · ${Math.round(d.confidence * 100)}%`} tone="warning" />
                            </div>
                            <p className="mt-1 text-xs text-ink-muted">{d.root_cause_detail}</p>
                          </div>
                        ))}
                      </div>
                    </section>
                  )}

                  {/* Cost & Budget (Full Indian Grouping in Report Body, excl. GST) */}
                  {r.cost_and_budget && (
                    <section>
                      <PaperHeading title="Cost and budget (INR, excl. GST)" />
                      <div className="mt-3 grid gap-2.5 sm:grid-cols-3 text-xs">
                        <div className="rounded-control border border-sand bg-paper p-3">
                          <span className="text-ink-muted">Committed (POs issued)</span>
                          <strong className="mt-0.5 block font-mono text-base text-navy">
                            {formatINR(r.cost_and_budget.committed_inr)}
                          </strong>
                        </div>
                        <div className="rounded-control border border-sand bg-paper p-3">
                          <span className="text-ink-muted">Spent to date (Paid)</span>
                          <strong className="mt-0.5 block font-mono text-base text-status-success">
                            {formatINR(r.cost_and_budget.spent_to_date_inr)}
                          </strong>
                        </div>
                        <div className="rounded-control border border-sand bg-paper p-3">
                          <span className="text-ink-muted">Cost of delay</span>
                          <strong className="mt-0.5 block text-xs text-status-risk">
                            {r.cost_and_budget.cost_of_delay?.display_text || "Data not available"}
                          </strong>
                        </div>
                      </div>
                    </section>
                  )}

                  {/* Vendors & Prior Purchase History */}
                  {r.vendors?.directory && (
                    <section>
                      <PaperHeading title="Vendors and past purchase history" />
                      <div className="mt-3 overflow-x-auto rounded-control border border-sand">
                        <table className="w-full border-collapse text-left text-xs">
                          <thead>
                            <tr className="border-b border-sand bg-beige/75 text-navy">
                              <th className="px-3 py-2 font-semibold">Vendor</th>
                              <th className="px-3 py-2 font-semibold text-right">PO value (excl. GST)</th>
                              <th className="px-3 py-2 font-semibold text-right">On-time</th>
                              <th className="px-3 py-2 font-semibold">Past purchase history</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-sand/70">
                            {r.vendors.directory.map((v: any) => (
                              <tr key={v.vendor_id} className="even:bg-paper">
                                <td className="px-3 py-2">
                                  <span className="font-medium text-navy">{v.vendor_name}</span>
                                  <span className="block font-mono text-[11px] text-ink-muted">
                                    {v.vendor_id}
                                  </span>
                                </td>
                                <td className="px-3 py-2 text-right font-mono">
                                  {formatINR(v.total_po_value_inr)}
                                </td>
                                <td className="px-3 py-2 text-right font-mono">
                                  {v.on_time_display}
                                </td>
                                <td className="px-3 py-2 text-ink-muted">{v.prior_history_note}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </section>
                  )}

                  {/* Data Gaps & Limitations */}
                  {r.agent_trail?.limitations && (
                    <section>
                      <PaperHeading title="Data limitations" />
                      <ul className="mt-2.5 list-disc pl-5 space-y-1 text-xs text-ink-muted">
                        {r.agent_trail.limitations.map((lim: string) => (
                          <li key={lim}>{lim}</li>
                        ))}
                      </ul>
                    </section>
                  )}
                </div>
              </article>
            </div>
          </motion.aside>
        </>
      )}
    </AnimatePresence>
  );
}

function PaperHeading({ title }: { title: string }) {
  return (
    <div className="border-b border-sand pb-1.5">
      <div className="h-[2px] w-7 bg-gold mb-1.5" aria-hidden="true" />
      <h3 className="font-heading text-lg font-bold text-navy">{title}</h3>
    </div>
  );
}
