"use client";

import React from "react";
import { motion } from "framer-motion";
import { AlertCircle, CheckCircle2, HelpCircle, Info } from "lucide-react";
import { useApp } from "@/lib/app-context";
import { Confidence, SourceRef } from "@/lib/types";
import { cn, formatPct } from "@/lib/utils";

export function confidenceWord(score: number): "High confidence" | "Medium confidence" | "Low confidence" {
  if (score >= 0.85) return "High confidence";
  if (score >= 0.7) return "Medium confidence";
  return "Low confidence";
}

/**
 * Small "?" tooltip helper for any unavoidable construction term.
 */
export function TermHint({ label, explanation }: { label: string; explanation: string }) {
  return (
    <span className="inline-flex items-center gap-1">
      <span>{label}</span>
      <span
        title={explanation}
        aria-label={`${label}: ${explanation}`}
        tabIndex={0}
        className="inline-flex h-4 w-4 items-center justify-center rounded-full border border-sand bg-beige text-[10px] font-semibold text-ink-muted hover:border-navy/40 hover:text-navy focus:outline-none focus:ring-2 focus:ring-gold cursor-help"
      >
        <HelpCircle className="h-3 w-3" />
      </span>
    </span>
  );
}

/**
 * Architectural section heading with a slow gold line-draw animation under the title.
 */
export function SectionHeading({
  eyebrow,
  title,
  description,
  align = "left",
}: {
  eyebrow?: string;
  title: string;
  description?: string;
  align?: "left" | "center";
}) {
  return (
    <div className={cn("max-w-2xl", align === "center" && "mx-auto text-center")}>
      {eyebrow && (
        <p className="text-sm font-medium text-gold-ink">{eyebrow}</p>
      )}
      <h2 className="mt-2 font-heading text-scale-32 sm:text-scale-48 font-bold tracking-tight text-navy">
        {title}
      </h2>
      <motion.div
        initial={{ scaleX: 0 }}
        whileInView={{ scaleX: 1 }}
        viewport={{ once: true, amount: 0.4 }}
        transition={{ duration: 0.85, ease: [0.22, 1, 0.36, 1] }}
        style={{ transformOrigin: align === "center" ? "center" : "left" }}
        className={cn(
          "mt-3.5 h-[2px] w-16 bg-gold motion-reduce:transform-none",
          align === "center" && "mx-auto"
        )}
        aria-hidden="true"
      />
      {description && (
        <p className="mt-4 text-scale-16 text-ink-muted leading-relaxed">
          {description}
        </p>
      )}
    </div>
  );
}

/**
 * Small warm beige pill with monospace citation locator and a subtle gold dot.
 */
export function SourceChip({
  citation,
  compact = false,
}: {
  citation: SourceRef;
  compact?: boolean;
}) {
  const { openSourceViewer } = useApp();
  const shortDoc = citation.document.split("/").pop() || citation.document;

  return (
    <button
      type="button"
      onClick={() => void openSourceViewer(citation)}
      title={`Open verified source: ${citation.document} (${citation.locator})`}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border border-sand bg-beige text-navy transition-all duration-150 hover:border-navy/40 hover:bg-white cursor-pointer",
        compact ? "px-2.5 py-0.5 text-xs" : "px-3 py-1 text-xs"
      )}
    >
      <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-gold" aria-hidden="true" />
      <span className="font-mono font-medium max-w-[175px] truncate">{shortDoc}</span>
      <span className="text-ink-muted" aria-hidden="true">·</span>
      <span className="font-mono text-ink-muted">{citation.locator}</span>
    </button>
  );
}

/**
 * Plain-language confidence indicator ("High / Medium / Low confidence") with exact % in tooltip.
 */
export function ConfidenceBar({
  confidence,
  sourceCount,
  compact = false,
}: {
  confidence: Confidence;
  sourceCount?: number;
  compact?: boolean;
}) {
  const pct = Math.round(confidence.score * 100);
  const word = confidenceWord(confidence.score);
  const fillColor =
    confidence.score >= 0.85
      ? "bg-status-success"
      : confidence.score >= 0.7
      ? "bg-status-warning"
      : "bg-status-risk";

  const textColor =
    confidence.score >= 0.85
      ? "text-status-success"
      : confidence.score >= 0.7
      ? "text-status-warning-ink"
      : "text-status-risk";

  if (compact) {
    return (
      <span
        title={`${word} (${formatPct(confidence.score)} verified score)`}
        className="inline-flex items-center gap-2 text-xs cursor-help"
      >
        <span className="h-1.5 w-12 overflow-hidden rounded-full bg-sand">
          <span
            className={cn("block h-full rounded-full transition-all duration-200", fillColor)}
            style={{ width: `${pct}%` }}
          />
        </span>
        <span className={cn("font-medium", textColor)}>{word}</span>
      </span>
    );
  }

  return (
    <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-sand pt-3 text-xs text-ink-muted">
      <div
        title={`${word} (${formatPct(confidence.score)} verified score)`}
        className="flex items-center gap-2.5 cursor-help"
      >
        <span className="h-1.5 w-16 overflow-hidden rounded-full bg-sand">
          <span
            className={cn("block h-full rounded-full transition-all duration-200", fillColor)}
            style={{ width: `${pct}%` }}
          />
        </span>
        <span className={cn("font-medium", textColor)}>{word}</span>
      </div>

      <div className="flex items-center gap-3">
        {typeof sourceCount === "number" && (
          <span className="inline-flex items-center gap-1 text-ink-muted">
            <CheckCircle2 className="h-3.5 w-3.5 text-status-success" />
            <span>
              {sourceCount} {sourceCount === 1 ? "source" : "sources"} checked
            </span>
          </span>
        )}
        {confidence.requires_human_handoff && (
          <span className="inline-flex items-center gap-1 rounded-full bg-status-warning-bg px-2.5 py-0.5 text-xs font-medium text-status-warning-ink">
            Needs human review
          </span>
        )}
      </div>
    </div>
  );
}

