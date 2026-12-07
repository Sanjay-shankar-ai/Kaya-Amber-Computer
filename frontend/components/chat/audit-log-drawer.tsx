"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  CheckCircle2,
  Database,
  Download,
  FileText,
  History,
  RefreshCw,
  Search,
  X,
} from "lucide-react";
import { AuditLogEntry, AuditLogResponse, chatApi } from "@/lib/chat-api";

type CategoryFilter = "meaningful" | "all" | "chat" | "floor" | "approval" | "report" | "budget" | "system";

function statusTone(status: string): string {
  const s = (status || "").toUpperCase();
  if (s === "EXECUTED" || s === "SENT" || s === "APPROVED") {
    return "bg-status-success-bg text-status-success border-status-success/30";
  }
  if (s === "REJECTED" || s === "FAILED" || s === "ERROR") {
    return "bg-status-risk-bg text-status-risk border-status-risk/30";
  }
  return "bg-status-warning-bg text-gold-ink border-gold/40";
}

function formatUtcShort(iso: string): string {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleString([], {
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });
  } catch {
    return iso.slice(0, 19);
  }
}

export function AuditLogDrawer({
  open,
  sessionId,
  onClose,
}: {
  open: boolean;
  sessionId: string;
  onClose: () => void;
}) {
  const [data, setData] = useState<AuditLogResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [category, setCategory] = useState<CategoryFilter>("meaningful");
  const [search, setSearch] = useState("");
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [downloadingFmt, setDownloadingFmt] = useState<"md" | "csv" | "json" | null>(null);

  const loadAudit = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await chatApi.fetchAuditLog(sessionId, "all");
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load audit log.");
    } finally {
      setLoading(false);
    }
  }, [sessionId]);

  useEffect(() => {
    if (open) {
      void loadAudit();
    }
  }, [open, loadAudit]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const filteredEntries = useMemo(() => {
    const entries = data?.entries || [];
    const q = search.trim().toLowerCase();
    return entries.filter((e: AuditLogEntry) => {
      if (category === "meaningful" && e.action_type === "state_recovered") return false;
      if (category !== "meaningful" && category !== "all" && e.category !== category) return false;
      if (!q) return true;
      const hay = `${e.log_id} ${e.actor} ${e.action_type} ${e.status} ${e.summary} ${e.job_id}`.toLowerCase();
      return hay.includes(q);
    });
  }, [data, category, search]);

  const handleDownload = async (fmt: "md" | "csv" | "json") => {
    if (downloadingFmt) return;
    setDownloadingFmt(fmt);
    try {
      await chatApi.downloadAuditLog(fmt, sessionId, "all");
    } finally {
      setDownloadingFmt(null);
    }
  };

  if (!open) return null;

  const db = data?.storage.database;
  const docs = data?.storage.documents;

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <div
        className="fixed inset-0 bg-navy-deep/35 backdrop-blur-[1px]"
        onClick={onClose}
      />
      <aside
        role="dialog"
        aria-modal="true"
        aria-label="Persistent Audit Log and Database Storage"
        data-testid="audit-log-drawer"
        className="relative z-10 flex h-full w-full max-w-[540px] flex-col border-l border-sand bg-beige shadow-elevated"
      >
        {/* Header */}
        <div className="flex items-center justify-between border-b border-sand bg-paper px-5 py-4">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <History className="h-4 w-4 text-gold-ink shrink-0" />
              <h2 className="font-heading text-base font-bold text-navy truncate">
                Audit Log &amp; Storage Proof
              </h2>
            </div>
            <p className="mt-0.5 text-xs text-ink-muted">
              {db ? db.engine : "PostgreSQL 17 (Supabase)"} + append-only JSONL &amp; Markdown documents
            </p>
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => void loadAudit()}
              disabled={loading}
              title="Refresh audit log"
              className="flex h-8 w-8 items-center justify-center rounded-control border border-sand bg-white text-ink-muted hover:text-navy cursor-pointer disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close audit log"
              className="flex h-8 w-8 items-center justify-center rounded-control border border-sand bg-white text-ink-muted hover:text-navy cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="flex-1 overflow-y-auto p-4 space-y-4">
          {error && (
            <div className="rounded-control border border-status-risk/30 bg-status-risk-bg p-3 text-xs text-status-risk">
              {error}
            </div>
          )}

          {/* Database & Persistent Document Cards */}
          {db && docs && (
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="rounded-card border border-sand bg-white p-3.5 shadow-soft space-y-1.5">
                <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-gold-ink">
                  <Database className="h-3.5 w-3.5" />
                  <span>Database Engine</span>
                </div>
                <p className="font-heading text-sm font-bold text-navy">{db.engine}</p>
                <p className="font-mono text-[10.5px] text-ink-muted break-all">
                  {db.state_db_path}
                </p>
                <p className="text-[11px] text-ink">
                  <strong>{db.total_tables}</strong> tables ·{" "}
                  <strong>{db.total_rows}</strong> total rows
                </p>
                <div className="flex flex-wrap gap-1 pt-1">
                  {db.tables
                    .filter((t) => t.rows > 0)
                    .slice(0, 6)
                    .map((t) => (
                      <span
                        key={t.name}
                        className="rounded bg-beige px-1.5 py-0.5 font-mono text-[10px] text-navy"
                      >
                        {t.name}:{t.rows}
                      </span>
                    ))}
                </div>
              </div>

              <div className="rounded-card border border-sand bg-white p-3.5 shadow-soft space-y-1.5">
                <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-gold-ink">
                  <FileText className="h-3.5 w-3.5" />
                  <span>Audit Documents</span>
                </div>
                <p className="font-mono text-[10.5px] text-navy break-all">
                  {docs.audit_markdown_path}
                </p>
                <p className="font-mono text-[10.5px] text-ink-muted break-all">
                  {docs.jsonl_path} ({docs.jsonl_entries} lines)
                </p>
                <div className="flex flex-wrap gap-1.5 pt-1.5">
                  {(["md", "csv", "json"] as const).map((fmt) => (
                    <button
                      key={fmt}
                      type="button"
                      disabled={Boolean(downloadingFmt)}
                      onClick={() => void handleDownload(fmt)}
                      data-testid={`download-audit-${fmt}-btn`}
                      className="inline-flex items-center gap-1 rounded-control border border-navy/25 bg-beige px-2 py-1 text-[11px] font-semibold text-navy hover:bg-sand/50 cursor-pointer disabled:opacity-50"
                    >
                      <Download className="h-3 w-3 text-gold-ink" />
                      <span>
                        {downloadingFmt === fmt ? "..." : `.${fmt.toUpperCase()}`}
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            </div>
          )}

          {/* Filter & Search Bar */}
          <div className="space-y-2 rounded-card border border-sand bg-paper p-3">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-ink-muted" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search actions, actors, IDs..."
                className="w-full rounded-control border border-sand bg-white py-1.5 pl-8 pr-3 text-xs text-ink placeholder:text-ink-muted focus:border-navy/50 focus:outline-none"
              />
            </div>
            <div className="flex flex-wrap gap-1.5">
              {(
                [
                  { id: "meaningful", label: "Key Events" },
                  { id: "all", label: "All Raw Logs" },
                  { id: "chat", label: "Chat" },
                  { id: "floor", label: "Floors" },
                  { id: "approval", label: "Emails" },
                  { id: "report", label: "Reports" },
                  { id: "budget", label: "Budget" },
                ] as const
              ).map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setCategory(tab.id)}
                  className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium cursor-pointer transition-colors ${
                    category === tab.id
                      ? "bg-navy text-white"
                      : "border border-sand bg-white text-ink-muted hover:text-navy"
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          </div>

          {/* Chronological Audit Events */}
          <div className="space-y-2">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-ink-muted">
              Showing {filteredEntries.length} event(s)
            </p>
            {filteredEntries.length === 0 ? (
              <div className="rounded-card border border-dashed border-sand bg-white p-4 text-center text-xs text-ink-muted">
                <CheckCircle2 className="mx-auto mb-1 h-4 w-4 text-status-success" />
                No matching audit entries found.
              </div>
            ) : (
              filteredEntries.map((entry) => {
                const isOpen = expandedId === entry.log_id;
                return (
                  <div
                    key={entry.log_id}
                    className="rounded-card border border-sand bg-white p-3 shadow-soft text-xs space-y-1.5"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="font-mono text-[10.5px] font-semibold text-navy">
                            #{entry.log_id}
                          </span>
                          <span className="rounded bg-beige px-1.5 py-0.5 font-mono text-[10px] text-navy">
                            {entry.action_type}
                          </span>
                          <span
                            className={`rounded-full border px-1.5 py-0.5 text-[10px] font-semibold ${statusTone(
                              entry.status
                            )}`}
                          >
                            {entry.status}
                          </span>
                        </div>
                        <p className="mt-1 text-xs font-medium text-navy leading-snug">
                          {entry.summary}
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={() => setExpandedId(isOpen ? null : entry.log_id)}
                        className="shrink-0 text-[10.5px] font-semibold text-gold-ink hover:underline cursor-pointer"
                      >
                        {isOpen ? "Hide JSON" : "JSON"}
                      </button>
                    </div>

                    <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[10.5px] text-ink-muted">
                      <span>{formatUtcShort(entry.timestamp)}</span>
                      <span>Day {entry.simulated_day}</span>
                      <span>Actor: {entry.actor}</span>
                      {entry.cost_inr > 0 && <span>Cost: ₹{entry.cost_inr.toFixed(2)}</span>}
                    </div>

                    {isOpen && (
                      <pre className="mt-2 max-h-44 overflow-auto rounded-control border border-sand bg-paper p-2 font-mono text-[10px] text-ink">
                        {JSON.stringify(
                          {
                            job_id: entry.job_id,
                            idempotency_key: entry.idempotency_key,
                            approval_id: entry.approval_id,
                            request: entry.request,
                            response: entry.response,
                          },
                          null,
                          2
                        )}
                      </pre>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>
      </aside>
    </div>
  );
}
