"use client";

import React from "react";
import { cn } from "@/lib/utils";
import { SourceRef } from "@/lib/types";

export function normCitation(c: any, idx: number): SourceRef {
  return {
    id: c.id || `${c.document}-${c.locator}-${idx}`,
    source_type: c.source_type || "json",
    document: c.document || "project.json",
    locator: c.locator || "",
    excerpt: c.excerpt || "",
    verified: c.verified !== false,
  };
}

/** Render **bold** and `code` spans plus clean inline ID tags like (MAT-013) without raw markdown noise */
export function renderRichInline(text: string): React.ReactNode[] {
  const tokens = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return tokens.map((tok, i) => {
    if (tok.startsWith("**") && tok.endsWith("**") && tok.length > 4) {
      return (
        <strong key={i} className="font-semibold text-navy">
          {tok.slice(2, -2)}
        </strong>
      );
    }
    if (tok.startsWith("`") && tok.endsWith("`") && tok.length > 2) {
      return (
        <code
          key={i}
          className="mx-0.5 rounded border border-sand bg-paper px-1 py-0.5 font-mono text-[11px] text-navy"
        >
          {tok.slice(1, -1)}
        </code>
      );
    }
    const codeParts = tok.split(/(\((?:vendor\s+)?(?:MAT|VND|BID|SUB|PO|EML|FLR|PKG|SPEC)-[A-Z0-9-]+\))/gi);
    return (
      <React.Fragment key={i}>
        {codeParts.map((part, j) =>
          /^\((?:vendor\s+)?(?:MAT|VND|BID|SUB|PO|EML|FLR|PKG|SPEC)-[A-Z0-9-]+\)$/i.test(part) ? (
            <span
              key={j}
              className="mx-0.5 inline-block rounded border border-sand/90 bg-white px-1.5 py-0.5 font-mono text-[10.5px] font-medium text-navy/85 align-baseline"
            >
              {part.slice(1, -1)}
            </span>
          ) : (
            <React.Fragment key={j}>{part}</React.Fragment>
          )
        )}
      </React.Fragment>
    );
  });
}

type StructuredBlock =
  | { kind: "heading"; text: string }
  | { kind: "list"; ordered: boolean; items: { index?: string; raw: string }[] }
  | { kind: "paragraph"; text: string; isLead?: boolean };

function parseStructuredBlocks(rawText: string): StructuredBlock[] {
  if (!rawText) return [];
  const normalized = rawText
    .replace(/[•\u2022]\s*(?=\d[\d,.]*)/g, "₹")
    .replace(/\\n/g, "\n")
    .replace(/([.:;])\s+-\s+(?=[A-Z0-9*₹(])/g, (_m, p1) => `${p1}\n- `)
    .replace(/\r\n/g, "\n");

  const lines = normalized
    .split("\n")
    .map((l) => l.trim())
    .filter((l) => l.length > 0);

  const blocks: StructuredBlock[] = [];
  let currentList: { ordered: boolean; items: { index?: string; raw: string }[] } | null = null;

  const flushList = () => {
    if (currentList && currentList.items.length > 0) {
      blocks.push({ kind: "list", ordered: currentList.ordered, items: currentList.items });
    }
    currentList = null;
  };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];

    const bulletMatch = line.match(/^(?:[-*•])\s+(.+)$/);
    if (bulletMatch) {
      if (!currentList || currentList.ordered) {
        flushList();
        currentList = { ordered: false, items: [] };
      }
      currentList.items.push({ raw: bulletMatch[1].trim() });
      continue;
    }

    const numMatch = line.match(/^(\d+)[.)]\s+(.+)$/);
    if (numMatch) {
      if (!currentList || !currentList.ordered) {
        flushList();
        currentList = { ordered: true, items: [] };
      }
      currentList.items.push({ index: numMatch[1], raw: numMatch[2].trim() });
      continue;
    }

    flushList();

    const mdHeading = line.match(/^#{1,4}\s+(.+)$/);
    const boldHeading = line.match(/^\*\*([^*]{2,64})\*\*:?$/);
    const colonHeading =
      line.length <= 68 &&
      line.endsWith(":") &&
      !line.includes(".") &&
      i + 1 < lines.length &&
      /^(?:[-*•]|\d+[.)])/.test(lines[i + 1]);

    if (mdHeading) {
      blocks.push({ kind: "heading", text: mdHeading[1].replace(/\*\*/g, "").trim() });
    } else if (boldHeading) {
      blocks.push({ kind: "heading", text: boldHeading[1].trim() });
    } else if (colonHeading) {
      blocks.push({ kind: "heading", text: line.slice(0, -1).trim() });
    } else {
      blocks.push({
        kind: "paragraph",
        text: line,
        isLead: blocks.length === 0,
      });
    }
  }
  flushList();

  return blocks;
}

