"use client";

import React, { useState } from "react";
import Link from "next/link";
import dynamic from "next/dynamic";
import { motion } from "framer-motion";
import {
  ArrowRight,
  Building2,
  CalendarClock,
  CheckCircle2,
  ClipboardCheck,
  FileCheck2,
  FileSearch,
  FileText,
  HardHat,
  MailCheck,
  Scale,
  Truck,
  UserCheck,
} from "lucide-react";
import { useApp } from "@/lib/app-context";
import { cn } from "@/lib/utils";
import { SectionHeading } from "@/components/ui-primitives";
import { HeroSection } from "@/components/landing/hero-section";

// Lazy-load below-the-fold visual showcase to keep hero paint & Lighthouse performance fast
const ReportShowcase = dynamic(
  () => import("@/components/landing/report-showcase").then((m) => m.ReportShowcase),
  {
    ssr: false,
    loading: () => (
      <section className="border-t border-sand bg-beige py-20">
        <div className="mx-auto max-w-site px-4 sm:px-6">
          <div className="h-72 rounded-card border border-sand bg-paper animate-pulse" />
        </div>
      </section>
    ),
  }
);

const TRUST_ITEMS = [
  {
    icon: FileCheck2,
    title: "Every answer checked",
    detail:
      "Every number, delivery date, and vendor contact traces directly to your project files, orders, and emails.",
  },
  {
    icon: ClipboardCheck,
    title: "Every action remembered",
    detail:
      "Conversations, sent emails, and vendor replies are saved in the database so nothing is lost or sent twice.",
  },
  {
    icon: UserCheck,
    title: "You approve every email",
    detail:
      "Amber drafts follow-ups only for delayed items and waits for your click before anything goes to a vendor.",
  },
];

const STEPS = [
  {
    num: "01",
    icon: Building2,
    title: "Inspect the building or ask in plain English",
    description:
      "Click any floor or product chip in the interactive project view, or ask Amber about delays, materials, vendors, or budget.",
    demoQuestion: "Which materials are available on site?",
    demoAnswer:
      "3 products have stock staged on site right now out of 20 tracked products — Structural Steel (MAT-002), Conduit Ductbank (MAT-003), and Cable Tray (MAT-006).",
    demoBadge: "High confidence · 6 sources",
  },
  {
    num: "02",
    icon: MailCheck,
    title: "Review and approve vendor follow-ups",
    description:
      "For delayed items, Amber drafts editable emails to verified vendor contacts. Click Send to dispatch once and wait for their reply.",
    demoQuestion: "Why is the project delayed?",
    demoAnswer:
      "480V Main Switchgear (MAT-013) is 44 days late from Meridian Switchgear Works (VND-002). An editable email draft is ready — nothing sends until you click Send.",
    demoBadge: "Needs your approval · VND-002",
  },
  {
    num: "03",
    icon: FileSearch,
    title: "Replan from replies or export A4 reports",
    description:
      "When a vendor replies, Amber recalculates delivery ranges automatically. Ask for today's report to download matching PDF and Word files.",
    demoQuestion: "Generate today's report",
    demoAnswer:
      "Prepared Project Alpha Executive Report in INR (excl. GST) across 10 verified sections. Ready to preview or download as A4 PDF and editable Word (.docx).",
    demoBadge: "A4 PDF & Word DOCX ready",
  },
];

const CAPABILITIES = [
  {
    icon: HardHat,
    title: "Quiet until you ask",
    description:
      "Stays silent unless you ask a question or an approval or vendor reply is waiting for your attention.",
  },
  {
    icon: Building2,
    title: "Floor-by-floor visibility",
    description:
      "Realistic architectural elevation paired with a 3D view of the finished building linked directly to products.",
  },
  {
    icon: Scale,
    title: "Plain-language confidence",
    description:
      "Flags missing contacts, incomplete drawings, and unconfirmed causes as Needs human review instead of guessing.",
  },
  {
    icon: CalendarClock,
    title: "Safe restart recovery",
    description:
      "Resumes right where it left off after a reload or server restart without ever sending a duplicate email.",
  },
  {
    icon: FileSearch,
    title: "Matching PDF & Word reports",
    description:
      "Generates 10-section A4 PDF and editable DOCX reports from the exact same verified rupee totals.",
  },
  {
    icon: Truck,
    title: "Honest delivery ranges",
    description:
      "Shows earliest, likely, and latest dates rather than a single guess, and prints Data not available when records are missing.",
  },
];

