"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  CheckCircle2,
  Clock,
  Inbox,
  Mail,
  RefreshCw,
  Send,
  ShieldCheck,
  TrendingUp,
} from "lucide-react";
import { API_BASE } from "@/lib/chat-api";
import { cn } from "@/lib/utils";

interface VendorItem {
  vendor_id: string;
  vendor_name: string;
  email?: string;
  trade?: string;
  reliability_score?: number;
}

interface MailItem {
  email_id: string;
  folder: string;
  vendor_id?: string | null;
  vendor_name?: string | null;
  from?: string;
  to?: string;
  subject: string;
  body?: string;
  email_date?: string;
  message_type?: string;
  rfq_batch_id?: string | null;
  po_number?: string | null;
  read_status?: string;
}

interface QuoteItem {
  quote_id: string;
  job_id: string;
  rfq_batch_id: string;
  package_or_item: string;
  vendor_id: string;
  vendor_name: string;
  quoted_amount_inr: number;
  delivery_days?: number | null;
  proposed_delivery_date?: string | null;
  specs_summary?: string;
  spec_compliant?: boolean | null;
  revision_no: number;
  price_change_pct: number;
  email_id?: string | null;
  received_sim_day: number;
  status: string;
}

interface BarrierItem {
  rfq_batch_id: string;
  job_id: string;
  package_or_item: string;
  expected_vendor_ids: string[];
  received_vendor_ids: string[];
  budget_limit_inr?: number | null;
  deadline_date?: string | null;
  status: string;
}

interface PaymentItem {
  payment_id: string;
  job_id: string;
  po_number: string;
  vendor_id: string;
  vendor_name: string;
  amount_inr: number;
  reply_email_id?: string | null;
  status: string;
  approved_by?: string | null;
}

interface PendingAp {
  approval_id: string;
  job_id: string;
  summary: string;
  proposed_action: Record<string, any>;
  status: string;
}

interface MailboxData {
  vendors: VendorItem[];
  emails: MailItem[];
  quotations: QuoteItem[];
  barriers: BarrierItem[];
  payment_approvals: PaymentItem[];
  pending_approvals: PendingAp[];
  unread_inbox_count: number;
}

function formatInr(val?: number | null): string {
  if (val === null || val === undefined) return "—";
  return `₹${Math.round(val).toLocaleString("en-IN")}`;
}