/**
 * Muted functional status chip (sentence case, WCAG AA).
 */
export function StatusChip({
  label,
  tone = "neutral",
}: {
  label: string;
  tone?: "success" | "warning" | "risk" | "neutral" | "navy";
}) {
  const styles: Record<string, string> = {
    success: "bg-status-success-bg text-status-success border-status-success/20",
    warning: "bg-status-warning-bg text-status-warning-ink border-status-warning/25",
    risk: "bg-status-risk-bg text-status-risk border-status-risk/20",
    navy: "bg-navy/10 text-navy border-navy/20",
    neutral: "bg-beige text-ink-muted border-sand",
  };
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap",
        styles[tone]
      )}
    >
      {label}
    </span>
  );
}

/**
 * Architectural crane & structural elevation line art (navy at 8% opacity).
 */
export function SiteLineArt({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 640 420"
      fill="none"
      aria-hidden="true"
      className={cn("pointer-events-none select-none text-navy opacity-[0.08]", className)}
    >
      {/* Ground datum line */}
      <line x1="20" y1="380" x2="620" y2="380" stroke="currentColor" strokeWidth="1.2" />
      <line x1="40" y1="392" x2="600" y2="392" stroke="currentColor" strokeWidth="0.8" strokeDasharray="4 6" />

      {/* Building frame elevation */}
      <rect x="64" y="176" width="290" height="204" stroke="currentColor" strokeWidth="1.2" />
      <line x1="64" y1="226" x2="354" y2="226" stroke="currentColor" strokeWidth="0.9" />
      <line x1="64" y1="278" x2="354" y2="278" stroke="currentColor" strokeWidth="0.9" />
      <line x1="64" y1="330" x2="354" y2="330" stroke="currentColor" strokeWidth="0.9" />

      {/* Structural bay columns */}
      <line x1="122" y1="176" x2="122" y2="380" stroke="currentColor" strokeWidth="0.9" />
      <line x1="180" y1="176" x2="180" y2="380" stroke="currentColor" strokeWidth="0.9" />
      <line x1="238" y1="176" x2="238" y2="380" stroke="currentColor" strokeWidth="0.9" />
      <line x1="296" y1="176" x2="296" y2="380" stroke="currentColor" strokeWidth="0.9" />

      {/* Cross bracing */}
      <line x1="122" y1="176" x2="180" y2="226" stroke="currentColor" strokeWidth="0.7" />
      <line x1="180" y1="176" x2="122" y2="226" stroke="currentColor" strokeWidth="0.7" />
      <line x1="238" y1="226" x2="296" y2="278" stroke="currentColor" strokeWidth="0.7" />
      <line x1="296" y1="226" x2="238" y2="278" stroke="currentColor" strokeWidth="0.7" />

      {/* Mechanical penthouse */}
      <rect x="110" y="146" width="128" height="30" stroke="currentColor" strokeWidth="1" />

      {/* Tower crane mast */}
      <rect x="468" y="88" width="18" height="292" stroke="currentColor" strokeWidth="1.2" />
      <path
        d="M468 124 L486 146 M486 124 L468 146 M468 168 L486 190 M486 168 L468 190 M468 212 L486 234 M486 212 L468 234 M468 256 L486 278 M486 256 L468 278 M468 300 L486 322 M486 300 L468 322"
        stroke="currentColor"
        strokeWidth="0.8"
      />

      {/* Crane jib & counter-jib */}
      <path d="M230 98 L564 98 L564 84 L486 84 L477 44 L468 84 L230 84 Z" stroke="currentColor" strokeWidth="1.2" />
      <line x1="477" y1="44" x2="270" y2="84" stroke="currentColor" strokeWidth="0.9" />
      <line x1="477" y1="44" x2="554" y2="84" stroke="currentColor" strokeWidth="0.9" />

      {/* Hook line & load */}
      <line x1="316" y1="98" x2="316" y2="152" stroke="currentColor" strokeWidth="0.9" />
      <rect x="304" y="152" width="24" height="10" stroke="currentColor" strokeWidth="0.9" />

      {/* Subtle architectural dimension ticks */}
      <line x1="64" y1="132" x2="354" y2="132" stroke="currentColor" strokeWidth="0.7" />
      <line x1="64" y1="127" x2="64" y2="137" stroke="currentColor" strokeWidth="0.9" />
      <line x1="354" y1="127" x2="354" y2="137" stroke="currentColor" strokeWidth="0.9" />
    </svg>
  );
}

/**
 * Calm designed Empty / Info / Error state card.
 */
export function StateCard({
  title,
  description,
  tone = "info",
  action,
}: {
  title: string;
  description: string;
  tone?: "info" | "error";
  action?: React.ReactNode;
}) {
  const Icon = tone === "error" ? AlertCircle : Info;
  return (
    <div
      className={cn(
        "rounded-card border p-6 text-center",
        tone === "error"
          ? "border-status-risk/30 bg-status-risk-bg/60"
          : "border-sand bg-paper"
      )}
    >
      <div
        className={cn(
          "mx-auto flex h-10 w-10 items-center justify-center rounded-full",
          tone === "error"
            ? "bg-status-risk/10 text-status-risk"
            : "bg-beige text-gold-ink"
        )}
      >
        <Icon className="h-5 w-5" />
      </div>
      <h3 className="mt-3 font-heading text-lg font-bold text-navy">{title}</h3>
      <p className="mx-auto mt-1 max-w-md text-sm text-ink-muted">{description}</p>
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}
