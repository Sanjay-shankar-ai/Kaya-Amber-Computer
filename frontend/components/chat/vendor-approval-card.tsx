"use client";

import React, { useState } from "react";
import { AlertTriangle, CheckCircle2, Edit3, Mail, Send } from "lucide-react";
import { VendorEmailDraftApproval } from "@/lib/chat-api";
import { cn } from "@/lib/utils";
import { StatusChip, confidenceWord } from "@/components/ui-primitives";

export function VendorApprovalCard({
  draft,
  onDecide,
}: {
  draft: VendorEmailDraftApproval;
  onDecide: (
    decisions: {
      approval_id: string;
      decision: "send" | "reject";
      edited_subject?: string;
      edited_body?: string;
    }[]
  ) => Promise<void>;
}) {
  const [editing, setEditing] = useState(false);
  const [subject, setSubject] = useState(draft.subject);
  const [body, setBody] = useState(draft.body);
  const [busy, setBusy] = useState(false);

  const isPending = draft.status === "PENDING";
  const isMissingContact = draft.missing_contact;
  const confWord = draft.confidence_label || confidenceWord(draft.confidence);

  const submit = async (decision: "send" | "reject") => {
    setBusy(true);
    try {
      await onDecide([
        {
          approval_id: draft.approval_id,
          decision,
          edited_subject: subject,
          edited_body: body,
        },
      ]);
      setEditing(false);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      data-testid={`email-draft-${draft.material_id}`}
      className={cn(
        "rounded-card border border-sand bg-white p-4 shadow-soft",
        isMissingContact || draft.needs_human_review
          ? "border-l-[3px] border-l-status-warning"
          : draft.status === "SENT" || draft.status === "WAITING_REPLY"
          ? "border-l-[3px] border-l-status-success"
          : draft.status === "REJECTED"
          ? "border-l-[3px] border-l-sand-strong opacity-80"
          : "border-l-[3px] border-l-gold"
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <Mail className="h-3.5 w-3.5 text-gold-ink shrink-0" />
            <h4 className="font-heading text-sm font-bold text-navy truncate">
              {draft.vendor_name}
            </h4>
            <span className="font-mono text-[11px] text-ink-muted">
              (vendor {draft.vendor_id})
            </span>
          </div>
          <p className="mt-0.5 text-[11px] text-ink-muted truncate">
            To: {draft.to_email || "Contact email not in dataset"} · For{" "}
            <span className="text-navy font-medium">{draft.material_name}</span>{" "}
            <span className="font-mono">({draft.material_id})</span>
          </p>
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          {isPending && !isMissingContact && (
            <StatusChip label="Needs your approval" tone="warning" />
          )}
          {(draft.status === "SENT" || draft.status === "WAITING_REPLY") && (
            <StatusChip label="Waiting for vendor reply" tone="success" />
          )}
          {draft.status === "REJECTED" && <StatusChip label="Dismissed" tone="neutral" />}
        </div>
      </div>

      {(isMissingContact || draft.human_review_prompt) && (
        <div className="mt-2.5 flex items-start gap-2 rounded-control border border-status-warning/30 bg-status-warning-bg px-3 py-2 text-xs text-status-warning-ink">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{draft.human_review_prompt}</span>
        </div>
      )}

      <p className="mt-2 text-xs text-ink">
        <span className="font-medium text-navy">Reason:</span> {draft.why}
      </p>

      {editing && isPending && !isMissingContact ? (
        <div className="mt-2.5 space-y-2 rounded-control border border-navy/35 bg-paper p-3">
          <div>
            <label className="block text-[11px] font-medium text-navy mb-1">Subject</label>
            <input
              value={subject}
              onChange={(e) => setSubject(e.target.value)}
              className="w-full rounded-control border border-sand bg-white px-2.5 py-1.5 text-xs text-ink focus:border-navy focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-[11px] font-medium text-navy mb-1">Message</label>
            <textarea
              rows={5}
              value={body}
              onChange={(e) => setBody(e.target.value)}
              className="w-full rounded-control border border-sand bg-white p-2.5 text-xs text-ink leading-relaxed focus:border-navy focus:outline-none"
            />
          </div>
        </div>
      ) : (
        <div className="mt-2.5 overflow-hidden rounded-control border border-sand bg-paper divide-y divide-sand/80 text-xs">
          <div className="bg-beige/65 px-3 py-1.5 font-medium text-navy">
            Subject: {subject}
          </div>
          <div className="px-3 py-2 whitespace-pre-wrap text-ink leading-relaxed max-h-36 overflow-y-auto">
            {body}
          </div>
        </div>
      )}

      {isMissingContact ? (
        <div className="mt-3 border-t border-sand pt-2.5 text-xs text-ink-muted">
          Needs human review — no verified email on file for {draft.vendor_name} (vendor{" "}
          <span className="font-mono">{draft.vendor_id}</span>).
        </div>
      ) : isPending ? (
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-sand pt-2.5">
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={busy}
              onClick={() => void submit("send")}
              className="btn-primary px-3.5 py-1.5 text-xs cursor-pointer"
            >
              <Send className="h-3 w-3" />
              <span>{busy ? "Sending..." : "Send"}</span>
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => setEditing((v) => !v)}
              className="btn-secondary px-3 py-1.5 text-xs cursor-pointer"
            >
              <Edit3 className="h-3 w-3" />
              <span>{editing ? "Done" : "Edit"}</span>
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => void submit("reject")}
              className="rounded-control px-2.5 py-1.5 text-xs font-medium text-status-risk hover:bg-status-risk-bg cursor-pointer"
            >
              Reject
            </button>
          </div>
          <span
            title={`${confWord} (${Math.round(draft.confidence * 100)}%)`}
            className="text-[11px] text-ink-muted cursor-help"
          >
            {confWord}
          </span>
        </div>
      ) : draft.status === "SENT" || draft.status === "WAITING_REPLY" ? (
        <div className="mt-3 flex items-center gap-1.5 border-t border-sand pt-2.5 text-xs text-status-success font-medium">
          <CheckCircle2 className="h-3.5 w-3.5" />
          <span>Sent to {draft.vendor_name} · Waiting for vendor reply</span>
        </div>
      ) : (
        <div className="mt-3 border-t border-sand pt-2.5 text-xs text-ink-muted">
          Draft rejected — nothing was sent.
        </div>
      )}
    </div>
  );
}