function renderBulletinLine(raw: string): React.ReactNode {
  const cleanLead = raw.replace(/^\*\*([^*]+)\*\*/, (_m, inner) => inner);
  const colonIdx = cleanLead.indexOf(":");
  if (colonIdx > 2 && colonIdx <= 88) {
    const label = cleanLead.slice(0, colonIdx).trim();
    const rest = cleanLead.slice(colonIdx + 1).trim();
    if (label && rest && !/^https?$/i.test(label)) {
      const delayBadge = rest.match(
        /^(Delayed by \d+\s*days?|\d+\s*days?\s*late|Blocked|Missing[^.,;]*|Needs human review)/i
      );
      const tailClean = delayBadge
        ? rest
            .slice(delayBadge[1].length)
            .trim()
            .replace(/^(?:[-–—·:,]+\s*|(?:because|as|due to)\s+)/i, (m) =>
              /because|as|due to/i.test(m)
                ? `${m.trim().charAt(0).toUpperCase()}${m.trim().slice(1)} `
                : ""
            )
            .replace(/^[.,;\s]+/, "")
        : rest;
      return (
        <div className="min-w-0 flex-1 space-y-0.5">
          <div className="flex flex-wrap items-center justify-between gap-1.5">
            <span className="font-semibold text-navy leading-snug">{renderRichInline(label)}</span>
            {delayBadge && (
              <span className="shrink-0 rounded-full border border-status-warning/40 bg-status-warning-bg px-2 py-0.5 text-[10px] font-semibold text-status-warning-ink">
                {delayBadge[1]}
              </span>
            )}
          </div>
          {tailClean && (
            <p className="text-xs sm:text-[13px] text-ink leading-relaxed">
              {renderRichInline(tailClean)}
            </p>
          )}
        </div>
      );
    }
  }

  return (
    <p className="min-w-0 flex-1 text-xs sm:text-[13px] text-ink leading-relaxed">
      {renderRichInline(raw)}
    </p>
  );
}

/** Structured bulletin view turning plain/bulleted responses into crisp visual blocks */
export function StructuredTextBulletin({
  text,
  compact = false,
  editorial = false,
}: {
  text: string;
  compact?: boolean;
  editorial?: boolean;
}) {
  const blocks = parseStructuredBlocks(text);
  if (blocks.length === 0) return null;

  return (
    <div className={cn(editorial ? "space-y-3" : "space-y-2.5", compact && "space-y-2")}>
      {blocks.map((blk, idx) => {
        if (blk.kind === "heading") {
          return (
            <h4
              key={idx}
              className={cn(
                editorial
                  ? "pt-1.5 text-sm font-semibold text-navy"
                  : "border-b border-sand/70 pb-1 pt-1 text-[11px] font-semibold uppercase tracking-wider text-navy/80"
              )}
            >
              {blk.text}
            </h4>
          );
        }
        if (blk.kind === "list") {
          return (
            <ul key={idx} className={cn(editorial ? "space-y-2 pl-1" : "space-y-1.5")}>
              {blk.items.map((item, j) => {
                const isRecItem = /^\*\*(?:Best Feasible Action|Recommended Mitigation|Immediate Next Step|Next Action|Schedule\/Contract Option)/i.test(
                  item.raw
                );
                return (
                <li
                  key={j}
                  className={cn(
                    "flex items-start gap-2.5",
                    !editorial &&
                      (isRecItem
                        ? "rounded-control border border-status-success/35 border-l-[3px] border-l-status-success bg-status-success-bg/35 px-3 py-2"
                        : "rounded-control border border-sand/75 bg-paper/75 px-3 py-2 transition-colors hover:border-gold/55"),
                    !editorial && compact && "bg-white/90 px-2.5 py-1.5"
                  )}
                >
                  {blk.ordered ? (
                    editorial ? (
                      <span className="mt-0.5 w-4 shrink-0 font-semibold text-xs sm:text-[13px] text-navy">
                        {item.index}.
                      </span>
                    ) : (
                      <span className="mt-0.5 flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-navy text-[10px] font-semibold text-white">
                        {item.index}
                      </span>
                    )
                  ) : (
                    <span
                      aria-hidden="true"
                      className={cn(
                        "mt-2 h-1.5 w-1.5 shrink-0 rounded-full",
                        isRecItem
                          ? "bg-status-success"
                          : editorial
                          ? "bg-navy/70"
                          : "bg-gold ring-2 ring-gold/25"
                      )}
                    />
                  )}
                  {renderBulletinLine(item.raw)}
                </li>
                );
              })}
            </ul>
          );
        }
        return (
          <p
            key={idx}
            className={cn(
              compact ? "text-xs leading-relaxed text-ink" : "text-sm leading-relaxed text-ink",
              blk.isLead && blocks.length > 1 && !editorial && "font-medium text-navy"
            )}
          >
            {renderRichInline(blk.text)}
          </p>
        );
      })}
    </div>
  );
}

/** Extract a concise 1-sentence executive lead line without raw markdown heading hashes. */
export function extractLeadSummary(raw: string): string {
  const lines = (raw || "")
    .split(/\n+/)
    .map((l) => l.trim().replace(/^#{1,4}\s+/, ""))
    .filter((l) => l.length > 0 && !/^[-*•]\s+/.test(l) && !/^\d+[.)]\s+/.test(l));
  const first = lines[0] || (raw || "").split(/\n+/).map((l) => l.trim()).find(Boolean) || "";
  return first.length > 260 ? `${first.slice(0, 257)}…` : first;
}