export default function LandingPage() {
  const { landingIntroDone } = useApp();
  const [activeStepIdx, setActiveStepIdx] = useState(1);
  const currentStep = STEPS[activeStepIdx] || STEPS[0];

  return (
    <div className="bg-beige">
      <HeroSection />

      {/* Below-the-fold sections load in at the 7th second after the 6s construction animation */}
      {landingIntroDone && (
        <motion.div
          initial={{ opacity: 0, y: 18 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.6, ease: "easeOut" }}
        >
          {/* Core Safeguards Strip */}
          <section id="safeguards" aria-label="Core safeguards" className="border-b border-sand bg-paper">
            <div className="mx-auto max-w-site px-4 py-14 sm:px-6 lg:py-16">
              <motion.p
                initial={{ opacity: 0, y: 10 }}
                whileInView={{ opacity: 1, y: 0 }}
                viewport={{ once: true, amount: 0.4 }}
                transition={{ duration: 0.35 }}
                className="text-center font-heading text-xl sm:text-2xl font-bold tracking-tight text-navy"
              >
                Every answer cited. Every action logged. People approve what can&apos;t be undone.
              </motion.p>

              <div className="mt-10 grid gap-6 md:grid-cols-3">
                {TRUST_ITEMS.map((item, idx) => {
                  const Icon = item.icon;
                  return (
                    <motion.div
                      key={item.title}
                      initial={{ opacity: 0, y: 16 }}
                      whileInView={{ opacity: 1, y: 0 }}
                      viewport={{ once: true, amount: 0.3 }}
                      transition={{ duration: 0.35, delay: idx * 0.08 }}
                      whileHover={{ y: -3 }}
                      className="flex items-start gap-4 rounded-card border border-sand/80 bg-white/80 p-5 shadow-soft transition-shadow hover:border-gold/60 hover:shadow-card"
                    >
                      <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-control border border-sand bg-beige">
                        <Icon className="h-5 w-5 text-gold-ink" strokeWidth={1.75} />
                      </div>
                      <div>
                        <h3 className="font-heading text-base font-bold text-navy">
                          {item.title}
                        </h3>
                        <p className="mt-1 text-sm text-ink-muted leading-relaxed">
                          {item.detail}
                        </p>
                      </div>
                    </motion.div>
                  );
                })}
              </div>
            </div>
          </section>

          {/* Interactive Scroll-Linked 3-Step Storyteller ("How it works") */}
          <section className="py-20 lg:py-24">
            <div className="mx-auto max-w-site px-4 sm:px-6">
              <div className="grid items-end gap-10 lg:grid-cols-12">
                <div className="lg:col-span-7">
                  <SectionHeading
                    eyebrow="How it works"
                    title="Three calm steps from question to vendor sign-off"
                    description="Scroll through each step or click a card below to watch how Amber answers, drafts approval-gated vendor emails, and builds matching reports."
                  />
                </div>
                <motion.div
                  initial={{ opacity: 0, y: 14 }}
                  whileInView={{ opacity: 1, y: 0 }}
                  viewport={{ once: true, amount: 0.3 }}
                  transition={{ duration: 0.35 }}
                  className="lg:col-span-5"
                >
                  <div className="overflow-hidden rounded-card border border-sand bg-paper shadow-soft">
                    <img
                      src="/images/site-desk.jpg"
                      alt="Rolled construction drawings, navy notebook, brass scale ruler, and safety hard hat on a sunlit oak desk"
                      loading="lazy"
                      decoding="async"
                      className="h-44 sm:h-52 w-full object-cover object-center transition-transform duration-500 hover:scale-[1.03]"
                    />
                  </div>
                </motion.div>
              </div>

              {/* Interactive Step Cards + Sticky Live Conversation Preview */}
              <div className="mt-12 grid items-start gap-8 lg:grid-cols-12">
                {/* Left: Scroll-Triggered Step Cards (hover/scroll-into-view/click activates preview) */}
                <div className="lg:col-span-6 space-y-4">
                  {STEPS.map((step, idx) => {
                    const StepIcon = step.icon;
                    const active = activeStepIdx === idx;
                    return (
                      <motion.button
                        key={step.num}
                        type="button"
                        onClick={() => setActiveStepIdx(idx)}
                        onMouseEnter={() => setActiveStepIdx(idx)}
                        onViewportEnter={() => setActiveStepIdx(idx)}
                        viewport={{ amount: 0.6 }}
                        initial={{ opacity: 0, x: -12 }}
                        whileInView={{ opacity: 1, x: 0 }}
                        transition={{ duration: 0.32, delay: idx * 0.06 }}
                        className={cn(
                          "w-full text-left flex items-start gap-4 rounded-card border p-6 transition-all duration-200 cursor-pointer",
                          active
                            ? "border-gold bg-white shadow-card ring-1 ring-gold/40 translate-x-1"
                            : "border-sand bg-paper/85 shadow-soft hover:border-navy/30 hover:bg-white"
                        )}
                      >
                        <div className="flex flex-col items-center gap-2 shrink-0">
                          <span
                            className={cn(
                              "font-heading text-2xl font-bold transition-colors",
                              active ? "text-gold-ink" : "text-ink-muted"
                            )}
                          >
                            {step.num}
                          </span>
                          <div
                            className={cn(
                              "flex h-10 w-10 items-center justify-center rounded-control border transition-colors",
                              active
                                ? "border-navy bg-navy text-white"
                                : "border-sand bg-white text-navy"
                            )}
                          >
                            <StepIcon className="h-4 w-4" strokeWidth={1.75} />
                          </div>
                        </div>

                        <div className="min-w-0 flex-1">
                          <h3 className="font-heading text-lg font-bold text-navy">
                            {step.title}
                          </h3>
                          <p className="mt-1.5 text-sm text-ink-muted leading-relaxed">
                            {step.description}
                          </p>
                        </div>
                      </motion.button>
                    );
                  })}
                </div>

                {/* Right: Sticky Live Interactive Conversation Preview synced to scroll/step */}
                <div className="lg:col-span-6 lg:sticky lg:top-24">
                  <motion.div
                    key={currentStep.num}
                    initial={{ opacity: 0, y: 10 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.25 }}
                    className="overflow-hidden rounded-card border border-sand bg-white shadow-card"
                  >
                    <div className="flex items-center justify-between border-b border-sand bg-beige/85 px-5 py-3 text-xs">
                      <span className="inline-flex items-center gap-2 font-heading font-semibold text-navy">
                        <span className="h-2 w-2 rounded-full bg-gold" />
                        Step {currentStep.num} · Live Example
                      </span>
                      <span className="rounded-full border border-sand bg-white px-2.5 py-0.5 text-[11px] font-medium text-navy">
                        {currentStep.demoBadge}
                      </span>
                    </div>

                    <div className="space-y-4 p-6">
                      {/* Sample User Prompt */}
                      <div className="flex justify-end">
                        <div className="max-w-[85%] rounded-card bg-navy px-4 py-2.5 text-sm text-white shadow-soft">
                          {currentStep.demoQuestion}
                        </div>
                      </div>

                      {/* Grounded Reply */}
                      <div className="rounded-card border border-sand bg-paper p-4 shadow-soft">
                        <div className="flex items-center justify-between text-xs text-ink-muted">
                          <span className="font-semibold text-navy">Amber Computer</span>
                          <span className="inline-flex items-center gap-1 font-medium text-status-success">
                            <CheckCircle2 className="h-3.5 w-3.5" />
                            Verified
                          </span>
                        </div>
                        <p className="mt-2 text-sm leading-relaxed text-ink">
                          {currentStep.demoAnswer}
                        </p>

                        {activeStepIdx === 1 && (
                          <div className="mt-3 flex items-center justify-between gap-2 rounded-control border border-sand border-l-[3px] border-l-gold bg-white px-3 py-2 text-xs">
                            <span className="font-medium text-navy">
                              Email Meridian Switchgear Works
                            </span>
                            <span className="rounded bg-navy px-2.5 py-1 text-[11px] font-medium text-white">
                              Send on your click
                            </span>
                          </div>
                        )}

                        {activeStepIdx === 2 && (
                          <div className="mt-3 flex items-center justify-between gap-2 rounded-control border border-sand bg-white px-3 py-2 text-xs">
                            <span className="inline-flex items-center gap-1.5 font-medium text-navy">
                              <FileText className="h-3.5 w-3.5 text-gold-ink" />
                              Project Alpha Report · ₹104.5 Cr
                            </span>
                            <span className="font-mono text-[11px] text-ink-muted">
                              PDF · DOCX
                            </span>
                          </div>
                        )}
                      </div>

                      <div className="flex items-center justify-between border-t border-sand/80 pt-3">
                        <div className="flex gap-1.5">
                          {STEPS.map((s, i) => (
                            <button
                              key={s.num}
                              type="button"
                              onClick={() => setActiveStepIdx(i)}
                              aria-label={`Preview step ${s.num}`}
                              className={cn(
                                "h-2 rounded-full transition-all cursor-pointer",
                                activeStepIdx === i ? "w-6 bg-navy" : "w-2 bg-sand-strong"
                              )}
                            />
                          ))}
                        </div>
                        <Link
                          href="/chat?new=1"
                          className="inline-flex items-center gap-1 text-xs font-semibold text-navy hover:text-gold-ink"
                        >
                          <span>Try in workspace</span>
                          <ArrowRight className="h-3.5 w-3.5" />
                        </Link>
                      </div>
                    </div>
                  </motion.div>
                </div>
              </div>
            </div>
          </section>

          {/* Capabilities */}
          <section className="border-t border-sand bg-paper py-20 lg:py-24">
            <div className="mx-auto max-w-site px-4 sm:px-6">
              <SectionHeading
                eyebrow="Capabilities"
                title="Built for complex construction sites"
                description="Interactive building progress, plain-language product tracking, human-approved vendor follow-ups, and verified A4 reports — all in INR (excl. GST)."
              />

              <div className="mt-12 grid gap-6 sm:grid-cols-2 lg:grid-cols-3">
                {CAPABILITIES.map((cap, idx) => {
                  const Icon = cap.icon;
                  return (
                    <motion.div
                      key={cap.title}
                      initial={{ opacity: 0, y: 16 }}
                      whileInView={{ opacity: 1, y: 0 }}
                      viewport={{ once: true, amount: 0.2 }}
                      transition={{ duration: 0.3, delay: (idx % 3) * 0.06 }}
                      whileHover={{ y: -4 }}
                      className="group rounded-card border border-sand bg-white p-6 shadow-soft transition-all duration-200 hover:border-gold/70 hover:shadow-card"
                    >
                      <div className="flex h-10 w-10 items-center justify-center rounded-control bg-beige border border-sand transition-colors group-hover:bg-navy group-hover:border-navy">
                        <Icon
                          className="h-5 w-5 text-gold-ink transition-colors group-hover:text-gold"
                          strokeWidth={1.75}
                        />
                      </div>
                      <h3 className="mt-4 font-heading text-lg font-bold text-navy">
                        {cap.title}
                      </h3>
                      <p className="mt-2 text-sm text-ink-muted leading-relaxed">
                        {cap.description}
                      </p>
                    </motion.div>
                  );
                })}
              </div>
            </div>
          </section>

          <ReportShowcase />

          {/* Bottom Call-to-Action Band (Shared 1200px container, 24px/48px padding, 64px column gap) */}
          <section
            data-testid="cta-blueprint-section"
            className="bg-navy-deep py-[64px] lg:py-[96px] text-beige border-t border-white/10"
          >
            <div className="mx-auto w-full max-w-[1200px] px-6 lg:px-12">
              <div className="grid grid-cols-1 items-center gap-[40px] lg:grid-cols-[1.05fr_0.95fr] lg:gap-x-[64px]">
                <div className="flex min-w-0 flex-col items-start gap-[24px] text-left">
                  <motion.div
                    initial={{ scaleX: 0 }}
                    whileInView={{ scaleX: 1 }}
                    viewport={{ once: true, amount: 0.4 }}
                    transition={{ duration: 0.8 }}
                    className="h-[2px] w-14 origin-left bg-gold motion-reduce:transform-none"
                    aria-hidden="true"
                  />
                  <h2
                    style={{
                      fontSize: "clamp(32px, 3.6vw, 52px)",
                      lineHeight: 1.1,
                      maxWidth: "14ch",
                      textWrap: "balance",
                    }}
                    className="font-heading font-bold tracking-tight text-white"
                  >
                    Ask Amber about Project Alpha
                  </h2>
                  <p className="max-w-[52ch] text-[18px] leading-[1.6] text-beige/80">
                    Explore the building floor by floor, review vendor follow-up drafts before
                    anything goes out, or download today&apos;s A4 PDF and Word report.
                  </p>

                  <Link
                    href="/chat?new=1"
                    className="inline-flex w-full sm:w-auto items-center justify-center gap-2 rounded-control border border-gold bg-transparent px-6 py-3 text-sm font-medium text-beige transition-all duration-150 hover:bg-gold/15 hover:scale-[1.02]"
                  >
                    <span>Chat with AI</span>
                    <ArrowRight className="h-4 w-4 text-gold" />
                  </Link>
                </div>

                <figure className="relative w-full min-w-0">
                  <div className="aspect-video w-full overflow-hidden rounded-[16px] border border-gold/45 bg-navy shadow-elevated">
                    <video
                      src="/blueprint.mp4"
                      autoPlay
                      loop
                      muted
                      playsInline
                      preload="auto"
                      aria-label="Animated architectural blueprint preview of Project Alpha"
                      className="block h-full w-full object-cover"
                    />
                  </div>
                  <figcaption className="mt-2.5 lg:mt-0 lg:absolute lg:top-full lg:left-0 lg:pt-2.5 text-left text-xs text-beige/65">
                    Animated architectural blueprint preview
                  </figcaption>
                </figure>
              </div>
            </div>
          </section>
        </motion.div>
      )}
    </div>
  );
}
