"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Check,
  ChevronDown,
  History,
  MessageSquare,
  MoreHorizontal,
  Pencil,
  Plus,
  Trash2,
  X,
} from "lucide-react";
import { ConversationRecord } from "@/lib/chat-api";
import { cn } from "@/lib/utils";

function formatShortTime(iso: string): string {
  try {
    const d = new Date(iso);
    const now = new Date();
    const sameDay =
      d.getFullYear() === now.getFullYear() &&
      d.getMonth() === now.getMonth() &&
      d.getDate() === now.getDate();
    if (sameDay) {
      return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    }
    const dd = String(d.getDate()).padStart(2, "0");
    const mm = String(d.getMonth() + 1).padStart(2, "0");
    return `${dd}-${mm}`;
  } catch {
    return "";
  }
}

function groupConversations(items: ConversationRecord[]): {
  label: "Today" | "Yesterday" | "Earlier";
  items: ConversationRecord[];
}[] {
  const now = new Date();
  const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const startYesterday = startToday - 86_400_000;

  const today: ConversationRecord[] = [];
  const yesterday: ConversationRecord[] = [];
  const earlier: ConversationRecord[] = [];

  for (const c of items) {
    const ts = new Date(c.updated_at || c.created_at).getTime();
    if (ts >= startToday) {
      today.push(c);
    } else if (ts >= startYesterday) {
      yesterday.push(c);
    } else {
      earlier.push(c);
    }
  }

  return (
    [
      { label: "Today" as const, items: today },
      { label: "Yesterday" as const, items: yesterday },
      { label: "Earlier" as const, items: earlier },
    ] as const
  ).filter((g) => g.items.length > 0);
}

