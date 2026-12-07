"use client";

import React, { useEffect, useRef } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { AlertTriangle, CheckCircle2, Clock, Package, X } from "lucide-react";
import { FloorDetail } from "@/lib/chat-api";
import { StatusChip } from "@/components/ui-primitives";

function statusTone(plainStatus: string): "success" | "warning" | "risk" | "navy" | "neutral" {
  const s = plainStatus.toLowerCase();
  if (s === "built" || s === "installed" || s === "delivered") return "success";
  if (s === "delayed" || s === "not ordered yet") return "risk";
  if (s === "in progress" || s.includes("waiting")) return "warning";
  if (s === "on the way") return "navy";
  return "neutral";
}

export function FloorDetailModal({
  floor,
  loading,
  onClose,
  onSelectProduct,
}: {
  floor: FloorDetail | null;
  loading?: boolean;
  onClose: () => void;
  onSelectProduct: (code: string) => void;
}) {
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!floor && !loading) return;
    const prevFocus = document.activeElement as HTMLElement | null;
    window.setTimeout(() => closeBtnRef.current?.focus(), 20);

    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
        return;
      }
      if (e.key === "Tab" && dialogRef.current) {
        const focusables = dialogRef.current.querySelectorAll<HTMLElement>(
          'button, [href], input, textarea, select, [tabindex]:not([tabindex="-1"])'
        );
        if (focusables.length === 0) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      prevFocus?.focus?.();
    };
  }, [floor, loading, onClose]);

  const open = Boolean(floor || loading);

  return (
    <AnimatePresence>
      {open && (
        <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center p-0 sm:p-4">
          <motion.div
            key="floor-bg"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={onClose}
            className="fixed inset-0 bg-navy-deep/45 backdrop-blur-[2px]"
            aria-hidden="true"
          />
          <motion.div
            key="floor-dialog"
            ref={dialogRef}
            role="dialog"
            aria-modal="true"
            aria-label={floor ? floor.name : "Floor details"}
            data-testid="floor-detail-modal"
            initial={{ opacity: 0, y: 24 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 24 }}
            transition={{ duration: 0.2 }}
            className="relative z-10 flex max-h-[88vh] w-full sm:max-w-xl flex-col overflow-hidden rounded-t-2xl sm:rounded-card border border-sand bg-paper shadow-elevated"
          >
            {/* Header */}
            <div className="flex items-start justify-between gap-3 border-b border-sand bg-white px-5 py-4">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  {floor && (
                    <StatusChip label={floor.plain_status} tone={statusTone(floor.plain_status)} />
                  )}
                  {floor && (
                    <span className="font-mono text-xs text-ink-muted">{floor.floor_id}</span>
                  )}
                </div>
                <h2 className="mt-1.5 font-heading text-lg font-bold text-navy">
                  {floor ? floor.name : "Loading floor..."}
                </h2>
              </div>
              <button
                ref={closeBtnRef}
                type="button"
                onClick={onClose}
                aria-label="Close floor popup"
                className="flex h-8 w-8 shrink-0 items-center justify-center rounded-control border border-sand bg-paper text-ink-muted hover:border-navy/40 hover:text-navy cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Body */}
            <div className="flex-1 overflow-y-auto p-5 space-y-5 text-sm">
              {loading && !floor ? (
                <div className="space-y-3">
                  <div className="h-6 w-2/3 rounded bg-sand/60 animate-pulse" />
                  <div className="h-24 rounded bg-sand/40 animate-pulse" />
                </div>
              ) : floor ? (
                <>
                  {/* Completion Bar */}
                  <div className="rounded-control border border-sand bg-white p-4">
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-medium text-ink-muted">Floor completion</span>
                      <span className="font-heading text-base font-bold text-navy">
                        {Math.round(floor.pct_complete)}%
                      </span>
                    </div>
                    <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-sand">
                      <div
                        className={
                          floor.status === "BUILT"
                            ? "h-full rounded-full bg-navy"
                            : "h-full rounded-full bg-gold"
                        }
                        style={{ width: `${Math.min(100, Math.max(0, floor.pct_complete))}%` }}
                      />
                    </div>
                  </div>

                  {/* Done vs Remaining */}
                  <div className="grid gap-3 sm:grid-cols-2">
                    <div className="rounded-control border border-sand bg-white p-3.5">
                      <p className="flex items-center gap-1.5 text-xs font-semibold text-navy">
                        <CheckCircle2 className="h-3.5 w-3.5 text-status-success" />
                        <span>What is done</span>
                      </p>
                      {floor.work_done.length === 0 ? (
                        <p className="mt-2 text-xs text-ink-muted">No completed items yet.</p>
                      ) : (
                        <ul className="mt-2 space-y-1.5 text-xs text-ink leading-snug list-disc pl-4">
                          {floor.work_done.map((item, i) => (
                            <li key={i}>{item}</li>
                          ))}
                        </ul>
                      )}
                    </div>

                    <div className="rounded-control border border-sand bg-white p-3.5">
                      <p className="flex items-center gap-1.5 text-xs font-semibold text-navy">
                        <Clock className="h-3.5 w-3.5 text-gold-ink" />
                        <span>What is remaining</span>
                      </p>
                      {floor.work_remaining.length === 0 ? (
                        <p className="mt-2 text-xs text-status-success font-medium">
                          All core floor work is complete.
                        </p>
                      ) : (
                        <ul className="mt-2 space-y-1.5 text-xs text-ink leading-snug list-disc pl-4">
                          {floor.work_remaining.map((item, i) => (
                            <li key={i}>{item}</li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </div>

                  {/* Products Needed for This Floor */}
                  <div>
                    <p className="flex items-center gap-1.5 text-xs font-semibold text-navy mb-2">
                      <Package className="h-3.5 w-3.5 text-gold-ink" />
                      <span>Products for {floor.short_label} ({floor.products.length})</span>
                    </p>
                    <div className="space-y-2">
                      {floor.products.map((p) => (
                        <button
                          key={p.material_id}
                          type="button"
                          onClick={() => onSelectProduct(p.material_id)}
                          className="flex w-full items-center justify-between gap-3 rounded-control border border-sand bg-white px-3.5 py-2.5 text-left transition-colors hover:border-navy/40 hover:bg-beige/50 cursor-pointer"
                        >
                          <div className="min-w-0">
                            <p className="text-xs font-medium text-navy truncate">
                              {p.name}{" "}
                              <span className="font-mono text-[11px] text-ink-muted">
                                ({p.material_id})
                              </span>
                            </p>
                            <p className="mt-0.5 text-[11px] text-ink-muted">
                              {p.qty_needed} {p.unit} needed · {p.qty_installed} installed ·{" "}
                              {p.qty_on_site} on site
                            </p>
                          </div>
                          <StatusChip label={p.plain_status} tone={statusTone(p.plain_status)} />
                        </button>
                      ))}
                    </div>
                  </div>

                  {/* Delays Affecting This Floor */}
                  {floor.delays.length > 0 && (
                    <div>
                      <p className="flex items-center gap-1.5 text-xs font-semibold text-status-risk mb-2">
                        <AlertTriangle className="h-3.5 w-3.5" />
                        <span>Delays affecting {floor.short_label} ({floor.delays.length})</span>
                      </p>
                      <div className="space-y-2">
                        {floor.delays.map((d) => (
                          <div
                            key={d.delay_id}
                            className="rounded-control border border-status-risk/25 bg-status-risk-bg/45 p-3 text-xs"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <span className="font-semibold text-navy">
                                {d.material_name}{" "}
                                <span className="font-mono text-[11px] text-ink-muted">
                                  ({d.material_id})
                                </span>
                              </span>
                              <div className="flex items-center gap-1.5">
                                <StatusChip label={`${d.days_late} days late`} tone="risk" />
                                <span
                                  title={`${d.confidence_label} (${Math.round(d.confidence_score * 100)}%)`}
                                  className="text-[11px] text-ink-muted cursor-help"
                                >
                                  {d.confidence_label}
                                </span>
                              </div>
                            </div>
                            <p className="mt-1 text-ink">
                              <strong>{d.vendor_name}</strong>{" "}
                              <span className="font-mono text-[11px] text-ink-muted">
                                (vendor {d.vendor_id})
                              </span>{" "}
                              — {d.cause_detail}
                            </p>
                            {d.needs_human_review && (
                              <p className="mt-1 font-medium text-status-warning-ink">
                                Suspected cause · Needs human review
                              </p>
                            )}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </>
              ) : null}
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
}
