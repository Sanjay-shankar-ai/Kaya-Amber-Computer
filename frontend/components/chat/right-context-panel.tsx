"use client";

import React, { useEffect, useState } from "react";
import {
  Bell,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  FileText,
  History,
  Mail,
  Paperclip,
  Phone,
  Trash2,
  TrendingUp,
  User,
  X,
} from "lucide-react";
import {
  MemoryListResponse,
  PendingItem,
  PendingListResponse,
  VendorBudgetAlert,
  VendorEmailDraftApproval,
} from "@/lib/chat-api";
import { VendorApprovalCard } from "@/components/chat/query-cards";
import { SourceChip } from "@/components/ui-primitives";

export function formatInrCompact(value?: number | null): string {
  if (typeof value !== "number" || Number.isNaN(value)) return "—";
  return `₹${Math.round(value).toLocaleString("en-IN")}`;
}

export function renderReminderText(text: string): React.ReactNode {
  const parts = text.split(/(`[^`]+`)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <span
          key={idx}
          className="inline-block rounded border border-gold/40 bg-paper px-1.5 py-px font-mono text-[10.5px] font-semibold text-navy"
        >
          {part.slice(1, -1)}
        </span>
      );
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

export function BudgetAlertsCards({
  alerts,
  ackingAlertId,
  onCompareCheaper,
  onAck,
}: {
  alerts: VendorBudgetAlert[];
  ackingAlertId: string | null;
  onCompareCheaper: (alert: VendorBudgetAlert) => void;
  onAck: (alertId: string) => void;
}) {
  if (alerts.length === 0) {
    return (
      <div className="rounded-card border border-dashed border-sand bg-white/80 p-3 text-[11px] text-ink-muted">
        No vendor budget increases pending right now.
      </div>
    );
  }

  return (
    <div className="space-y-2">
      {alerts.map((alert) => {
        const pctStr =
          typeof alert.increase_pct === "number" ? ` (+${alert.increase_pct.toFixed(1)}%)` : "";
        const incStr =
          typeof alert.increase_inr === "number"
            ? `+${formatInrCompact(alert.increase_inr)}${pctStr}`
            : "Increase reported";
        return (
          <div
            key={alert.alert_id}
            className="rounded-control border border-gold/45 bg-white p-2.5 shadow-soft text-xs space-y-1.5"
          >
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0 flex-1">
                <p className="font-semibold text-navy truncate">{alert.vendor_name}</p>
                <p className="text-[11px] text-ink-muted truncate">{alert.product_or_scope}</p>
              </div>
              <span className="shrink-0 rounded-full bg-status-risk-bg px-2 py-0.5 font-mono text-[10px] font-semibold text-status-risk whitespace-nowrap">
                {incStr}
              </span>
            </div>

            <p className="text-[11px] text-ink">
              Sent{" "}
              <span className="font-mono font-medium">{formatInrCompact(alert.sent_budget_inr)}</span>{" "}
              →{" "}
              <span className="font-mono font-semibold text-status-risk">
                {formatInrCompact(alert.revised_budget_inr)}
              </span>
            </p>

            {alert.reason && (
              <p className="text-[11px] text-ink-muted leading-snug">{alert.reason}</p>
            )}

            <div className="flex items-center justify-end gap-1.5 pt-0.5">
              <button
                type="button"
                onClick={() => onCompareCheaper(alert)}
                className="rounded-control border border-navy/30 bg-beige px-2 py-1 text-[11px] font-semibold text-navy hover:bg-sand/50 cursor-pointer whitespace-nowrap"
              >
                Compare Cheaper
              </button>
              <button
                type="button"
                disabled={ackingAlertId === alert.alert_id}
                onClick={() => onAck(alert.alert_id)}
                className="rounded-control bg-navy px-2 py-1 text-[11px] font-semibold text-white hover:bg-navy-deep disabled:opacity-50 cursor-pointer whitespace-nowrap"
              >
                {ackingAlertId === alert.alert_id ? "Saving..." : "Acknowledge"}
              </button>
            </div>
          </div>
        );
      })}
    </div>
  );
}

export function PendingItemsCards({
  items,
  onOpenItem,
}: {
  items: PendingItem[];
  onOpenItem: (item: PendingItem) => void;
}) {
  if (items.length === 0) {
    return (
      <div className="rounded-card border border-sand bg-white p-3.5 text-center text-xs text-ink-muted">
        <CheckCircle2 className="mx-auto h-4 w-4 text-status-success mb-1.5" />
        Nothing waiting right now.
      </div>
    );
  }

  return (
    <div className="space-y-2">
      {items.map((item) => (
        <button
          key={item.item_id}
          type="button"
          onClick={() => onOpenItem(item)}
          className="w-full rounded-card border border-sand border-l-[3px] border-l-gold bg-white p-3 text-left shadow-soft hover:bg-paper cursor-pointer"
        >
          <p className="text-[11px] font-medium text-gold-ink">
            {item.item_id.startsWith("BGA-")
              ? "Budget increase reminder"
              : item.kind === "vendor_reply"
              ? "Vendor reply arrived"
              : "Needs your approval"}
          </p>
          <p className="mt-0.5 text-xs font-semibold text-navy">{item.title}</p>
          <p className="mt-0.5 text-[11px] text-ink-muted line-clamp-2">{item.summary}</p>
        </button>
      ))}
    </div>
  );
}

export function MemorySections({
  memory,
  onAskAboutDoc,
  onDeleteDoc,
}: {
  memory: MemoryListResponse;
  onAskAboutDoc: (filename: string) => void;
  onDeleteDoc: (docId: string) => void;
}) {
  return (
    <div className="space-y-4">
      <div>
        <h3 className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted mb-1.5">
          Vendor Contacts ({memory.contacts_count})
        </h3>
        {memory.vendor_contacts.length === 0 ? (
          <div className="rounded-card border border-dashed border-sand bg-white/80 p-3 text-[11px] text-ink-muted">
            Upload a PDF, Word doc, or quote sheet — vendor names, emails, and phones appear here.
          </div>
        ) : (
          <div className="space-y-2">
            {memory.vendor_contacts.map((c) => (
              <div
                key={c.contact_id}
                className="rounded-card border border-sand bg-white p-2.5 shadow-soft text-xs space-y-1"
              >
                <div className="flex items-start justify-between gap-2">
                  <span className="font-semibold text-navy">
                    {c.vendor_name}{" "}
                    {c.vendor_id && (
                      <span className="font-mono text-[10px] font-normal text-ink-muted">
                        ({c.vendor_id})
                      </span>
                    )}
                  </span>
                  <span className="rounded-full bg-beige px-2 py-0.5 text-[10px] font-medium text-navy truncate max-w-[110px]">
                    {c.source_doc_name}
                  </span>
                </div>
                {c.contact_person && (
                  <p className="flex items-center gap-1.5 text-[11px] text-ink">
                    <User className="h-3 w-3 text-gold-ink shrink-0" />
                    <span>{c.contact_person}</span>
                    {c.role_or_trade && <span className="text-ink-muted">· {c.role_or_trade}</span>}
                  </p>
                )}
                {c.email && (
                  <p className="flex items-center gap-1.5 font-mono text-[11px] text-navy truncate">
                    <Mail className="h-3 w-3 text-gold-ink shrink-0" />
                    <span className="truncate">{c.email}</span>
                  </p>
                )}
                {c.phone && (
                  <p className="flex items-center gap-1.5 font-mono text-[11px] text-navy">
                    <Phone className="h-3 w-3 text-gold-ink shrink-0" />
                    <span>{c.phone}</span>
                  </p>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      <div>
        <h3 className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted mb-1.5">
          Memorized Docs ({memory.documents_count})
        </h3>
        {memory.documents.length === 0 ? (
          <div className="rounded-card border border-dashed border-sand bg-white/80 p-3 text-[11px] text-ink-muted">
            No uploaded PDFs or documents yet.
          </div>
        ) : (
          <div className="space-y-2">
            {memory.documents.map((doc) => (
              <div
                key={doc.doc_id}
                className="rounded-card border border-sand border-l-[3px] border-l-gold bg-white p-2.5 shadow-soft text-xs space-y-1.5"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-1.5 min-w-0">
                    <FileText className="h-3.5 w-3.5 shrink-0 text-gold-ink" />
                    <div className="min-w-0">
                      <p className="font-semibold text-navy truncate">{doc.filename}</p>
                      <p className="text-[10px] text-ink-muted">
                        {doc.file_type.toUpperCase()} · {doc.page_count}p ·{" "}
                        {doc.vendor_contacts.length} vendor(s)
                      </p>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => onDeleteDoc(doc.doc_id)}
                    aria-label={`Remove ${doc.filename} from memory`}
                    className="rounded p-1 text-ink-muted hover:bg-status-risk-bg hover:text-status-risk cursor-pointer"
                  >
                    <Trash2 className="h-3 w-3" />
                  </button>
                </div>
                <p className="text-[11px] text-ink leading-snug line-clamp-3">{doc.summary}</p>
                <button
                  type="button"
                  onClick={() => onAskAboutDoc(doc.filename)}
                  className="text-[11px] font-semibold text-navy hover:text-gold-ink cursor-pointer"
                >
                  Ask Amber about this doc →
                </button>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

/**
 * Persistent Right Sidebar on /chatbot showing Reminders, Waiting Items, and Vendor Contacts & Memory.
 */
export function ChatbotRightSidebar({
  pending,
  pendingBudgetAlerts,
  briefingReminders = [],
  showBriefingBanner = true,
  onDismissBriefing,
  memory,
  ackingAlertId,
  onOpenPendingItem,
  onCompareCheaper,
  onAckAlert,
  onUploadClick,
  onAskAboutDoc,
  onDeleteDoc,
  onOpenAuditLog,
  onCloseMobile,
}: {
  pending: PendingListResponse;
  pendingBudgetAlerts: VendorBudgetAlert[];
  briefingReminders?: string[];
  showBriefingBanner?: boolean;
  onDismissBriefing?: () => void;
  memory: MemoryListResponse;
  ackingAlertId: string | null;
  onOpenPendingItem: (item: PendingItem) => void;
  onCompareCheaper: (alert: VendorBudgetAlert) => void;
  onAckAlert: (alertId: string) => void;
  onUploadClick: () => void;
  onAskAboutDoc: (filename: string) => void;
  onDeleteDoc: (docId: string) => void;
  onOpenAuditLog?: () => void;
  onCloseMobile?: () => void;
}) {
  const activeBriefingCount = showBriefingBanner ? briefingReminders.length : 0;
  const reminderTotal = pendingBudgetAlerts.length + pending.count + activeBriefingCount;
  const [budgetOpen, setBudgetOpen] = useState(false);
  const [waitingOpen, setWaitingOpen] = useState(false);

  return (
    <aside
      aria-label="Reminders and contacts memory"
      data-testid="chatbot-right-sidebar"
      className="flex h-full w-full flex-col border-l border-sand bg-beige/75"
    >
      <div className="flex items-center justify-between gap-2 border-b border-sand bg-paper px-3.5 py-3">
        <div className="flex items-center gap-2 min-w-0">
          <Bell className="h-4 w-4 shrink-0 text-gold-ink" />
          <span className="font-heading text-sm font-bold text-navy truncate">
            Reminders &amp; Memory
          </span>
          {reminderTotal > 0 && (
            <span className="rounded-full bg-status-warning-bg px-1.5 py-0.5 font-mono text-[10px] font-semibold text-gold-ink">
              {reminderTotal}
            </span>
          )}
        </div>
        <div className="flex items-center gap-1.5">
          {onOpenAuditLog && (
            <button
              type="button"
              onClick={onOpenAuditLog}
              title="Inspect SQLite & document audit log"
              className="inline-flex items-center gap-1 rounded-control border border-sand bg-white px-2 py-1 text-[11px] font-medium text-navy hover:border-navy/40 hover:bg-beige cursor-pointer"
            >
              <History className="h-3 w-3 text-gold-ink" />
              <span>Audit</span>
            </button>
          )}
          <button
            type="button"
            onClick={onUploadClick}
            className="inline-flex items-center gap-1 rounded-control border border-sand bg-white px-2.5 py-1 text-[11px] font-medium text-navy hover:border-navy/40 hover:bg-beige cursor-pointer"
          >
            <Paperclip className="h-3 w-3 text-gold-ink" />
            <span>Upload</span>
          </button>
          {onCloseMobile && (
            <button
              type="button"
              onClick={onCloseMobile}
              aria-label="Close reminders and memory"
              className="flex h-7 w-7 items-center justify-center rounded-control border border-sand bg-white text-ink-muted hover:text-navy cursor-pointer lg:hidden"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-3 space-y-4">
        {showBriefingBanner && briefingReminders.length > 0 && (
          <div
            data-testid="right-sidebar-briefing-reminder"
            className="rounded-card border border-gold/50 bg-status-warning-bg/85 p-3.5 shadow-soft text-xs space-y-2"
          >
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-2 font-semibold text-navy">
                <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-paper border border-gold/40">
                  <Bell className="h-3 w-3 text-gold-ink" />
                </span>
                <span>While you were away</span>
              </div>
              {onDismissBriefing && (
                <button
                  type="button"
                  onClick={onDismissBriefing}
                  className="shrink-0 rounded px-1.5 py-0.5 text-[11px] font-medium text-ink-muted hover:text-navy hover:bg-paper/60 cursor-pointer"
                >
                  Dismiss
                </button>
              )}
            </div>
            <p className="text-[10px] font-semibold uppercase tracking-wider text-gold-ink">
              Amber Status Reminder
            </p>
            <ul className="space-y-1.5 border-t border-gold/30 pt-2">
              {briefingReminders.map((rem, idx) => (
                <li key={idx} className="flex items-start gap-1.5 text-[11px] text-ink leading-relaxed">
                  <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-gold" aria-hidden="true" />
                  <span>{renderReminderText(rem)}</span>
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Compact Dropdown Triggers for Reminders & Follow-up Items */}
        <div className="space-y-2">
          {/* Section 1 Dropdown: Budget Increase Reminders */}
          <div className="rounded-card border border-sand bg-white shadow-soft overflow-hidden">
            <button
              type="button"
              onClick={() => setBudgetOpen((v) => !v)}
              aria-expanded={budgetOpen}
              data-testid="budget-reminders-dropdown-btn"
              className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left cursor-pointer hover:bg-paper/60"
            >
              <span className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-navy">
                <TrendingUp className="h-3.5 w-3.5 text-gold-ink shrink-0" />
                <span>Budget Reminders</span>
              </span>
              <span className="flex items-center gap-1.5">
                <span
                  className={`rounded-full px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                    pendingBudgetAlerts.length > 0
                      ? "bg-status-risk-bg text-status-risk"
                      : "bg-beige text-ink-muted"
                  }`}
                >
                  {pendingBudgetAlerts.length}
                </span>
                {budgetOpen ? (
                  <ChevronUp className="h-3.5 w-3.5 text-ink-muted" />
                ) : (
                  <ChevronDown className="h-3.5 w-3.5 text-ink-muted" />
                )}
              </span>
            </button>
            {budgetOpen && (
              <div className="border-t border-sand bg-paper/60 p-2.5 max-h-80 overflow-y-auto">
                <BudgetAlertsCards
                  alerts={pendingBudgetAlerts}
                  ackingAlertId={ackingAlertId}
                  onCompareCheaper={onCompareCheaper}
                  onAck={onAckAlert}
                />
              </div>
            )}
          </div>

          {/* Section 2 Dropdown: Follow-up Reminders Waiting for You */}
          <div className="rounded-card border border-sand bg-white shadow-soft overflow-hidden">
            <button
              type="button"
              onClick={() => setWaitingOpen((v) => !v)}
              aria-expanded={waitingOpen}
              data-testid="waiting-for-you-dropdown-btn"
              className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left cursor-pointer hover:bg-paper/60"
            >
              <span className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-navy">
                <Bell className="h-3.5 w-3.5 text-gold-ink shrink-0" />
                <span>Waiting for You</span>
              </span>
              <span className="flex items-center gap-1.5">
                <span
                  className={`rounded-full px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                    pending.count > 0
                      ? "bg-status-warning-bg text-gold-ink"
                      : "bg-beige text-ink-muted"
                  }`}
                >
                  {pending.count}
                </span>
                {waitingOpen ? (
                  <ChevronUp className="h-3.5 w-3.5 text-ink-muted" />
                ) : (
                  <ChevronDown className="h-3.5 w-3.5 text-ink-muted" />
                )}
              </span>
            </button>
            {waitingOpen && (
              <div className="border-t border-sand bg-paper/60 p-2 max-h-72 overflow-y-auto">
                <PendingItemsCards
                  items={pending.items}
                  onOpenItem={(it) => {
                    setWaitingOpen(false);
                    onOpenPendingItem(it);
                  }}
                />
              </div>
            )}
          </div>
        </div>
      </div>
    </aside>
  );
}

/**
 * Split-Pane Follow-up & Pending Approvals Modal:
 * Left side lists all follow-up reminders; clicking one opens the follow-up email/details on the right
 * without injecting anything into the chat thread.
 */
export function FollowupSplitPopupModal({
  open,
  items,
  selectedItemId,
  draftStates,
  onSelectItem,
  onClose,
  onDecideDraft,
  onAckVendorReply,
}: {
  open: boolean;
  items: PendingItem[];
  selectedItemId: string | null;
  draftStates: Record<string, VendorEmailDraftApproval>;
  onSelectItem: (itemId: string) => void;
  onClose: () => void;
  onDecideDraft: (
    decisions: {
      approval_id: string;
      decision: "send" | "reject";
      edited_subject?: string;
      edited_body?: string;
    }[]
  ) => Promise<void>;
  onAckVendorReply: (itemId: string) => Promise<void>;
}) {
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const activeItem =
    items.find((it) => it.item_id === selectedItemId) || items[0] || null;
  const activeDraft = activeItem?.draft
    ? draftStates[activeItem.draft.approval_id] || activeItem.draft
    : null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Follow-up Reminders and Email Approvals"
      data-testid="followup-split-popup-modal"
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
    >
      <div
        className="absolute inset-0 bg-navy/55 backdrop-blur-[2px]"
        onClick={onClose}
      />
      <div className="relative z-10 flex h-[82vh] max-h-[760px] w-full max-w-5xl flex-col overflow-hidden rounded-panel border border-sand bg-beige shadow-elevated">
        {/* Top Modal Header */}
        <div className="flex items-center justify-between border-b border-sand bg-navy px-5 py-3.5 text-white shrink-0">
          <div className="flex items-center gap-2.5">
            <Mail className="h-4 w-4 text-gold" />
            <div>
              <p className="text-[10px] font-mono uppercase tracking-[0.14em] text-gold">
                Follow-Up Reminders &amp; Outreach
              </p>
              <h2 className="font-heading text-base font-bold text-white">
                Waiting for You ({items.length})
              </h2>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close follow-up pop-up"
            className="flex h-8 w-8 items-center justify-center rounded-control text-white/75 hover:bg-white/10 hover:text-white cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Two-Column Split Body: Left = Follow-up Reminders List | Right = Selected Email/Reply */}
        <div className="flex flex-1 min-h-0 flex-col md:flex-row">
          {/* Left Pane: Follow-up Reminders List */}
          <div
            data-testid="followup-popup-left-list"
            className="w-full md:w-[340px] shrink-0 overflow-y-auto border-b md:border-b-0 md:border-r border-sand bg-paper p-3 space-y-2 max-h-[38vh] md:max-h-none"
          >
            <p className="px-1 text-[10.5px] font-semibold uppercase tracking-wider text-ink-muted">
              Follow-Up Reminders ({items.length})
            </p>
            {items.length === 0 ? (
              <div className="rounded-card border border-sand bg-white p-4 text-center text-xs text-ink-muted">
                <CheckCircle2 className="mx-auto mb-1.5 h-4 w-4 text-status-success" />
                All follow-up reminders are cleared.
              </div>
            ) : (
              items.map((item) => {
                const isSelected = activeItem?.item_id === item.item_id;
                return (
                  <button
                    key={item.item_id}
                    type="button"
                    onClick={() => onSelectItem(item.item_id)}
                    data-testid={`followup-left-item-${item.item_id}`}
                    className={`w-full rounded-card border p-3 text-left transition-colors cursor-pointer ${
                      isSelected
                        ? "border-navy bg-white ring-1 ring-navy/20 shadow-soft border-l-[3px] border-l-navy"
                        : "border-sand bg-white/80 hover:bg-white border-l-[3px] border-l-gold"
                    }`}
                  >
                    <p className="text-[10.5px] font-semibold text-gold-ink">
                      {item.item_id.startsWith("BGA-")
                        ? "Budget increase reminder"
                        : item.kind === "vendor_reply"
                        ? "Vendor reply arrived"
                        : "Needs your approval"}
                    </p>
                    <p className="mt-0.5 text-xs font-semibold text-navy leading-snug">
                      {item.title}
                    </p>
                    <p className="mt-1 text-[11px] text-ink-muted line-clamp-2">
                      {item.summary}
                    </p>
                  </button>
                );
              })
            )}
          </div>

          {/* Right Pane: Selected Follow-up Email Draft or Reply */}
          <div
            data-testid="followup-popup-right-detail"
            className="flex-1 overflow-y-auto bg-beige p-5 space-y-4"
          >
            {!activeItem ? (
              <div className="flex h-full items-center justify-center text-sm text-ink-muted">
                Select a follow-up reminder on the left to view and send its email.
              </div>
            ) : activeDraft ? (
              <div className="space-y-4">
                <div className="rounded-card border border-sand bg-paper px-4 py-3">
                  <p className="text-[11px] font-semibold uppercase tracking-wider text-gold-ink">
                    Follow-Up Details · {activeItem.material_id || activeDraft.material_id}
                  </p>
                  <h3 className="mt-0.5 font-heading text-sm font-bold text-navy">
                    {activeItem.title}
                  </h3>
                  <p className="mt-1 text-xs text-ink-muted leading-relaxed">
                    {activeItem.summary}
                  </p>
                </div>

                <VendorApprovalCard
                  key={activeDraft.approval_id}
                  draft={activeDraft}
                  onDecide={onDecideDraft}
                />

                {activeItem.citations && activeItem.citations.length > 0 && (
                  <div className="space-y-1.5 pt-1">
                    <p className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
                      Supporting Citations
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                      {activeItem.citations.map((cit, idx) => (
                        <SourceChip key={cit.id || idx} citation={cit} compact />
                      ))}
                    </div>
                  </div>
                )}
              </div>
            ) : activeItem.kind === "vendor_reply" && activeItem.reply_email ? (
              <div className="rounded-card border border-sand bg-white p-5 shadow-soft space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-sand pb-3">
                  <div>
                    <p className="text-[11px] font-semibold uppercase tracking-wider text-gold-ink">
                      Vendor Reply Arrived · {activeItem.vendor_name || "Vendor"}
                    </p>
                    <h3 className="mt-0.5 font-heading text-base font-bold text-navy">
                      {activeItem.reply_email.subject || activeItem.title}
                    </h3>
                  </div>
                  <button
                    type="button"
                    onClick={() => void onAckVendorReply(activeItem.item_id)}
                    className="btn-primary px-3 py-1.5 text-xs cursor-pointer"
                  >
                    Mark as Reviewed
                  </button>
                </div>
                {activeItem.replan_summary && (
                  <p className="rounded-control border border-sand bg-paper p-3 text-xs text-navy">
                    {activeItem.replan_summary}
                  </p>
                )}
                {activeItem.reply_email.body && (
                  <div className="rounded-control border border-sand bg-beige/40 p-3 text-xs whitespace-pre-wrap text-ink leading-relaxed">
                    {activeItem.reply_email.body}
                  </div>
                )}
              </div>
            ) : (
              <div className="rounded-card border border-sand bg-white p-5 shadow-soft space-y-2">
                <h3 className="font-heading text-base font-bold text-navy">{activeItem.title}</h3>
                <p className="text-xs text-ink leading-relaxed">{activeItem.summary}</p>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