/** Shared grouped conversation history list used by both the dropdown and dedicated left sidebar. */
function ConversationListBody({
  conversations,
  activeId,
  onSelect,
  onPrefetch,
  onRename,
  onDelete,
  onAfterSelect,
}: {
  conversations: ConversationRecord[];
  activeId: string | null;
  onSelect: (id: string) => void;
  onPrefetch?: (id: string) => void;
  onRename: (id: string, title: string) => Promise<void>;
  onDelete: (id: string) => Promise<void>;
  onAfterSelect?: () => void;
}) {
  const [menuOpenId, setMenuOpenId] = useState<string | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editValue, setEditValue] = useState("");
  const groups = useMemo(() => groupConversations(conversations), [conversations]);

  const startRename = (conv: ConversationRecord) => {
    setMenuOpenId(null);
    setEditingId(conv.conversation_id);
    setEditValue(conv.title);
  };

  const commitRename = async () => {
    if (!editingId) return;
    const trimmed = editValue.trim();
    if (trimmed) {
      await onRename(editingId, trimmed);
    }
    setEditingId(null);
  };

  if (groups.length === 0) {
    return (
      <div className="rounded-control border border-dashed border-sand bg-beige/50 p-4 text-center text-xs text-ink-muted">
        Your past conversations will appear here automatically.
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {groups.map((group) => (
        <div key={group.label}>
          <p className="px-2 pb-1 text-[10px] font-semibold uppercase tracking-wider text-ink-muted">
            {group.label}
          </p>
          <div className="space-y-1">
            {group.items.map((conv) => {
              const isActive = conv.conversation_id === activeId;
              const isEditing = editingId === conv.conversation_id;

              return (
                <div
                  key={conv.conversation_id}
                  className={cn(
                    "group relative flex items-center gap-1.5 rounded-control px-2.5 py-2 text-xs transition-colors",
                    isActive
                      ? "bg-navy text-white shadow-soft"
                      : "text-navy hover:bg-white/80"
                  )}
                >
                  {isEditing ? (
                    <div className="flex flex-1 items-center gap-1">
                      <input
                        value={editValue}
                        autoFocus
                        onChange={(e) => setEditValue(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") void commitRename();
                          if (e.key === "Escape") setEditingId(null);
                        }}
                        aria-label="Rename conversation"
                        className="w-full rounded border border-gold bg-white px-2 py-0.5 text-xs text-navy focus:outline-none"
                      />
                      <button
                        type="button"
                        onClick={() => void commitRename()}
                        aria-label="Save name"
                        className="rounded p-1 text-status-success hover:bg-white/20 cursor-pointer"
                      >
                        <Check className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        onClick={() => setEditingId(null)}
                        aria-label="Cancel rename"
                        className="rounded p-1 text-ink-muted hover:bg-white/20 cursor-pointer"
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ) : (
                    <>
                      <button
                        type="button"
                        onMouseEnter={() => onPrefetch?.(conv.conversation_id)}
                        onFocus={() => onPrefetch?.(conv.conversation_id)}
                        onClick={() => {
                          setMenuOpenId(null);
                          onSelect(conv.conversation_id);
                          onAfterSelect?.();
                        }}
                        className="flex flex-1 min-w-0 items-center gap-2 text-left cursor-pointer"
                      >
                        <MessageSquare
                          className={cn(
                            "h-3.5 w-3.5 shrink-0",
                            isActive ? "text-gold" : "text-ink-muted"
                          )}
                        />
                        <div className="min-w-0 flex-1">
                          <p className="truncate font-medium leading-tight">{conv.title}</p>
                          <p
                            className={cn(
                              "mt-0.5 text-[10px]",
                              isActive ? "text-beige/75" : "text-ink-muted"
                            )}
                          >
                            {formatShortTime(conv.updated_at || conv.created_at)}
                          </p>
                        </div>
                      </button>

                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          setMenuOpenId((cur) =>
                            cur === conv.conversation_id ? null : conv.conversation_id
                          );
                        }}
                        aria-label="Conversation actions"
                        className={cn(
                          "rounded p-1 opacity-75 transition-opacity hover:opacity-100 cursor-pointer",
                          isActive
                            ? "text-beige hover:bg-white/15"
                            : "text-ink-muted hover:bg-sand/50"
                        )}
                      >
                        <MoreHorizontal className="h-3.5 w-3.5" />
                      </button>

                      {menuOpenId === conv.conversation_id && (
                        <div
                          role="menu"
                          className="absolute right-2 top-9 z-30 w-32 rounded-control border border-sand bg-white py-1 text-xs text-navy shadow-elevated"
                        >
                          <button
                            type="button"
                            role="menuitem"
                            onClick={() => startRename(conv)}
                            className="flex w-full items-center gap-2 px-3 py-1.5 text-left hover:bg-beige cursor-pointer"
                          >
                            <Pencil className="h-3 w-3 text-gold-ink" />
                            <span>Rename</span>
                          </button>
                          <button
                            type="button"
                            role="menuitem"
                            onClick={() => {
                              setMenuOpenId(null);
                              void onDelete(conv.conversation_id);
                            }}
                            className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-status-risk hover:bg-status-risk-bg cursor-pointer"
                          >
                            <Trash2 className="h-3 w-3" />
                            <span>Delete</span>
                          </button>
                        </div>
                      )}
                    </>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      ))}
    </div>
  );
}

/**
 * Compact top-of-conversation dropdown bar (used in Workspace /chat right pane).
 */
export function ConversationTopBar({
  conversations,
  activeId,
  onNewChat,
  onSelect,
  onPrefetch,
  onRename,
  onDelete,
}: {
  conversations: ConversationRecord[];
  activeId: string | null;
  onNewChat: () => void;
  onSelect: (id: string) => void;
  onPrefetch?: (id: string) => void;
  onRename: (id: string, title: string) => Promise<void>;
  onDelete: (id: string) => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);

  const activeConv = useMemo(
    () => conversations.find((c) => c.conversation_id === activeId) || null,
    [conversations, activeId]
  );

  useEffect(() => {
    if (!open) return;
    const onDocClick = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDocClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div
      ref={containerRef}
      className="relative z-20 flex items-center justify-between gap-2 border-b border-sand bg-beige/75 px-3.5 py-2.5"
    >
      <div className="flex min-w-0 flex-1 items-center gap-2">
        <span className="inline-flex shrink-0 items-center gap-1.5 font-heading text-xs font-bold tracking-tight text-navy">
          <span className="h-2 w-2 rounded-full bg-gold" aria-hidden="true" />
          <span>Chat</span>
        </span>

        <span className="text-sand-strong select-none" aria-hidden="true">
          /
        </span>

        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          aria-haspopup="listbox"
          data-testid="conversation-switcher-btn"
          title="Switch or manage saved conversations"
          className={cn(
            "group flex min-w-0 max-w-full flex-1 items-center justify-between gap-1.5 rounded-control border px-2.5 py-1.5 text-left text-xs transition-colors cursor-pointer",
            open
              ? "border-navy/50 bg-white text-navy shadow-soft"
              : "border-sand bg-white/90 text-navy hover:border-navy/35 hover:bg-white"
          )}
        >
          <span className="flex min-w-0 items-center gap-1.5 truncate">
            <History className="h-3.5 w-3.5 shrink-0 text-gold-ink" />
            <span className="truncate font-medium">
              {activeConv ? activeConv.title : "New conversation"}
            </span>
          </span>
          <span className="flex shrink-0 items-center gap-1 text-[10px] text-ink-muted">
            {conversations.length > 0 && (
              <span className="rounded-full bg-beige px-1.5 py-0.5 font-mono text-[10px] text-navy">
                {conversations.length}
              </span>
            )}
            <ChevronDown
              className={cn(
                "h-3.5 w-3.5 transition-transform duration-150",
                open && "rotate-180"
              )}
            />
          </span>
        </button>
      </div>

      <button
        type="button"
        onClick={() => {
          setOpen(false);
          onNewChat();
        }}
        data-testid="new-chat-btn"
        title="Start a fresh conversation"
        className="btn-primary shrink-0 px-3 py-1.5 text-xs whitespace-nowrap cursor-pointer"
      >
        <Plus className="h-3.5 w-3.5 text-gold" />
        <span>New chat</span>
      </button>

      {open && (
        <div
          role="listbox"
          aria-label="Past conversations"
          className="absolute left-3 right-3 top-full mt-1.5 z-40 max-h-[65vh] overflow-hidden rounded-card border border-sand bg-paper shadow-elevated flex flex-col"
        >
          <div className="flex items-center justify-between border-b border-sand bg-beige/60 px-3.5 py-2 text-[11px] text-ink-muted">
            <span className="font-semibold text-navy">Saved conversations</span>
            <span>Saved automatically on server</span>
          </div>
          <div className="flex-1 overflow-y-auto p-2">
            <ConversationListBody
              conversations={conversations}
              activeId={activeId}
              onSelect={onSelect}
              onPrefetch={onPrefetch}
              onRename={onRename}
              onDelete={onDelete}
              onAfterSelect={() => setOpen(false)}
            />
          </div>
        </div>
      )}
    </div>
  );
}

/**
 * Full-height left Chat History sidebar (used on dedicated /chatbot page).
 */
export function ConversationHistorySidebar({
  conversations,
  activeId,
  onNewChat,
  onSelect,
  onPrefetch,
  onRename,
  onDelete,
  onCloseMobile,
}: {
  conversations: ConversationRecord[];
  activeId: string | null;
  onNewChat: () => void;
  onSelect: (id: string) => void;
  onPrefetch?: (id: string) => void;
  onRename: (id: string, title: string) => Promise<void>;
  onDelete: (id: string) => Promise<void>;
  onCloseMobile?: () => void;
}) {
  return (
    <aside
      aria-label="Chat history sidebar"
      data-testid="chatbot-history-sidebar"
      className="flex h-full w-full flex-col border-r border-sand bg-beige/75"
    >
      <div className="flex items-center justify-between gap-2 border-b border-sand bg-paper px-3 py-3">
        <div className="flex items-center gap-1.5 min-w-0">
          <History className="h-4 w-4 shrink-0 text-gold-ink" />
          <span className="font-heading text-sm font-bold text-navy whitespace-nowrap">
            Chat History
          </span>
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          <button
            type="button"
            onClick={() => {
              onNewChat();
              onCloseMobile?.();
            }}
            data-testid="sidebar-new-chat-btn"
            className="btn-primary px-2.5 py-1.5 text-xs whitespace-nowrap cursor-pointer"
          >
            <Plus className="h-3.5 w-3.5 text-gold" />
            <span>New chat</span>
          </button>
          {onCloseMobile && (
            <button
              type="button"
              onClick={onCloseMobile}
              aria-label="Close history"
              className="flex h-7 w-7 items-center justify-center rounded-control border border-sand bg-white text-ink-muted hover:text-navy cursor-pointer lg:hidden"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-2.5">
        <ConversationListBody
          conversations={conversations}
          activeId={activeId}
          onSelect={onSelect}
          onPrefetch={onPrefetch}
          onRename={onRename}
          onDelete={onDelete}
          onAfterSelect={onCloseMobile}
        />
      </div>
    </aside>
  );
}
