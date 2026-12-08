"use client";

import React, { useMemo, useState } from "react";
import {
  Check,
  MessageSquare,
  MoreHorizontal,
  PanelLeftClose,
  PanelLeftOpen,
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

export function HistorySidebar({
  conversations,
  activeId,
  collapsed,
  onToggleCollapse,
  onNewChat,
  onSelect,
  onPrefetch,
  onRename,
  onDelete,
  mobileDrawer = false,
  onCloseMobile,
}: {
  conversations: ConversationRecord[];
  activeId: string | null;
  collapsed: boolean;
  onToggleCollapse: () => void;
  onNewChat: () => void;
  onSelect: (id: string) => void;
  onPrefetch?: (id: string) => void;
  onRename: (id: string, title: string) => Promise<void>;
  onDelete: (id: string) => Promise<void>;
  mobileDrawer?: boolean;
  onCloseMobile?: () => void;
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

  if (!mobileDrawer && collapsed) {
    return (
      <aside
        aria-label="Chat history rail"
        className="hidden lg:flex w-12 shrink-0 flex-col items-center gap-3 border-r border-sand bg-paper py-3"
      >
        <button
          type="button"
          onClick={onToggleCollapse}
          title="Expand chat history"
          aria-label="Expand chat history"
          className="flex h-8 w-8 items-center justify-center rounded-control border border-sand bg-white text-ink-muted hover:border-navy/40 hover:text-navy cursor-pointer"
        >
          <PanelLeftOpen className="h-4 w-4" />
        </button>
        <button
          type="button"
          onClick={onNewChat}
          title="New chat"
          aria-label="New chat"
          className="flex h-8 w-8 items-center justify-center rounded-control bg-navy text-white hover:bg-navy-hover cursor-pointer"
        >
          <Plus className="h-4 w-4" />
        </button>
      </aside>
    );
  }

  return (
    <aside
      aria-label="Chat history"
      className={cn(
        "flex h-full flex-col border-r border-sand bg-paper",
        mobileDrawer ? "w-[280px] max-w-[85vw]" : "w-[260px] shrink-0"
      )}
    >
      {/* Top Row: New Chat + Collapse/Close */}
      <div className="flex items-center gap-2 border-b border-sand p-3">
        <button
          type="button"
          onClick={() => {
            onNewChat();
            onCloseMobile?.();
          }}
          className="btn-primary flex-1 justify-center px-3 py-2 text-xs cursor-pointer"
        >
          <Plus className="h-3.5 w-3.5 text-gold" />
          <span>New chat</span>
        </button>
        {mobileDrawer ? (
          <button
            type="button"
            onClick={onCloseMobile}
            aria-label="Close history drawer"
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-control border border-sand bg-white text-ink-muted hover:text-navy cursor-pointer"
          >
            <X className="h-4 w-4" />
          </button>
        ) : (
          <button
            type="button"
            onClick={onToggleCollapse}
            title="Collapse sidebar"
            aria-label="Collapse chat history"
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-control border border-sand bg-white text-ink-muted hover:border-navy/40 hover:text-navy cursor-pointer"
          >
            <PanelLeftClose className="h-4 w-4" />
          </button>
        )}
      </div>

      {/* Grouped Past Conversations */}
      <div className="flex-1 overflow-y-auto p-2.5 space-y-4">
        {groups.length === 0 ? (
          <div className="rounded-control border border-dashed border-sand bg-beige/60 p-4 text-center text-xs text-ink-muted">
            Your past conversations will appear here automatically.
          </div>
        ) : (
          groups.map((group) => (
            <div key={group.label}>
              <p className="px-2 pb-1.5 text-[11px] font-semibold text-ink-muted">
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
                          : "text-navy hover:bg-beige"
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
                              onSelect(conv.conversation_id);
                              onCloseMobile?.();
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
                              <p className="truncate font-medium">{conv.title}</p>
                              <p
                                className={cn(
                                  "text-[10px]",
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
                              setMenuOpenId((prev) =>
                                prev === conv.conversation_id ? null : conv.conversation_id
                              );
                            }}
                            aria-label={`Options for ${conv.title}`}
                            className={cn(
                              "flex h-6 w-6 shrink-0 items-center justify-center rounded transition-opacity cursor-pointer",
                              isActive
                                ? "text-beige/80 hover:bg-white/15 hover:text-white"
                                : "text-ink-muted opacity-0 group-hover:opacity-100 focus:opacity-100 hover:bg-sand/50 hover:text-navy"
                            )}
                          >
                            <MoreHorizontal className="h-3.5 w-3.5" />
                          </button>
                        </>
                      )}

                      {menuOpenId === conv.conversation_id && (
                        <div
                          role="menu"
                          className="absolute right-2 top-9 z-30 w-32 rounded-control border border-sand bg-white p-1 shadow-elevated text-navy"
                        >
                          <button
                            type="button"
                            role="menuitem"
                            onClick={() => startRename(conv)}
                            className="flex w-full items-center gap-2 rounded px-2.5 py-1.5 text-left text-xs hover:bg-beige cursor-pointer"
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
                            className="flex w-full items-center gap-2 rounded px-2.5 py-1.5 text-left text-xs text-status-risk hover:bg-status-risk-bg cursor-pointer"
                          >
                            <Trash2 className="h-3 w-3" />
                            <span>Delete</span>
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          ))
        )}
      </div>

      {/* Quiet Footer Note */}
      <div className="border-t border-sand px-3 py-2.5 text-[11px] text-ink-muted">
        Saved automatically on server
      </div>
    </aside>
  );
}
