"use client";

import React, { useEffect } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  FileText,
  Mail,
  Paperclip,
  Table2,
  X,
} from "lucide-react";
import { useApp } from "@/lib/app-context";
import { cn, formatIndianDate } from "@/lib/utils";

export function SourceViewerDrawer() {
  const {
    sourceDrawerOpen,
    activeCitation,
    activeSourceDoc,
    closeSourceViewer,
    stepCitation,
    allCitations,
  } = useApp();

  useEffect(() => {
    if (!sourceDrawerOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        closeSourceViewer();
      } else if (e.key === "[" || (e.key === "ArrowLeft" && e.altKey)) {
        e.preventDefault();
        stepCitation(-1);
      } else if (e.key === "]" || (e.key === "ArrowRight" && e.altKey)) {
        e.preventDefault();
        stepCitation(1);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [sourceDrawerOpen, closeSourceViewer, stepCitation]);

  const currentIdx = activeCitation
    ? allCitations.findIndex(
        (c) => c.document === activeCitation.document && c.locator === activeCitation.locator
      )
    : -1;

  return (
    <AnimatePresence>
      {sourceDrawerOpen && activeCitation && (
        <>
          {/* Soft Navy Backdrop */}
          <motion.div
            key="src-backdrop"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.18 }}
            onClick={closeSourceViewer}
            className="fixed inset-0 z-40 bg-navy-deep/35 backdrop-blur-[2px] no-print"
            aria-hidden="true"
          />

          {/* Calm Architectural Paper Slide-Over */}
          <motion.aside
            key="src-drawer"
            role="dialog"
            aria-modal="true"
            aria-label="Verified Source Viewer"
            initial={{ x: "100%" }}
            animate={{ x: 0 }}
            exit={{ x: "100%" }}
            transition={{ duration: 0.2, ease: [0.2, 0, 0, 1] }}
            className="fixed right-0 top-0 bottom-0 z-50 flex w-full max-w-[660px] flex-col border-l border-sand bg-beige shadow-elevated no-print"
          >
            {/* Header */}
            <div className="flex items-start justify-between gap-3 border-b border-sand bg-paper px-6 py-4">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="font-medium text-ink-muted">Source verification</span>
                  <span className="text-sand-strong">·</span>
                  <span className="inline-flex items-center gap-1 font-medium text-status-success">
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Verified against project files
                  </span>
                </div>
                <p className="mt-1.5 flex flex-wrap items-center gap-2 font-mono text-sm font-medium text-navy">
                  <span className="truncate">{activeCitation.document}</span>
                  <span className="rounded-full border border-sand bg-beige px-2.5 py-0.5 text-xs text-ink">
                    {activeCitation.locator}
                  </span>
                </p>
              </div>
              <button
                type="button"
                onClick={closeSourceViewer}
                aria-label="Close source viewer"
                className="flex h-9 w-9 shrink-0 items-center justify-center rounded-control border border-sand bg-white text-ink-muted transition-colors hover:border-navy/40 hover:text-navy cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Citation Stepper */}
            <div className="flex items-center justify-between border-b border-sand bg-beige-subtle/60 px-6 py-2.5 text-xs">
              <div className="flex items-center gap-2 text-ink-muted">
                <span className="font-medium text-navy">
                  Citation {currentIdx >= 0 ? currentIdx + 1 : 1} of {allCitations.length}
                </span>
                <span className="hidden sm:inline">· Press [ or ] to step through</span>
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => stepCitation(-1)}
                  className="inline-flex items-center gap-1 rounded-control border border-sand bg-white px-2.5 py-1 text-xs font-medium text-navy transition-colors hover:border-navy/40 cursor-pointer"
                >
                  <ChevronLeft className="h-3.5 w-3.5" /> Prev
                </button>
                <button
                  type="button"
                  onClick={() => stepCitation(1)}
                  className="inline-flex items-center gap-1 rounded-control border border-sand bg-white px-2.5 py-1 text-xs font-medium text-navy transition-colors hover:border-navy/40 cursor-pointer"
                >
                  Next <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>

            {/* Document Sheet */}
            <div className="flex-1 overflow-y-auto p-6">
              {activeSourceDoc ? (
                <div className="overflow-hidden rounded-card border border-sand bg-white shadow-soft">
                  {/* Document Header */}
                  <div className="flex items-center justify-between gap-3 border-b border-sand bg-paper px-5 py-3.5">
                    <div className="flex items-center gap-2.5 min-w-0">
                      {activeSourceDoc.source_type === "email" ? (
                        <Mail className="h-4 w-4 shrink-0 text-gold-ink" />
                      ) : activeSourceDoc.source_type === "csv" ||
                        activeSourceDoc.source_type === "schedule" ? (
                        <Table2 className="h-4 w-4 shrink-0 text-gold-ink" />
                      ) : (
                        <FileText className="h-4 w-4 shrink-0 text-gold-ink" />
                      )}
                      <h3 className="truncate font-heading text-base font-bold text-navy">
                        {activeSourceDoc.title}
                      </h3>
                    </div>
                    <span className="shrink-0 font-mono text-xs text-ink-muted">
                      {activeSourceDoc.page
                        ? `Page ${activeSourceDoc.page} of ${activeSourceDoc.total_pages || activeSourceDoc.page}`
                        : activeSourceDoc.locator}
                    </span>
                  </div>

                  {/* PDF Lines */}
                  {activeSourceDoc.pdf_lines && (
                    <div className="divide-y divide-sand/60 text-sm">
                      {activeSourceDoc.pdf_lines.map((ln) => (
                        <div
                          key={ln.lineNo}
                          className={cn(
                            "flex gap-3 px-4 py-2.5 leading-relaxed",
                            ln.highlight
                              ? "bg-status-warning-bg border-l-[3px] border-l-gold font-medium text-navy"
                              : "text-ink"
                          )}
                        >
                          <span className="w-6 shrink-0 select-none text-right font-mono text-xs text-ink-muted">
                            {String(ln.lineNo).padStart(2, "0")}
                          </span>
                          <span className="break-words">{ln.text}</span>
                        </div>
                      ))}
                    </div>
                  )}

                  {/* CSV / Schedule Table */}
                  {activeSourceDoc.csv_headers && activeSourceDoc.csv_rows && (
                    <div className="overflow-x-auto">
                      <table className="w-full border-collapse text-left text-xs">
                        <thead>
                          <tr className="border-b border-sand bg-beige/70 text-navy">
                            {activeSourceDoc.csv_headers.map((h) => (
                              <th key={h} className="px-3.5 py-2.5 font-semibold whitespace-nowrap">
                                {h}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-sand/70">
                          {activeSourceDoc.csv_rows.map((r) => (
                            <tr
                              key={r.rowNum}
                              className={cn(
                                r.highlight
                                  ? "bg-status-warning-bg font-medium text-navy"
                                  : "text-ink even:bg-paper"
                              )}
                            >
                              {r.cells.map((c, idx) => (
                                <td
                                  key={idx}
                                  className={cn(
                                    "px-3.5 py-2.5 whitespace-nowrap",
                                    idx === 0 && "font-mono"
                                  )}
                                >
                                  {c}
                                </td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}

                  {/* Email View */}
                  {activeSourceDoc.email && (
                    <div className="p-5 space-y-4">
                      <div className="rounded-control border border-sand bg-paper p-4 text-xs space-y-1.5">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="font-mono font-semibold text-navy">
                            {activeSourceDoc.email.email_id}
                          </span>
                          <span className="text-ink-muted">
                            {formatIndianDate(activeSourceDoc.email.date)}
                          </span>
                        </div>
                        <div className="text-ink">
                          <span className="text-ink-muted">From:</span> {activeSourceDoc.email.from}
                        </div>
                        <div className="text-ink">
                          <span className="text-ink-muted">To:</span> {activeSourceDoc.email.to}
                        </div>
                        <div className="text-navy font-medium">
                          <span className="font-normal text-ink-muted">Subject:</span>{" "}
                          {activeSourceDoc.email.subject}
                        </div>
                        {activeSourceDoc.email.attachments.length > 0 && (
                          <div className="flex items-center gap-1.5 pt-1 font-mono text-gold-ink">
                            <Paperclip className="h-3.5 w-3.5" />
                            <span>{activeSourceDoc.email.attachments.join(", ")}</span>
                          </div>
                        )}
                      </div>

                      <div className="space-y-2.5 text-sm leading-relaxed">
                        {activeSourceDoc.email.body_lines.map((bl, idx) => (
                          <p
                            key={idx}
                            className={cn(
                              "rounded-control px-3.5 py-2.5",
                              bl.highlight
                                ? "bg-status-warning-bg border-l-[3px] border-l-gold font-medium text-navy"
                                : "text-ink"
                            )}
                          >
                            {bl.text}
                          </p>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              ) : (
                <div className="rounded-card border border-sand bg-paper p-8 text-center text-sm text-ink-muted">
                  Loading verified source document...
                </div>
              )}

              {/* Reverse Citation Index */}
              <div className="mt-5 rounded-card border border-sand bg-paper p-4">
                <p className="text-xs font-medium text-ink-muted">
                  Cited by findings and reports
                </p>
                <div className="mt-2.5 flex flex-wrap gap-2">
                  {(activeSourceDoc?.cited_by || activeCitation.citedBy || ["Active finding"]).map(
                    (ref) => (
                      <span
                        key={ref}
                        className="rounded-full border border-sand bg-white px-3 py-1 text-xs font-medium text-navy"
                      >
                        {ref}
                      </span>
                    )
                  )}
                </div>
              </div>
            </div>
          </motion.aside>
        </>
      )}
    </AnimatePresence>
  );
}
