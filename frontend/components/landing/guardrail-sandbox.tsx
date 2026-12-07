"use client";

import React, { useState } from "react";
import Link from "next/link";
import { motion } from "framer-motion";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  FileUp,
  MailX,
  RefreshCw,
  ShieldCheck,
  XCircle,
} from "lucide-react";
import { cn } from "@/lib/utils";

interface SandboxScenario {
  id: string;
  label: string;
  shortDesc: string;
  icon: React.ComponentType<{ className?: string }>;
  inputSignal: string;
  uncheckedBehavior: string;
  uncheckedRisk: string;
  amberBadge: string;
  amberSteps: { title: string; detail: string }[];
  amberOutcome: string;
}

const SCENARIOS: SandboxScenario[] = [
  {
    id: "missing_contact",
    label: "Missing vendor email",
    shortDesc: "VoltEdge Distribution has no email listed on record",
    icon: MailX,
    inputSignal: "225kVA Remote Power Panels (MAT-019) are overdue. Contact check: email = ''",
    uncheckedBehavior:
      "Guesses sales@voltedgedist.com or info@voltedge.com and sends an unverified email into the void.",
    uncheckedRisk: "Silent bounce · PM thinks vendor was chased",
    amberBadge: "Needs human review",
    amberSteps: [
      {
        title: "Verify contact registry",
        detail: "Checks vendors.json & uploaded contact memory — finds empty email for VoltEdge (VND-004).",
      },
      {
        title: "Block automatic dispatch",
        detail: "Drafts the message text for offline use, disables the Send button, and never guesses an address.",
      },
      {
        title: "Flag for PM decision",
        detail: "Surfaces 'Needs human review' or lets you upload a contact sheet PDF to save their email & phone.",
      },
    ],
    amberOutcome: "0 guessed emails · Saved directly if you upload a contact PDF in chat",
  },
  {
    id: "crash_double_send",
    label: "Crash or double-click Send",
    shortDesc: "Server restarts or PM clicks Send twice quickly",
    icon: RefreshCw,
    inputSignal: "POST /approvals/decide clicked x2 + cold server restart mid-send",
    uncheckedBehavior:
      "Dispatches 2–3 duplicate chase emails to Meridian Switchgear Works, damaging vendor trust.",
    uncheckedRisk: "Duplicate vendor emails & lost state after reload",
    amberBadge: "1 sent · 0 duplicates",
    amberSteps: [
      {
        title: "Checkpoint before side effect",
        detail: "Saves your approval as 'queued to send' in the database before touching the outbox.",
      },
      {
        title: "Enforce unique key at DB level",
        detail: "Every email carries a deterministic key — the database rejects any second write automatically.",
      },
      {
        title: "Resume cleanly on restart",
        detail: "After reload or crash, restores state with a calm 'Resumed where it left off' confirmation.",
      },
    ],
    amberOutcome: "Strictly 1 email delivered · Every extra retry safely skipped",
  },
  {
    id: "vague_reply",
    label: "Vague reply ('Soon')",
    shortDesc: "Vendor replies without committing to an actual date",
    icon: AlertTriangle,
    inputSignal: "Email from Helios Power: 'Working through factory allocation, will ship sometime soon.'",
    uncheckedBehavior:
      "Hallucinates a crisp date like '14-02-2027' to make the project schedule chart look complete.",
    uncheckedRisk: "Fabricated delivery date misleads critical path planning",
    amberBadge: "Zero invented dates",
    amberSteps: [
      {
        title: "Parse incoming vendor email",
        detail: "Detects zero binding dates and zero INR expedite figures in Helios Power's reply.",
      },
      {
        title: "Lock forecast to verified range",
        detail: "Leaves the project completion range untouched instead of guessing a single false date.",
      },
      {
        title: "Prepare polite follow-up",
        detail: "Places a follow-up draft asking for earliest / likely / latest dates into your waiting items.",
      },
    ],
    amberOutcome: "Forecast unchanged (no fake date) · Follow-up draft ready for your click",
  },
  {
    id: "upload_memory",
    label: "Upload messy supplier PDF",
    shortDesc: "Contract addendum with phone numbers & ₹ clauses",
    icon: FileUp,
    inputSignal: "Uploaded cooling_addendum.pdf · Contains Vikram Nair, +91-98765-43210, ₹18,50,000 SLA",
    uncheckedBehavior:
      "Drops the file once the browser tab closes or hallucinates phone numbers from training data.",
    uncheckedRisk: "Forgotten contract terms & wrong phone numbers later",
    amberBadge: "Saved to permanent memory",
    amberSteps: [
      {
        title: "Extract text, tables & scanned pages",
        detail: "Reads paragraphs and table cells locally, falling back to vision on scanned PDF pages.",
      },
      {
        title: "Memorize vendor contacts permanently",
        detail: "Saves Vikram Nair · vikram@zenithcooling.in · +91-98765-43210 in SQLite contact memory.",
      },
      {
        title: "Answer future questions with citations",
        detail: "Ask days later for Vikram's phone number or SLA cost — replies with ₹18,50,000 (excl. GST) & source.",
      },
    ],
    amberOutcome: "Document + all vendor names, emails & phones stored across restarts",
  },
];

