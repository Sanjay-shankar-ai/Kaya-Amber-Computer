"use client";

import React, { useEffect, useRef } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { AlertTriangle, MessageSquarePlus, Truck, X } from "lucide-react";
import { ProductDetail } from "@/lib/chat-api";
import { formatINR, formatIndianDate } from "@/lib/utils";
import { StatusChip } from "@/components/ui-primitives";

function productTone(plainStatus: string): "success" | "warning" | "risk" | "navy" | "neutral" {
  const s = plainStatus.toLowerCase();
  if (s === "installed" || s === "delivered") return "success";
  if (s === "delayed" || s === "not ordered yet") return "risk";
  if (s.includes("waiting")) return "warning";
  if (s === "on the way") return "navy";
  return "neutral";
}

export function ProductDetailModal({
  product,
  loading,
  onClose,
  onAskAmber,
}: {
  product: ProductDetail | null;
  loading?: boolean;
  onClose: () => void;
  onAskAmber: (question: string) => void;
}) {
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (!product && !loading) return;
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
  }, [product, loading, onClose]);

  const open = Boolean(product || loading);

  return (
    <AnimatePresence>
      {open && (
        <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center p-0 sm:p-4">
          <motion.div
            key="prod-bg"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            onClick={onClose}
            className="fixed inset-0 bg-navy-deep/45 backdrop-blur-[2px]"
            aria-hidden="true"
          />
          <motion.div
            key="prod-dialog"
            ref={dialogRef}
            role="dialog"
            aria-modal="true"
            aria-label={product ? `${product.name} (${product.material_id})` : "Product details"}
            data-testid="product-detail-modal"
            initial={{ opacity: 0, y: 24 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 24 }}
            transition={{ duration: 0.2 }}
            className="relative z-10 flex max-h-[88vh] w-full sm:max-w-lg flex-col overflow-hidden rounded-t-2xl sm:rounded-card border border-sand bg-paper shadow-elevated"
          >
            {/* Header */}
            <div className="flex items-start justify-between gap-3 border-b border-sand bg-white px-5 py-4">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  {product && (
                    <StatusChip
                      label={product.plain_status}
                      tone={productTone(product.plain_status)}
                    />
                  )}
                  {product && (
                    <span className="font-mono text-xs text-ink-muted">
                      {product.material_id}
                    </span>
                  )}
                  {product && product.floor_labels.length > 0 && (
                    <span className="rounded-full bg-beige px-2 py-0.5 text-[11px] font-medium text-navy">
                      {product.floor_labels.join(", ")}
                    </span>
                  )}
                </div>
                <h2 className="mt-1.5 font-heading text-lg font-bold text-navy">
                  {product ? product.name : "Loading product..."}
                </h2>
              </div>
              <button
                ref={closeBtnRef}
                type="button"
                onClick={onClose}
                aria-label="Close product popup"
                className="flex h-8 w-8 shrink-0 items-center justify-center rounded-control border border-sand bg-paper text-ink-muted hover:border-navy/40 hover:text-navy cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Body */}
            <div className="flex-1 overflow-y-auto p-5 space-y-4 text-sm">
              {loading && !product ? (
                <div className="space-y-3">
                  <div className="h-20 rounded bg-sand/50 animate-pulse" />
                  <div className="h-24 rounded bg-sand/40 animate-pulse" />
                </div>
              ) : product ? (
                <>
                  {/* Reconciled Quantity Breakdown */}
                  <div className="rounded-control border border-sand bg-white p-4">
                    <div className="flex items-center justify-between text-xs mb-3">
                      <span className="font-semibold text-navy">Quantity breakdown</span>
                      <span className="font-mono text-ink-muted">
                        Total needed: {product.qty_needed} {product.unit}
                      </span>
                    </div>

                    <div className="grid grid-cols-3 sm:grid-cols-5 gap-2 text-center">
                      {[
                        { label: "Used", val: product.qty_installed, color: "text-navy" },
                        { label: "On site", val: product.qty_on_site, color: "text-status-success" },
                        { label: "On the way", val: product.qty_in_transit, color: "text-navy" },
                        { label: "Ordered", val: product.qty_ordered, color: "text-gold-ink" },
                        {
                          label: "Still to buy",
                          val: product.qty_to_buy,
                          color: product.qty_to_buy > 0 ? "text-status-risk" : "text-ink-muted",
                        },
                      ].map((q) => (
                        <div
                          key={q.label}
                          className="rounded-control border border-sand bg-paper px-2 py-2"
                        >
                          <span className="block text-[10px] text-ink-muted">{q.label}</span>
                          <strong className={`block font-heading text-base font-bold ${q.color}`}>
                            {q.val}
                          </strong>
                          <span className="block text-[10px] text-ink-muted">{product.unit}</span>
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* Vendor, Delivery Range & Cost */}
                  <div className="rounded-control border border-sand bg-white p-4 space-y-2.5 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-ink-muted">Vendor</span>
                      <span className="font-medium text-navy text-right">
                        {product.vendor_name}{" "}
                        <span className="font-mono text-[11px] text-ink-muted">
                          (vendor {product.vendor_id})
                        </span>
                      </span>
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-ink-muted">Expected delivery</span>
                      <span className="font-mono text-navy text-right">
                        {product.expected_delivery_range}
                      </span>
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-ink-muted">Required on site</span>
                      <span className="font-mono text-ink text-right">
                        {formatIndianDate(product.required_on_site_date)}
                      </span>
                    </div>
                    {product.latest_safe_order_date && (
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-ink-muted">Latest safe order date</span>
                        <span className="font-mono font-semibold text-status-risk text-right">
                          {formatIndianDate(product.latest_safe_order_date)}
                        </span>
                      </div>
                    )}
                    <div className="flex items-center justify-between gap-2 border-t border-sand pt-2.5">
                      <span className="text-ink-muted">Total cost (excl. GST)</span>
                      <strong className="font-heading text-base font-bold text-navy">
                        {formatINR(product.total_cost_inr)}
                      </strong>
                    </div>
                  </div>

                  {/* Delay or Replan Note */}
                  {product.delay_note && (
                    <div className="flex items-start gap-2.5 rounded-control border border-status-risk/25 bg-status-risk-bg/50 p-3.5 text-xs text-ink">
                      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-status-risk" />
                      <div>
                        <p className="font-semibold text-status-risk">Delay note</p>
                        <p className="mt-0.5 leading-snug">{product.delay_note}</p>
                        {product.needs_human_review && (
                          <p className="mt-1 font-medium text-status-warning-ink">
                            Needs human review
                          </p>
                        )}
                      </div>
                    </div>
                  )}

                  {product.replan_note && (
                    <div className="flex items-start gap-2.5 rounded-control border border-gold/50 bg-status-warning-bg/40 p-3.5 text-xs text-ink">
                      <Truck className="mt-0.5 h-4 w-4 shrink-0 text-gold-ink" />
                      <div>
                        <p className="font-semibold text-navy">Latest vendor update</p>
                        <p className="mt-0.5 leading-snug">{product.replan_note}</p>
                      </div>
                    </div>
                  )}
                </>
              ) : null}
            </div>

            {/* Footer CTA: Ask Amber About This */}
            {product && (
              <div className="flex items-center justify-between gap-3 border-t border-sand bg-white px-5 py-3.5">
                <span
                  title={`${product.confidence_label} (${Math.round(product.confidence_score * 100)}%)`}
                  className="text-xs text-ink-muted cursor-help"
                >
                  {product.confidence_label}
                </span>
                <button
                  type="button"
                  onClick={() => {
                    const q = product.suggested_question;
                    onClose();
                    onAskAmber(q);
                  }}
                  className="btn-primary px-4 py-2 text-xs cursor-pointer"
                >
                  <MessageSquarePlus className="h-3.5 w-3.5 text-gold" />
                  <span>Ask Amber about this</span>
                </button>
              </div>
            )}
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
}