export default function VendorMailPage() {
  const [data, setData] = useState<MailboxData | null>(null);
  const [loading, setLoading] = useState(true);
  const [selectedBox, setSelectedBox] = useState<string>("ALL_PM");
  const [selectedMail, setSelectedMail] = useState<MailItem | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  // New RFQ Batch form
  const [rfqPackage, setRfqPackage] = useState("480V Main Switchgear Package");
  const [rfqBudget, setRfqBudget] = useState("5000000");
  const [rfqDeadline, setRfqDeadline] = useState("2027-03-15");
  const [rfqVendors, setRfqVendors] = useState<string[]>(["VND-001", "VND-002", "VND-003"]);

  // Vendor Reply / Quote Composer form
  const [replyVendorId, setReplyVendorId] = useState("VND-001");
  const [replyBatchId, setReplyBatchId] = useState("");
  const [replyAmount, setReplyAmount] = useState("4700000");
  const [replyDays, setReplyDays] = useState("20");
  const [replyCompliant, setReplyCompliant] = useState(true);
  const [replySubject, setReplySubject] = useState("Quotation Submission — 480V Switchgear Package");
  const [replyBody, setReplyBody] = useState(
    "We are pleased to quote Rs 47,00,000 (excl. GST) with 20 days delivery lead time, meeting all technical specifications."
  );
  const [busyAction, setBusyAction] = useState(false);

  const loadMailbox = useCallback(async () => {
    try {
      const res = await fetch(`${API_BASE}/api/vendor-mail/mailbox?job_id=CHAT-ALPHA-MAIN`, {
        cache: "no-store",
      });
      if (!res.ok) throw new Error("Failed to load Vendor Mail");
      const json: MailboxData = await res.json();
      setData(json);
      if (json.barriers.length > 0 && !replyBatchId) {
        setReplyBatchId(json.barriers[0].rfq_batch_id);
      }
      if (!selectedMail && json.emails.length > 0) {
        setSelectedMail(json.emails[0]);
      }
    } catch (e) {
      setToast(e instanceof Error ? e.message : "Could not connect to Vendor Mail backend");
    } finally {
      setLoading(false);
    }
  }, [replyBatchId, selectedMail]);

  useEffect(() => {
    void loadMailbox();
  }, [loadMailbox]);

  const filteredEmails = useMemo(() => {
    if (!data) return [];
    if (selectedBox === "ALL_PM") return data.emails;
    if (selectedBox === "PM_OUTBOX") return data.emails.filter((e) => e.folder === "outbox");
    if (selectedBox === "PM_INBOX") return data.emails.filter((e) => e.folder === "inbox");
    return data.emails.filter((e) => (e.vendor_id || "").toUpperCase() === selectedBox);
  }, [data, selectedBox]);

  const handleSendRfq = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busyAction || rfqVendors.length === 0) return;
    setBusyAction(true);
    try {
      const res = await fetch(`${API_BASE}/api/vendor-mail/rfq`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          job_id: "CHAT-ALPHA-MAIN",
          session_id: "CHAT-ALPHA-MAIN",
          package_or_item: rfqPackage,
          vendor_ids: rfqVendors,
          budget_limit_inr: Number(rfqBudget) || null,
          deadline_date: rfqDeadline || null,
        }),
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.detail || "RFQ failed");
      setReplyBatchId(json.rfq_batch_id);
      setToast(`Dispatched ${rfqVendors.length} RFQ email(s) [${json.rfq_batch_id}] — WAITING_ALL_QUOTES.`);
      await loadMailbox();
    } catch (err) {
      setToast(err instanceof Error ? err.message : "RFQ send error");
    } finally {
      setBusyAction(false);
    }
  };

  const handleVendorReply = async (e: React.FormEvent) => {
    e.preventDefault();
    if (busyAction) return;
    setBusyAction(true);
    try {
      const res = await fetch(`${API_BASE}/api/vendor-mail/reply`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          vendor_id: replyVendorId,
          subject: replySubject,
          body: replyBody,
          quoted_amount_inr: Number(replyAmount) || null,
          delivery_days: Number(replyDays) || null,
          spec_compliant: replyCompliant,
          rfq_batch_id: replyBatchId || null,
          job_id: "CHAT-ALPHA-MAIN",
        }),
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.detail || "Vendor reply failed");
      const bStatus = json.barrier?.status || "RECORDED";
      const recCount = json.barrier?.received_vendor_ids?.length ?? 0;
      const expCount = json.barrier?.expected_vendor_ids?.length ?? 0;
      setToast(
        `Vendor reply saved in PostgreSQL (${recCount}/${expCount} received · status=${bStatus})` +
          (json.approval_request ? " — PO Approval ready!" : "")
      );
      await loadMailbox();
    } catch (err) {
      setToast(err instanceof Error ? err.message : "Reply submit error");
    } finally {
      setBusyAction(false);
    }
  };

  const handleApprovePayment = async (ap: PendingAp) => {
    if (busyAction) return;
    setBusyAction(true);
    try {
      const pa = ap.proposed_action || {};
      const res = await fetch(`${API_BASE}/api/vendor-mail/approve-payment`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          job_id: ap.job_id || "CHAT-ALPHA-MAIN",
          vendor_id: pa.vendor_id,
          amount_inr: Number(pa.amount_inr || 0),
          package_or_item: pa.package_or_item || "Procurement Package",
          po_number: pa.po_number,
          rfq_batch_id: pa.rfq_batch_id,
          approval_id: ap.approval_id,
          approved_by: "Project Manager",
        }),
      });
      const json = await res.json();
      if (!res.ok) throw new Error(json.detail || "Payment approval failed");
      setToast(
        `Approved PO ${json.po_number} & sent Payment Approval reply email [${json.email?.email_id}] to Vendor Mail.`
      );
      await loadMailbox();
    } catch (err) {
      setToast(err instanceof Error ? err.message : "Approval error");
    } finally {
      setBusyAction(false);
    }
  };

  return (
    <div className="mx-auto max-w-[1440px] px-4 py-6 sm:px-6">
      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-heading text-2xl font-bold text-navy">Vendor Mail & RFQ Console</h1>
          <p className="text-sm text-ink-muted">
            PostgreSQL + FastMCP synchronized mailbox · Multi-vendor quote waiting barriers, price revisions & Payment Approvals
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadMailbox()}
          className="inline-flex items-center gap-1.5 rounded-control border border-sand bg-paper px-3 py-1.5 text-xs font-medium text-navy hover:bg-beige"
        >
          <RefreshCw className={cn("h-3.5 w-3.5", loading && "animate-spin")} />
          <span>Sync PostgreSQL</span>
        </button>
      </div>

      {toast && (
        <div className="mb-4 flex items-center justify-between rounded-card border border-gold/40 bg-status-warning-bg px-4 py-2.5 text-xs text-ink">
          <span>{toast}</span>
          <button type="button" onClick={() => setToast(null)} className="font-semibold text-navy underline">
            Dismiss
          </button>
        </div>
      )}

      {/* Pending PO & Payment Approvals Banner */}
      {data && data.pending_approvals.filter((a) => a.proposed_action?.type === "po_and_payment_approval").length > 0 && (
        <div className="mb-5 space-y-2">
          {data.pending_approvals
            .filter((a) => a.proposed_action?.type === "po_and_payment_approval")
            .map((ap) => (
              <div
                key={ap.approval_id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-status-success/40 bg-status-success-bg/60 px-4 py-3"
              >
                <div className="flex items-start gap-2.5">
                  <ShieldCheck className="mt-0.5 h-5 w-5 text-status-success shrink-0" />
                  <div>
                    <div className="text-sm font-semibold text-navy">{ap.summary}</div>
                    <div className="text-xs text-ink-muted mt-0.5">{ap.proposed_action?.rationale}</div>
                  </div>
                </div>
                <button
                  type="button"
                  disabled={busyAction}
                  onClick={() => void handleApprovePayment(ap)}
                  className="inline-flex items-center gap-1.5 rounded-control bg-navy px-4 py-2 text-xs font-semibold text-white shadow-soft hover:bg-navy-deep disabled:opacity-50"
                >
                  <CheckCircle2 className="h-4 w-4 text-gold" />
                  <span>Approve PO & Send Payment Reply Mail</span>
                </button>
              </div>
            ))}
        </div>
      )}

      {/* Multi-Vendor RFQ Barriers Strip */}
      {data && data.barriers.length > 0 && (
        <div className="mb-6 grid gap-3 md:grid-cols-2">
          {data.barriers.map((b) => {
            const got = b.received_vendor_ids.length;
            const total = b.expected_vendor_ids.length || 1;
            const pct = Math.min(100, Math.round((got / total) * 100));
            return (
              <div key={b.rfq_batch_id} className="rounded-card border border-sand bg-paper p-4 shadow-soft">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-mono font-semibold text-navy">{b.rfq_batch_id}</span>
                  <span
                    className={cn(
                      "rounded-full px-2.5 py-0.5 text-[11px] font-semibold",
                      b.status === "COMPLETED"
                        ? "bg-status-success-bg text-status-success"
                        : "bg-status-warning-bg text-gold-ink"
                    )}
                  >
                    {b.status}
                  </span>
                </div>
                <div className="mt-1 text-sm font-semibold text-ink">{b.package_or_item}</div>
                <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-beige">
                  <div className="h-full bg-gold transition-all" style={{ width: `${pct}%` }} />
                </div>
                <div className="mt-1.5 flex items-center justify-between text-xs text-ink-muted">
                  <span>
                    Vendor quotes received: <strong>{got}/{b.expected_vendor_ids.length}</strong> ({b.received_vendor_ids.join(", ") || "None yet"})
                  </span>
                  {b.budget_limit_inr && <span>Cap: {formatInr(b.budget_limit_inr)}</span>}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Main 3-Column Portal: Mailboxes | Email List & Reader | Dispatch & Vendor Simulator */}
      <div className="grid gap-5 lg:grid-cols-12">
        {/* Left: Folders & Vendor Inboxes */}
        <div className="lg:col-span-3 space-y-2">
          <div className="rounded-card border border-sand bg-paper p-3">
            <div className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
              Project Mailboxes
            </div>
            {[
              { id: "ALL_PM", label: "All Messages", icon: Mail },
              { id: "PM_INBOX", label: "PM Inbox (Vendor Replies)", icon: Inbox },
              { id: "PM_OUTBOX", label: "Amber Sent / RFQs / POs", icon: ArrowUpRight },
            ].map((item) => {
              const Icon = item.icon;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setSelectedBox(item.id)}
                  className={cn(
                    "flex w-full items-center gap-2 rounded-control px-2.5 py-2 text-left text-xs font-medium transition-colors",
                    selectedBox === item.id ? "bg-navy text-white" : "text-ink hover:bg-beige"
                  )}
                >
                  <Icon className="h-3.5 w-3.5" />
                  <span>{item.label}</span>
                </button>
              );
            })}

            <div className="mt-4 mb-2 text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
              Vendor Mailboxes
            </div>
            <div className="max-h-72 space-y-1 overflow-y-auto pr-1">
              {(data?.vendors || []).map((v) => (
                <button
                  key={v.vendor_id}
                  type="button"
                  onClick={() => setSelectedBox(v.vendor_id)}
                  className={cn(
                    "flex w-full flex-col rounded-control px-2.5 py-1.5 text-left text-xs transition-colors",
                    selectedBox === v.vendor_id ? "bg-navy text-white" : "text-ink hover:bg-beige"
                  )}
                >
                  <span className="font-semibold truncate">{v.vendor_name}</span>
                  <span className={cn("text-[10px] truncate", selectedBox === v.vendor_id ? "text-beige/80" : "text-ink-muted")}>
                    {v.vendor_id} · {v.email}
                  </span>
                </button>
              ))}
            </div>
          </div>

          {/* Active Quotations Table */}
          {data && data.quotations.length > 0 && (
            <div className="rounded-card border border-sand bg-paper p-3">
              <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-navy">
                <TrendingUp className="h-3.5 w-3.5 text-gold" />
                <span>Received Quotes ({data.quotations.length})</span>
              </div>
              <div className="space-y-2 max-h-60 overflow-y-auto">
                {data.quotations.map((q) => (
                  <div key={q.quote_id} className="rounded border border-sand bg-beige/60 p-2 text-xs">
                    <div className="flex items-center justify-between font-semibold text-navy">
                      <span>{q.vendor_name}</span>
                      <span>{formatInr(q.quoted_amount_inr)}</span>
                    </div>
                    <div className="mt-0.5 flex flex-wrap items-center gap-2 text-[11px] text-ink-muted">
                      <span>Rev #{q.revision_no}</span>
                      {q.delivery_days && <span>{q.delivery_days}d delivery</span>}
                      <span>{q.spec_compliant ? "Spec OK" : "Spec Failed"}</span>
                      {q.price_change_pct !== 0 && (
                        <span className="font-semibold text-status-risk">
                          {q.price_change_pct > 0 ? `+${q.price_change_pct}%` : `${q.price_change_pct}%`}
                        </span>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Center: Email Thread List & Reader */}
        <div className="lg:col-span-5 flex flex-col gap-3">
          <div className="rounded-card border border-sand bg-paper p-3">
            <div className="mb-2 text-xs font-semibold text-navy">
              Messages ({filteredEmails.length})
            </div>
            <div className="max-h-64 divide-y divide-sand overflow-y-auto">
              {filteredEmails.map((m) => (
                <button
                  key={m.email_id}
                  type="button"
                  onClick={() => setSelectedMail(m)}
                  className={cn(
                    "w-full py-2 px-2 text-left transition-colors rounded",
                    selectedMail?.email_id === m.email_id ? "bg-beige" : "hover:bg-beige/50"
                  )}
                >
                  <div className="flex items-center justify-between gap-2 text-[11px] text-ink-muted">
                    <span className="font-semibold text-navy uppercase">
                      {m.message_type || (m.folder === "inbox" ? "INBOUND" : "OUTBOUND")}
                    </span>
                    <span>{m.email_date}</span>
                  </div>
                  <div className="text-xs font-semibold text-ink truncate">{m.subject}</div>
                  <div className="text-[11px] text-ink-muted truncate">
                    {m.vendor_name || m.vendor_id || m.from} → {m.to || "Amber PM"}
                  </div>
                </button>
              ))}
              {filteredEmails.length === 0 && (
                <div className="py-8 text-center text-xs text-ink-muted">No messages in this mailbox yet.</div>
              )}
            </div>
          </div>

          {selectedMail && (
            <div className="rounded-card border border-sand bg-paper p-4 shadow-soft">
              <div className="flex items-center justify-between text-[11px] text-ink-muted">
                <span className="font-mono">{selectedMail.email_id}</span>
                <span>{selectedMail.email_date}</span>
              </div>
              <h2 className="mt-1 font-heading text-base font-bold text-navy">{selectedMail.subject}</h2>
              <div className="mt-1 text-xs text-ink-muted">
                <strong>From:</strong> {selectedMail.from || selectedMail.vendor_name || "Vendor"} &nbsp;·&nbsp;
                <strong>To:</strong> {selectedMail.to || "procurement@ambercomputer.in"}
              </div>
              <pre className="mt-3 whitespace-pre-wrap rounded border border-sand bg-beige/50 p-3 font-sans text-xs leading-relaxed text-ink">
                {selectedMail.body || "(No message body)"}
              </pre>
            </div>
          )}
        </div>

        {/* Right: Send RFQ + Vendor Quotation / Price Revision Simulator */}
        <div className="lg:col-span-4 space-y-4">
          <form onSubmit={(e) => void handleVendorReply(e)} className="rounded-card border border-sand bg-paper p-4 space-y-2.5">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-navy">Vendor Quotation / Price Revision</h3>
              <Clock className="h-4 w-4 text-gold" />
            </div>
            <p className="text-[11px] text-ink-muted">
              Simulate a vendor sending a quote (Day 1 / Day 3 / Day 5) or a +15% price increase directly to Amber.
            </p>
            <div className="grid grid-cols-2 gap-2">
              <label className="text-[11px] font-medium text-ink">
                Vendor
                <select
                  value={replyVendorId}
                  onChange={(e) => setReplyVendorId(e.target.value)}
                  className="mt-1 w-full rounded-control border border-sand bg-beige px-2 py-1.5 text-xs text-ink"
                >
                  {(data?.vendors || []).map((v) => (
                    <option key={v.vendor_id} value={v.vendor_id}>
                      {v.vendor_id} · {v.vendor_name}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-[11px] font-medium text-ink">
                RFQ Batch ID
                <input
                  value={replyBatchId}
                  onChange={(e) => setReplyBatchId(e.target.value)}
                  placeholder="RFQ-..."
                  className="mt-1 w-full rounded-control border border-sand bg-beige px-2 py-1.5 text-xs text-ink"
                />
              </label>
            </div>
            <div className="grid grid-cols-3 gap-2">
              <label className="text-[11px] font-medium text-ink">
                Quote (₹ INR)
                <input
                  type="number"
                  value={replyAmount}
                  onChange={(e) => setReplyAmount(e.target.value)}
                  className="mt-1 w-full rounded-control border border-sand bg-beige px-2 py-1.5 text-xs text-ink"
                />
              </label>
              <label className="text-[11px] font-medium text-ink">
                Delivery Days
                <input
                  type="number"
                  value={replyDays}
                  onChange={(e) => setReplyDays(e.target.value)}
                  className="mt-1 w-full rounded-control border border-sand bg-beige px-2 py-1.5 text-xs text-ink"
                />
              </label>
              <label className="text-[11px] font-medium text-ink">
                Spec Match?
                <select
                  value={replyCompliant ? "yes" : "no"}
                  onChange={(e) => setReplyCompliant(e.target.value === "yes")}
                  className="mt-1 w-full rounded-control border border-sand bg-beige px-2 py-1.5 text-xs text-ink"
                >
                  <option value="yes">Complies</option>
                  <option value="no">Fails Spec</option>
                </select>
              </label>
            </div>
            <div className="flex flex-wrap gap-1.5">
              <button
                type="button"
                onClick={() => {
                  const bumped = Math.round((Number(replyAmount) || 4500000) * 1.15);
                  setReplyAmount(String(bumped));
                  setReplySubject("REVISED QUOTATION (+15% Price Increase)");
                  setReplyBody(
                    `Due to copper & switchgear raw-material escalation, our revised quote is Rs ${bumped.toLocaleString("en-IN")} (+15% revision) with ${replyDays} days delivery.`
                  );
                }}
                className="inline-flex items-center gap-1 rounded border border-status-risk/40 bg-status-risk-bg px-2 py-1 text-[11px] font-medium text-status-risk"
              >
                <AlertTriangle className="h-3 w-3" />
                <span>Preset +15% Price Hike</span>
              </button>
            </div>
            <input
              value={replySubject}
              onChange={(e) => setReplySubject(e.target.value)}
              className="w-full rounded-control border border-sand bg-beige px-2.5 py-1.5 text-xs text-ink"
              placeholder="Email subject"
            />
            <textarea
              rows={3}
              value={replyBody}
              onChange={(e) => setReplyBody(e.target.value)}
              className="w-full rounded-control border border-sand bg-beige px-2.5 py-1.5 text-xs text-ink"
            />
            <button
              type="submit"
              disabled={busyAction}
              className="inline-flex w-full items-center justify-center gap-1.5 rounded-control bg-navy px-3 py-2 text-xs font-semibold text-white hover:bg-navy-deep disabled:opacity-50"
            >
              <Send className="h-3.5 w-3.5" />
              <span>Submit Vendor Reply to Amber</span>
            </button>
          </form>

          <form onSubmit={(e) => void handleSendRfq(e)} className="rounded-card border border-sand bg-paper p-4 space-y-2.5">
            <h3 className="text-sm font-bold text-navy">Dispatch Multi-Vendor RFQ</h3>
            <input
              value={rfqPackage}
              onChange={(e) => setRfqPackage(e.target.value)}
              className="w-full rounded-control border border-sand bg-beige px-2.5 py-1.5 text-xs text-ink"
              placeholder="Equipment or package name"
            />
            <div className="grid grid-cols-2 gap-2">
              <label className="text-[11px] font-medium text-ink">
                Budget Cap (₹)
                <input
                  value={rfqBudget}
                  onChange={(e) => setRfqBudget(e.target.value)}
                  className="mt-1 w-full rounded-control border border-sand bg-beige px-2 py-1.5 text-xs text-ink"
                />
              </label>
              <label className="text-[11px] font-medium text-ink">
                Target Deadline
                <input
                  value={rfqDeadline}
                  onChange={(e) => setRfqDeadline(e.target.value)}
                  className="mt-1 w-full rounded-control border border-sand bg-beige px-2 py-1.5 text-xs text-ink"
                />
              </label>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {(data?.vendors || []).slice(0, 6).map((v) => {
                const active = rfqVendors.includes(v.vendor_id);
                return (
                  <button
                    key={v.vendor_id}
                    type="button"
                    onClick={() =>
                      setRfqVendors((prev) =>
                        prev.includes(v.vendor_id) ? prev.filter((x) => x !== v.vendor_id) : [...prev, v.vendor_id]
                      )
                    }
                    className={cn(
                      "rounded-full border px-2.5 py-1 text-[11px] font-medium",
                      active ? "border-navy bg-navy text-white" : "border-sand bg-beige text-ink"
                    )}
                  >
                    {v.vendor_id}
                  </button>
                );
              })}
            </div>
            <button
              type="submit"
              disabled={busyAction}
              className="inline-flex w-full items-center justify-center gap-1.5 rounded-control border border-navy bg-paper px-3 py-2 text-xs font-semibold text-navy hover:bg-beige disabled:opacity-50"
            >
              <Mail className="h-3.5 w-3.5" />
              <span>Send RFQ & Open Waiting Barrier</span>
            </button>
          </form>
        </div>
      </div>
    </div>
  );
}