export function GuardrailSandbox() {
  const [activeId, setActiveId] = useState<string>(SCENARIOS[0].id);

  const scenario = SCENARIOS.find((s) => s.id === activeId) || SCENARIOS[0];

  return (
    <motion.div
      initial={{ opacity: 0, y: 22 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, amount: 0.15 }}
      transition={{ duration: 0.4 }}
    >
      <div className="flex flex-col justify-between gap-6 md:flex-row md:items-end">
        <div>
          <motion.div
            initial={{ scaleX: 0 }}
            whileInView={{ scaleX: 1 }}
            viewport={{ once: true, amount: 0.4 }}
            transition={{ duration: 0.8 }}
            className="mb-3 h-[2px] w-12 origin-left bg-gold motion-reduce:transform-none"
            aria-hidden="true"
          />
          <p className="text-xs font-semibold uppercase tracking-wider text-gold-ink">
            Safeguard showcase
          </p>
          <h2 className="mt-1 font-heading text-scale-24 sm:text-scale-32 font-bold tracking-tight text-navy">
            Built for zero mistakes — how Amber protects every action
          </h2>
          <p className="mt-2 max-w-2xl text-sm sm:text-base text-ink-muted leading-relaxed">
            Browse real procurement edge cases below to see what an unchecked chatbot gets
            wrong versus how Amber verifies, checkpoints, and protects your team.
          </p>
        </div>

        <Link href="/chat?new=1" className="btn-secondary shrink-0 self-start md:self-auto">
          <ShieldCheck className="h-4 w-4 text-gold-ink" />
          <span>Try live in workspace</span>
          <ArrowRight className="h-4 w-4" />
        </Link>
      </div>

      <div className="mt-10 grid gap-6 lg:grid-cols-12 rounded-card border border-sand bg-white p-5 sm:p-7 shadow-card">
        {/* Left: 4 Clickable Failure Scenarios */}
        <div className="lg:col-span-5 space-y-2.5">
          {SCENARIOS.map((item) => {
            const Icon = item.icon;
            const selected = item.id === activeId;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setActiveId(item.id)}
                className={cn(
                  "w-full text-left flex items-start gap-3.5 rounded-control border p-4 transition-all duration-150 cursor-pointer",
                  selected
                    ? "border-navy bg-navy text-white shadow-soft"
                    : "border-sand bg-paper text-navy hover:border-navy/35 hover:bg-white"
                )}
              >
                <div
                  className={cn(
                    "mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-control border",
                    selected
                      ? "border-gold/50 bg-navy-hover text-gold"
                      : "border-sand bg-white text-gold-ink"
                  )}
                >
                  <Icon className="h-4 w-4" />
                </div>
                <div className="min-w-0 flex-1">
                  <p
                    className={cn(
                      "font-heading text-sm font-bold leading-snug",
                      selected ? "text-white" : "text-navy"
                    )}
                  >
                    {item.label}
                  </p>
                  <p
                    className={cn(
                      "mt-0.5 text-xs leading-relaxed",
                      selected ? "text-beige/80" : "text-ink-muted"
                    )}
                  >
                    {item.shortDesc}
                  </p>
                </div>
              </button>
            );
          })}
        </div>

        {/* Right: Split Comparison (Unchecked AI vs. Amber Computer Live Trace) */}
        <motion.div
          key={scenario.id}
          initial={{ opacity: 0, y: 8 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.2 }}
          className="lg:col-span-7 flex flex-col justify-between space-y-4 rounded-control border border-sand bg-paper p-5"
        >
          {/* Input Event Banner */}
          <div className="rounded-control border border-sand bg-white px-3.5 py-2.5">
            <p className="text-[10px] font-semibold uppercase tracking-wider text-ink-muted">
              Incoming event
            </p>
            <p className="mt-0.5 font-mono text-xs text-navy break-words">
              {scenario.inputSignal}
            </p>
          </div>

          {/* Typical Unchecked AI Risk Box */}
          <div className="rounded-control border border-status-risk/25 bg-status-risk-bg/55 p-3.5">
            <div className="flex items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 text-xs font-bold text-status-risk">
                <XCircle className="h-4 w-4 shrink-0" />
                <span>Typical unchecked chatbot</span>
              </span>
              <span className="text-[11px] font-medium text-status-risk">
                {scenario.uncheckedRisk}
              </span>
            </div>
            <p className="mt-1.5 text-xs text-ink leading-relaxed">
              {scenario.uncheckedBehavior}
            </p>
          </div>

          {/* Amber Verified Pipeline Box */}
          <div className="rounded-card border border-navy/25 bg-white p-4 shadow-soft space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-status-success" />
                <span className="font-heading text-sm font-bold text-navy">
                  Amber Computer safeguard
                </span>
              </div>
              <span className="rounded-full border border-gold/60 bg-beige px-2.5 py-0.5 text-[11px] font-semibold text-navy">
                {scenario.amberBadge}
              </span>
            </div>

            <div className="space-y-2">
              {scenario.amberSteps.map((st, idx) => (
                <div
                  key={st.title}
                  className="flex items-start gap-2.5 rounded-control border border-sand/80 bg-paper/75 px-3 py-2 text-xs"
                >
                  <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-navy font-mono text-[10px] font-bold text-gold">
                    {idx + 1}
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="font-semibold text-navy">{st.title}</p>
                    <p className="text-ink-muted leading-snug">{st.detail}</p>
                  </div>
                </div>
              ))}
            </div>

            {/* Verified Outcome Summary Strip (Read-Only View) */}
            <div className="border-t border-sand pt-3 text-xs">
              <span className="inline-flex items-center gap-1.5 font-medium text-status-success">
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
                <span>{scenario.amberOutcome}</span>
              </span>
            </div>
          </div>
        </motion.div>
      </div>
    </motion.div>
  );
}
