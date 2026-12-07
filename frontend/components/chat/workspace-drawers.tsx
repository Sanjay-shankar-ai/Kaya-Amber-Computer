"use client";

import React from "react";
import { Paperclip, X } from "lucide-react";
import { MemoryListResponse, PendingItem, PendingListResponse } from "@/lib/chat-api";
import { MemorySections, PendingItemsCards } from "@/components/chat/right-context-panel";

export function WorkspaceDrawers({
  pendingDrawerOpen,
  pending,
  onClosePending,
  onOpenPendingItem,
  memoryDrawerOpen,
  memory,
  onCloseMemory,
  onUploadClick,
  onAskAboutDoc,
  onDeleteDoc,
}: {
  pendingDrawerOpen: boolean;
  pending: PendingListResponse;
  onClosePending: () => void;
  onOpenPendingItem: (item: PendingItem) => void;
  memoryDrawerOpen: boolean;
  memory: MemoryListResponse;
  onCloseMemory: () => void;
  onUploadClick: () => void;
  onAskAboutDoc: (filename: string) => void;
  onDeleteDoc: (docId: string) => void;
}) {
  return (
    <>
      {/* Passive Pending Items Drawer */}
      {pendingDrawerOpen && (
        <div className="fixed inset-0 z-50 flex justify-end">
          <div
            className="fixed inset-0 bg-navy-deep/35 backdrop-blur-[1px]"
            onClick={onClosePending}
          />
          <aside
            role="dialog"
            aria-modal="true"
            aria-label="Items waiting for you"
            className="relative z-10 flex h-full w-full max-w-[380px] flex-col border-l border-sand bg-beige shadow-elevated"
          >
            <div className="flex items-center justify-between border-b border-sand bg-paper px-5 py-4">
              <div>
                <h2 className="font-heading text-base font-bold text-navy">
                  Waiting for you ({pending.count})
                </h2>
                <p className="text-xs text-ink-muted">
                  Click a reminder to open its follow-up email
                </p>
              </div>
              <button
                type="button"
                onClick={onClosePending}
                aria-label="Close waiting items"
                className="flex h-8 w-8 items-center justify-center rounded-control border border-sand bg-white text-ink-muted hover:text-navy cursor-pointer"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto p-4">
              <PendingItemsCards items={pending.items} onOpenItem={onOpenPendingItem} />
            </div>
          </aside>
        </div>
      )}

      {/* Document & Vendor Contact Memory Drawer */}
      {memoryDrawerOpen && (
        <div className="fixed inset-0 z-50 flex justify-end">
          <div
            className="fixed inset-0 bg-navy-deep/35 backdrop-blur-[1px]"
            onClick={onCloseMemory}
          />
          <aside
            role="dialog"
            aria-modal="true"
            aria-label="Memorized documents and vendor contacts"
            className="relative z-10 flex h-full w-full max-w-[440px] flex-col border-l border-sand bg-beige shadow-elevated"
          >
            <div className="flex items-center justify-between border-b border-sand bg-paper px-5 py-4">
              <div>
                <h2 className="font-heading text-base font-bold text-navy">
                  Document &amp; Vendor Memory
                </h2>
                <p className="text-xs text-ink-muted">
                  {memory.documents_count} doc(s) · {memory.contacts_count} saved vendor contact(s)
                </p>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={onUploadClick}
                  className="btn-primary px-3 py-1.5 text-xs cursor-pointer"
                >
                  <Paperclip className="h-3.5 w-3.5 text-gold" />
                  <span>Upload</span>
                </button>
                <button
                  type="button"
                  onClick={onCloseMemory}
                  aria-label="Close document memory"
                  className="flex h-8 w-8 items-center justify-center rounded-control border border-sand bg-white text-ink-muted hover:text-navy cursor-pointer"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>

            <div className="flex-1 overflow-y-auto p-4">
              <MemorySections
                memory={memory}
                onAskAboutDoc={onAskAboutDoc}
                onDeleteDoc={onDeleteDoc}
              />
            </div>
          </aside>
        </div>
      )}
    </>
  );
}
