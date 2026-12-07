"use client";

import React, { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  PackageCheck,
  Send,
  ShieldCheck,
  ShoppingCart,
} from "lucide-react";
import { formatINR, formatIndianDate } from "@/lib/utils";

export interface SourcingCardActionTarget {
  vendor_id: string;
  sku_id: string;
  material_id: string;
  quantity?: number;
  max_budget_inr?: number | null;
  required_delivery_date?: string | null;
}

export function SourcingRecommendationCards({
  sourcingResult,
  onPrepareRfq,
  onPreparePo,
}: {
  sourcingResult: Record<string, any>;
  onPrepareRfq?: (target: SourcingCardActionTarget) => Promise<void> | void;
  onPreparePo?: (target: SourcingCardActionTarget) => Promise<void> | void;
}) {
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const options: any[] = Array.isArray(sourcingResult.options) ? sourcingResult.options : [];
  const excluded: any[] = Array.isArray(sourcingResult.excluded_candidates)
    ? sourcingResult.excluded_candidates
    : [];
  const remediations: string[] = Array.isArray(sourcingResult.remediation_suggestions)
    ? sourcingResult.remediation_suggestions
    : [];
  const req = sourcingResult.requirement || {};

  const handleAction = async (
    kind: "rfq" | "po",
    cand: any,
    fn?: (t: SourcingCardActionTarget) => Promise<void> | void
  ) => {
    if (!fn || busyKey) return;
    const key = `${kind}-${cand.sku_id}`;
    setErrMsg(null);
    setBusyKey(key);
    try {
      await fn({
        vendor_id: cand.vendor_id,
        sku_id: cand.sku_id,
        material_id: cand.material_id,
        quantity: req.quantity ?? undefined,
        max_budget_inr: req.max_budget_inr ?? null,
        required_delivery_date: req.required_delivery_date ?? null,
      });
    } catch (err: any) {
      setErrMsg(err?.message || `Could not prepare ${kind.toUpperCase()} for ${cand.vendor_name}.`);
    } finally {
      setBusyKey(null);
    }
  };

  const gridCols =
    options.length >= 3
      ? "grid-cols-1 md:grid-cols-2 xl:grid-cols-3"
      : options.length === 2
      ? "grid-cols-1 md:grid-cols-2"
      : "grid-cols-1";

  return (
    <div data-testid="chat-sourcing-cards" className="space-y-3">
      {errMsg && (
        <div className="rounded-control border border-status-risk/40 bg-status-risk-bg px-3 py-2 text-xs text-status-risk">
          {errMsg}
        </div>
      )}

      {options.length > 0 ? (
        <div className={`grid gap-3 ${gridCols}`}>
          {options.map((opt: any) => {
            const c = opt.candidate || {};
            const specMatch = c.spec_match || {};
            const cost = c.cost || {};
            const deliv = c.delivery || {};
            const unverified: string[] = Array.isArray(specMatch.unverified_specs)
              ? specMatch.unverified_specs
              : [];
            const specLabel =
              specMatch.classification_label ||
              (specMatch.classification === "EXACT_MATCH"
                ? "Exact match"
                : specMatch.classification === "ALTERNATIVE_PRODUCT"
                ? "Compatible alternative"
                : "Compatible match");
            const isConfirmedQuote = cost.price_certainty === "CONFIRMED_QUOTATION";

            return (
              <div
                key={c.sku_id}
                data-testid={`vendor-card-${c.sku_id}`}
                className="rounded-card border border-sand bg-paper p-4 flex flex-col justify-between space-y-3 shadow-soft"
              >
                <div className="space-y-2">
                  <div className="flex items-start justify-between gap-2">
                    <span className="rounded bg-navy px-2 py-0.5 text-[10.5px] font-bold text-white leading-snug">
                      {opt.title}
                    </span>
                    <span className="font-mono text-xs font-bold text-gold-ink shrink-0">
                      {c.weighted_score}/100
                    </span>
                  </div>

                  <div>
                    <div className="font-heading text-sm font-bold text-navy leading-snug">
                      {c.vendor_name}
                    </div>
                    <div className="text-[11.5px] text-ink-muted">
                      {c.product_name} (<span className="font-mono">{c.sku_id}</span>)
                    </div>
                  </div>

                  <div className="grid grid-cols-2 gap-1.5 pt-1 text-[11.5px] border-t border-sand/70">
                    <div>
                      <span className="block text-[10.5px] text-ink-muted">Total Landed Cost</span>
                      <strong className="text-navy font-mono">
                        {formatINR(cost.total_landed_cost_inr)}
                      </strong>
                      <span className="block text-[10px] text-ink-muted">
                        {isConfirmedQuote ? "Confirmed quote" : "Estimated catalog"}
                      </span>
                    </div>
                    <div>
                      <span className="block text-[10.5px] text-ink-muted">Estimated Arrival</span>
                      <strong className="text-navy font-mono">
                        {formatIndianDate(deliv.estimated_delivery_date)}
                      </strong>
                      <span className="block text-[10px] text-ink-muted">
                        {deliv.delivery_confidence === "CONFIRMED_COMMITMENT"
                          ? "Supplier confirmed"
                          : "Estimated schedule"}
                      </span>
                    </div>
                    <div>
                      <span className="block text-[10.5px] text-ink-muted">Specification Match</span>
                      <strong className="text-navy">{specLabel}</strong>
                    </div>
                    <div>
                      <span className="block text-[10.5px] text-ink-muted">On-Time History</span>
                      <strong className="text-navy">{c.on_time_delivery_pct}%</strong>
                    </div>
                  </div>

                  {unverified.length > 0 && (
                    <div className="rounded border border-status-warning/35 bg-status-warning-bg/50 px-2 py-1 text-[10.5px] text-status-warning-ink">
                      Needs confirmation: {unverified.join(", ")}
                    </div>
                  )}

                  <p className="text-[11px] text-ink-muted leading-relaxed pt-0.5">{opt.rationale}</p>
                </div>

                <div className="flex gap-2 pt-2.5 border-t border-sand">
                  <button
                    type="button"
                    disabled={busyKey !== null || !onPrepareRfq}
                    onClick={() => void handleAction("rfq", c, onPrepareRfq)}
                    data-testid={`send-rfq-btn-${c.sku_id}`}
                    className="flex-1 inline-flex items-center justify-center gap-1 rounded-control border border-navy bg-white px-2.5 py-1.5 text-[11.5px] font-semibold text-navy hover:bg-beige disabled:opacity-50 cursor-pointer"
                  >
                    <Send className="h-3 w-3" />
                    <span>{busyKey === `rfq-${c.sku_id}` ? "Preparing..." : "Send RFQ"}</span>
                  </button>
                  <button
                    type="button"
                    disabled={busyKey !== null || !onPreparePo}
                    onClick={() => void handleAction("po", c, onPreparePo)}
                    data-testid={`approve-po-btn-${c.sku_id}`}
                    className="flex-1 inline-flex items-center justify-center gap-1 rounded-control bg-navy px-2.5 py-1.5 text-[11.5px] font-semibold text-white hover:bg-navy-deep disabled:opacity-50 cursor-pointer"
                  >
                    <ShoppingCart className="h-3 w-3" />
                    <span>{busyKey === `po-${c.sku_id}` ? "Checking..." : "Approve PO"}</span>
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="rounded-card border border-status-risk/40 bg-status-risk-bg p-3.5 text-xs text-status-risk space-y-1">
          <div className="flex items-center gap-1.5 font-bold">
            <AlertTriangle className="h-3.5 w-3.5" />
            <span>No Vendor Satisfies All Mandatory Constraints</span>
          </div>
          {remediations.map((rem, idx) => (
            <div key={idx}>• {rem}</div>
          ))}
        </div>
      )}

      {excluded.length > 0 && (
        <details className="rounded-card border border-sand bg-beige/60 px-3.5 py-2.5 text-[11.5px]">
          <summary className="font-semibold text-navy cursor-pointer">
            Excluded Vendors ({excluded.length} did not meet mandatory gates)
          </summary>
          <div className="mt-2 space-y-1.5">
            {excluded.slice(0, 5).map((ex: any) => (
              <div
                key={ex.sku_id}
                className="flex flex-wrap items-center justify-between gap-2 rounded bg-white px-2.5 py-1.5 border border-sand/60"
              >
                <span className="font-medium text-navy">
                  {ex.vendor_name} ({ex.sku_id}) · {formatINR(ex.cost?.total_landed_cost_inr)}
                </span>
                <span className="text-status-risk">
                  {(ex.failed_constraints || []).join(" | ")}
                </span>
              </div>
            ))}
          </div>
        </details>
      )}
    </div>
  );
}

export interface SourcingCardActions {
  onPrepareRfq?: (target: SourcingCardActionTarget) => Promise<void> | void;
  onPreparePo?: (target: SourcingCardActionTarget) => Promise<void> | void;
  onConfirmPo?: (poPreview: Record<string, any>) => Promise<void> | void;
}

export function SourcingChatSection({
  res,
  actions,
}: {
  res: { sourcing_result?: Record<string, any> | null; po_preview?: Record<string, any> | null };
  actions?: SourcingCardActions;
}) {
  if (!res.sourcing_result && !res.po_preview) return null;
  return (
    <div className="space-y-3">
      {res.sourcing_result && (
        <SourcingRecommendationCards
          sourcingResult={res.sourcing_result}
          onPrepareRfq={actions?.onPrepareRfq}
          onPreparePo={actions?.onPreparePo}
        />
      )}
      {res.po_preview && (
        <PurchaseOrderPreviewCard
          poPreview={res.po_preview}
          onConfirmPo={actions?.onConfirmPo}
        />
      )}
    </div>
  );
}

export function PurchaseOrderPreviewCard({
  poPreview,
  onConfirmPo,
}: {
  poPreview: Record<string, any>;
  onConfirmPo?: (poPreview: Record<string, any>) => Promise<void> | void;
}) {
  const [confirming, setConfirming] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const isConfirmed = Boolean(poPreview.po_id);

  const handleConfirm = async () => {
    if (!onConfirmPo || confirming || isConfirmed) return;
    setErr(null);
    setConfirming(true);
    try {
      await onConfirmPo(poPreview);
    } catch (e: any) {
      setErr(e?.message || "Purchase Order approval failed.");
    } finally {
      setConfirming(false);
    }
  };

  return (
    <div
      data-testid="chat-po-preview-card"
      className="rounded-card border border-sand bg-paper p-4 space-y-3 shadow-soft"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-sand pb-2">
        <div className="flex items-center gap-2 text-navy font-heading text-sm font-bold">
          {isConfirmed ? (
            <CheckCircle2 className="h-4 w-4 text-status-ok" />
          ) : (
            <ShieldCheck className="h-4 w-4 text-gold-ink" />
          )}
          <span>
            {isConfirmed
              ? `Purchase Order Issued · ${poPreview.po_id}`
              : "Purchase Order Approval Preview"}
          </span>
        </div>
        <span className="rounded-full bg-navy/10 px-2.5 py-0.5 text-[10.5px] font-semibold text-navy">
          {poPreview.duplicate_suppressed
            ? "Duplicate Prevented"
            : String(poPreview.status || "PENDING_APPROVAL").replace(/_/g, " ")}
        </span>
      </div>

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
        <div>
          <span className="block text-[10.5px] text-ink-muted">Vendor</span>
          <strong className="text-navy">{poPreview.vendor_name}</strong>
        </div>
        <div>
          <span className="block text-[10.5px] text-ink-muted">Product / SKU</span>
          <strong className="text-navy font-mono">
            {poPreview.sku_id} ({poPreview.quantity} {poPreview.unit || "unit"})
          </strong>
        </div>
        <div>
          <span className="block text-[10.5px] text-ink-muted">Total Landed Cost</span>
          <strong className="text-navy font-mono">
            {formatINR(poPreview.total_landed_cost_inr)}
          </strong>
        </div>
        <div>
          <span className="block text-[10.5px] text-ink-muted">Promised Arrival</span>
          <strong className="text-navy font-mono">
            {formatIndianDate(poPreview.promised_delivery_date)}
          </strong>
        </div>
      </div>

      {err && <p className="text-[11px] text-status-risk">{err}</p>}

      {!isConfirmed && onConfirmPo && (
        <div className="flex items-center justify-end gap-2 pt-1">
          <button
            type="button"
            disabled={confirming}
            onClick={() => void handleConfirm()}
            data-testid="confirm-issue-po-btn"
            className="inline-flex items-center gap-1.5 rounded-control bg-navy px-3.5 py-2 text-xs font-semibold text-white hover:bg-navy-deep disabled:opacity-50 cursor-pointer"
          >
            <PackageCheck className="h-3.5 w-3.5" />
            <span>{confirming ? "Issuing Purchase Order..." : "Confirm & Issue PO"}</span>
          </button>
        </div>
      )}
    </div>
  );
}
