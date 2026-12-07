"use client";

import React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { motion, useScroll, useSpring } from "framer-motion";
import { ArrowRight, Building2, LogIn, Mail, MessageSquare, Moon, Sun, User, X } from "lucide-react";
import { useApp } from "@/lib/app-context";
import { cn } from "@/lib/utils";
import { AuthModal } from "./auth-modal";
import { SourceViewerDrawer } from "./source-viewer-drawer";

/** Subtle architectural building elevation & skyline drafting motif for the open header space */
function HeaderArchitecturalMotif() {
  return (
    <div
      aria-hidden="true"
      className="pointer-events-none hidden md:flex flex-1 items-center justify-center overflow-hidden px-6 select-none"
    >
      <svg
        viewBox="0 0 680 44"
        className="h-10 w-full max-w-[680px]"
        fill="none"
        preserveAspectRatio="xMidYMid meet"
      >
        {/* Subtle horizontal datum & drafting ticks */}
        <line
          x1="12"
          y1="38"
          x2="668"
          y2="38"
          stroke="#12263F"
          strokeOpacity="0.16"
          strokeWidth="1"
        />
        <line
          x1="12"
          y1="38"
          x2="668"
          y2="38"
          stroke="#C9A24B"
          strokeOpacity="0.38"
          strokeWidth="1"
          strokeDasharray="3 14"
        />
        {[40, 120, 200, 480, 560, 640].map((tx) => (
          <line
            key={tx}
            x1={tx}
            y1="35"
            x2={tx}
            y2="41"
            stroke="#12263F"
            strokeOpacity="0.16"
            strokeWidth="1"
          />
        ))}

        {/* Left low-rise substation wing silhouette */}
        <g stroke="#12263F" strokeOpacity="0.22" strokeWidth="1.1">
          <rect x="86" y="23" width="68" height="15" rx="1" fill="#12263F" fillOpacity="0.03" />
          <line x1="86" y1="30" x2="154" y2="30" strokeOpacity="0.15" />
          <line x1="103" y1="23" x2="103" y2="38" strokeOpacity="0.14" />
          <line x1="120" y1="23" x2="120" y2="38" strokeOpacity="0.14" />
          <line x1="137" y1="23" x2="137" y2="38" strokeOpacity="0.14" />
        </g>

        {/* Subtle mid-rise campus block (left of center) */}
        <g stroke="#12263F" strokeOpacity="0.25" strokeWidth="1.1">
          <rect x="174" y="15" width="76" height="23" rx="1" fill="#12263F" fillOpacity="0.04" />
          <line x1="174" y1="22" x2="250" y2="22" strokeOpacity="0.16" />
          <line x1="174" y1="30" x2="250" y2="30" strokeOpacity="0.16" />
          <line x1="193" y1="15" x2="193" y2="38" strokeOpacity="0.14" />
          <line x1="212" y1="15" x2="212" y2="38" strokeOpacity="0.14" />
          <line x1="231" y1="15" x2="231" y2="38" strokeOpacity="0.14" />
          <path d="M182 15 V11 H242 V15" stroke="#C9A24B" strokeOpacity="0.5" strokeWidth="1" />
        </g>

        {/* Centerpiece: 6-Story Project Alpha Data Center Wireframe Elevation with Gold Louvers */}
        <g>
          {/* Main tower outline */}
          <rect
            x="276"
            y="8"
            width="128"
            height="30"
            rx="1.5"
            fill="#12263F"
            fillOpacity="0.06"
            stroke="#12263F"
            strokeOpacity="0.36"
            strokeWidth="1.25"
          />
          {/* Built lower 2 floors subtle navy fill */}
          <rect x="277" y="28" width="126" height="9.5" fill="#12263F" fillOpacity="0.12" />
          {/* Active Floor 3 subtle gold highlight */}
          <rect x="277" y="23" width="126" height="5" fill="#C9A24B" fillOpacity="0.22" />
          {/* 6 Horizontal floor slabs */}
          {[13, 18, 23, 28, 33].map((fy) => (
            <line
              key={fy}
              x1="276"
              y1={fy}
              x2="404"
              y2={fy}
              stroke="#12263F"
              strokeOpacity="0.22"
              strokeWidth="0.9"
            />
          ))}
          {/* Vertical champagne-gold architectural louver fins */}
          {[292, 308, 324, 340, 356, 372, 388].map((fx) => (
            <line
              key={fx}
              x1={fx}
              y1="8"
              x2={fx}
              y2="38"
              stroke={fx === 340 ? "#C9A24B" : "#12263F"}
              strokeOpacity={fx === 340 ? "0.65" : "0.18"}
              strokeWidth={fx === 340 ? "1.1" : "0.85"}
            />
          ))}
          {/* Rooftop mechanical chiller penthouse */}
          <path
            d="M294 8 V4 H336 V8 M346 8 V4.5 H386 V8"
            stroke="#C9A24B"
            strokeOpacity="0.72"
            strokeWidth="1.15"
          />
          {/* Top gold crown cornice */}
          <line x1="272" y1="8" x2="408" y2="8" stroke="#C9A24B" strokeOpacity="0.7" strokeWidth="1.2" />
        </g>

        {/* Architectural Tower Crane Silhouette on the right */}
        <g stroke="#C9A24B" strokeOpacity="0.6" strokeWidth="1.05">
          {/* Crane lattice mast */}
          <line x1="430" y1="5" x2="430" y2="38" />
          <line x1="435" y1="5" x2="435" y2="38" />
          <path d="M430 12 L435 17 M435 12 L430 17 M430 22 L435 27 M435 22 L430 27 M430 32 L435 37" strokeOpacity="0.45" />
          {/* Jib & counter-jib */}
          <line x1="406" y1="6" x2="478" y2="6" strokeWidth="1.2" />
          <path d="M432.5 2 L408 6 M432.5 2 L472 6" strokeOpacity="0.45" />
          {/* Hoist cable */}
          <line x1="464" y1="6" x2="464" y2="17" strokeDasharray="2 1.5" stroke="#12263F" strokeOpacity="0.3" />
          <rect x="461" y="17" width="6" height="2.5" rx="0.5" fill="#C9A24B" fillOpacity="0.65" stroke="none" />
        </g>

        {/* Right secondary generator / cooling plant block */}
        <g stroke="#12263F" strokeOpacity="0.22" strokeWidth="1.1">
          <rect x="492" y="18" width="84" height="20" rx="1" fill="#12263F" fillOpacity="0.035" />
          <line x1="492" y1="25" x2="576" y2="25" strokeOpacity="0.14" />
          <line x1="492" y1="32" x2="576" y2="32" strokeOpacity="0.14" />
          <line x1="513" y1="18" x2="513" y2="38" strokeOpacity="0.14" />
          <line x1="534" y1="18" x2="534" y2="38" strokeOpacity="0.14" />
          <line x1="555" y1="18" x2="555" y2="38" strokeOpacity="0.14" />
        </g>

        {/* Subtle architectural dimension end-caps */}
        <circle cx="86" cy="38" r="1.5" fill="#C9A24B" fillOpacity="0.65" />
        <circle cx="576" cy="38" r="1.5" fill="#C9A24B" fillOpacity="0.65" />
      </svg>
    </div>
  );
}

export function SiteShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const {
    heroCtaVisible,
    landingIntroDone,
    toasts,
    dismissToast,
    chatTheme,
    setChatTheme,
    authUser,
    openAuthModal,
  } = useApp();
  const isLandingRoute = pathname === "/";
  const isChatRoute = pathname === "/chat" || pathname === "/chatbot" || pathname === "/vendor-mail";
  const isStandaloneChatbot = pathname === "/chatbot";
  const isVendorMailRoute = pathname === "/vendor-mail";
  const effectiveTheme = isStandaloneChatbot ? chatTheme : "light";
  const hideHeaderForIntro = isLandingRoute && !landingIntroDone;
  const showHeaderCta = isLandingRoute && landingIntroDone && !heroCtaVisible;

  const { scrollYProgress } = useScroll();
  const smoothProgress = useSpring(scrollYProgress, {
    stiffness: 180,
    damping: 30,
    restDelta: 0.001,
  });

  return (
    <div
      data-chat-theme={effectiveTheme}
      className="min-h-screen flex flex-col bg-beige text-ink overflow-x-clip transition-colors duration-200"
    >
      {/* Minimal Sticky Header: logo pinned flush top-left, subtle architectural building elevation in open center, scroll-triggered CTA on right */}
      <header
        aria-hidden={hideHeaderForIntro}
        className={cn(
          "z-30 h-16 border-b border-sand bg-paper/95 backdrop-blur-sm no-print transition-all duration-700 ease-out motion-reduce:transition-none",
          isLandingRoute ? "fixed top-0 left-0 right-0" : "sticky top-0",
          hideHeaderForIntro
            ? "opacity-0 -translate-y-full pointer-events-none invisible"
            : "opacity-100 translate-y-0 pointer-events-auto visible"
        )}
      >
        <div
          className={cn(
            "relative flex h-full w-full items-center justify-between gap-2 sm:gap-4",
            isLandingRoute
              ? "mx-auto max-w-[1200px] px-6 lg:px-12"
              : "px-3 sm:px-6"
          )}
        >
          {/* Top-Left Pinned Logo & Wordmark */}
          <Link
            href="/"
            className="flex min-w-0 shrink items-center gap-2 sm:gap-2.5 rounded-control py-1 transition-opacity duration-150 hover:opacity-85"
          >
            <span
              className="relative flex h-8 w-8 shrink-0 items-center justify-center rounded-control bg-navy text-white shadow-soft"
              aria-hidden="true"
            >
              <svg width="16" height="16" viewBox="0 0 16 16" fill="none">
                <path
                  d="M2.5 13.5V4.5L8 2L13.5 4.5V13.5"
                  stroke="currentColor"
                  strokeWidth="1.4"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
                <path d="M5.5 13.5V8.5H10.5V13.5" stroke="#C9A24B" strokeWidth="1.4" />
                <circle cx="8" cy="5.5" r="1" fill="#C9A24B" />
              </svg>
            </span>
            <span className="truncate font-heading text-base sm:text-xl font-bold tracking-tight text-navy">
              Amber Computer
            </span>
          </Link>

          {/* Subtle Architectural Building Elevation Design in the Open Header Space */}
          <HeaderArchitecturalMotif />

          {/* Reserved right-side slot: chat controls (Workspace | Chatbot + Light/Dark theme) or landing CTA */}
          <div className="flex h-10 shrink-0 items-center justify-end gap-1.5 sm:gap-2">
            {isChatRoute && (
              <>
                <nav
                  aria-label="Workspace navigation"
                  className="flex items-center rounded-control border border-sand bg-beige p-0.5 text-xs"
                >
                  <Link
                    href="/chat"
                    className={cn(
                      "inline-flex items-center gap-1.5 rounded px-2.5 py-1 font-medium transition-colors whitespace-nowrap",
                      !isStandaloneChatbot && !isVendorMailRoute
                        ? "bg-navy text-white shadow-soft"
                        : "text-ink-muted hover:text-navy"
                    )}
                  >
                    <Building2 className="h-3.5 w-3.5" />
                    <span className="hidden sm:inline">Workspace</span>
                  </Link>
                  <Link
                    href="/chatbot"
                    className={cn(
                      "inline-flex items-center gap-1.5 rounded px-2.5 py-1 font-medium transition-colors whitespace-nowrap",
                      isStandaloneChatbot
                        ? "bg-navy text-white shadow-soft"
                        : "text-ink-muted hover:text-navy"
                    )}
                  >
                    <MessageSquare className="h-3.5 w-3.5" />
                    <span>Chatbot</span>
                  </Link>
                  <Link
                    href="/vendor-mail"
                    className={cn(
                      "inline-flex items-center gap-1.5 rounded px-2.5 py-1 font-medium transition-colors whitespace-nowrap",
                      isVendorMailRoute
                        ? "bg-navy text-white shadow-soft"
                        : "text-ink-muted hover:text-navy"
                    )}
                  >
                    <Mail className="h-3.5 w-3.5" />
                    <span>Vendor Mail</span>
                  </Link>
                </nav>

                {/* Chatbot-Only Light / Dark Theme Switch (hidden on Workspace /chat and Landing) */}
                {isStandaloneChatbot && (
                <div
                  role="group"
                  aria-label="Chat theme"
                  data-testid="chat-theme-switch"
                  className="flex items-center rounded-control border border-sand bg-beige p-0.5 text-xs"
                >
                  <button
                    type="button"
                    onClick={() => setChatTheme("light")}
                    aria-pressed={chatTheme === "light"}
                    title="Light theme"
                    className={cn(
                      "inline-flex items-center gap-1 rounded px-2 py-1 font-medium transition-colors cursor-pointer",
                      chatTheme === "light"
                        ? "bg-white text-navy shadow-soft"
                        : "text-ink-muted hover:text-navy"
                    )}
                  >
                    <Sun className="h-3.5 w-3.5 text-gold-ink" />
                    <span className="hidden md:inline">Light</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => setChatTheme("dark")}
                    aria-pressed={chatTheme === "dark"}
                    title="Dark theme"
                    className={cn(
                      "inline-flex items-center gap-1 rounded px-2 py-1 font-medium transition-colors cursor-pointer",
                      chatTheme === "dark"
                        ? "bg-navy text-white shadow-soft"
                        : "text-ink-muted hover:text-navy"
                    )}
                  >
                    <Moon className="h-3.5 w-3.5" />
                    <span className="hidden md:inline">Dark</span>
                  </button>
                </div>
                )}
              </>
            )}
            {isLandingRoute && showHeaderCta && (
              <Link
                href="/chat?new=1"
                data-testid="header-chat-cta"
                className="btn-primary px-4 py-2 text-sm whitespace-nowrap transition-all duration-200 ease-out motion-reduce:transition-none"
              >
                <span>Chat with AI</span>
                <ArrowRight className="h-4 w-4" />
              </Link>
            )}

            {/* Top-Last-Right Corner: Login / Signed-In Account Button */}
            <button
              type="button"
              onClick={() => openAuthModal("login")}
              data-testid="header-login-btn"
              className={cn(
                "inline-flex items-center gap-1.5 rounded-control px-3.5 py-2 text-xs sm:text-sm font-medium whitespace-nowrap transition-all duration-150 cursor-pointer",
                authUser
                  ? "border border-gold/60 bg-beige text-navy hover:bg-sand/40"
                  : "border border-navy bg-paper text-navy hover:bg-navy hover:text-white"
              )}
            >
              {authUser ? (
                <>
                  <User className="h-3.5 w-3.5 text-gold-ink" />
                  <span className="max-w-[110px] truncate">{authUser.full_name}</span>
                </>
              ) : (
                <>
                  <LogIn className="h-3.5 w-3.5" />
                  <span>Login</span>
                </>
              )}
            </button>
          </div>

          {/* Interactive Gold Scroll Progress Hairline on Landing Page */}
          {isLandingRoute && landingIntroDone && (
            <motion.div
              aria-hidden="true"
              style={{ scaleX: smoothProgress, transformOrigin: "0% 50%" }}
              className="pointer-events-none absolute bottom-0 left-0 right-0 h-[2px] bg-gradient-to-r from-gold via-gold-ink to-navy"
            />
          )}
        </div>
      </header>

      {/* Main Content */}
      <main className="flex-1">{children}</main>

      {/* Deep Navy Footer on Landing Page Only (revealed after 6s intro) */}
      {!isChatRoute && (!isLandingRoute || landingIntroDone) && (
        <footer className="bg-navy-deep text-beige no-print">
          <div className="mx-auto w-full max-w-[1200px] px-6 py-14 lg:px-12">
            <div className="flex flex-col justify-between gap-8 sm:flex-row sm:items-end">
              <div>
                <div className="flex items-center gap-2.5">
                  <span
                    className="flex h-8 w-8 items-center justify-center rounded-control border border-gold/40 bg-navy text-beige"
                    aria-hidden="true"
                  >
                    <svg width="15" height="15" viewBox="0 0 16 16" fill="none">
                      <path
                        d="M2.5 13.5V4.5L8 2L13.5 4.5V13.5"
                        stroke="currentColor"
                        strokeWidth="1.4"
                      />
                      <path d="M5.5 13.5V8.5H10.5V13.5" stroke="#C9A24B" strokeWidth="1.4" />
                    </svg>
                  </span>
                  <span className="font-heading text-xl font-bold tracking-tight text-beige">
                    Amber Computer
                  </span>
                </div>
                <p className="mt-3 max-w-md text-sm leading-relaxed text-beige/75">
                  Query-driven procurement intelligence for construction and data center
                  teams. Every answer cites its source, every action is logged, and nothing
                  sends without human approval.
                </p>
              </div>
              <div className="text-xs text-beige/65 sm:text-right space-y-1">
                <p>Built for the Kaya AI Grand Challenge (Track 01)</p>
                <p className="font-mono text-beige/75">Project Alpha · 24MW Data Center · INR (excl. GST)</p>
              </div>
            </div>
          </div>
        </footer>
      )}

      {/* Calm Toast Stack */}
      <div
        aria-live="polite"
        className="fixed top-20 right-4 z-50 flex w-full max-w-sm flex-col gap-2.5 pointer-events-none no-print"
      >
        {toasts.map((t) => (
          <div
            key={t.id}
            className={cn(
              "pointer-events-auto flex items-start justify-between gap-3 rounded-card border border-sand bg-white p-4 shadow-card",
              t.tone === "ok"
                ? "border-l-4 border-l-status-success"
                : t.tone === "risk"
                ? "border-l-4 border-l-status-risk"
                : t.tone === "warn"
                ? "border-l-4 border-l-status-warning"
                : "border-l-4 border-l-gold"
            )}
          >
            <div>
              <p className="text-sm font-semibold text-navy">{t.title}</p>
              {t.detail && <p className="mt-0.5 text-xs text-ink-muted">{t.detail}</p>}
            </div>
            <button
              type="button"
              onClick={() => dismissToast(t.id)}
              aria-label="Dismiss notification"
              className="rounded p-0.5 text-ink-muted transition-colors hover:text-navy cursor-pointer"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        ))}
      </div>

      {/* Global Verified Source Side Panel */}
      <SourceViewerDrawer />

      {/* User Login & Registration Popup Modal */}
      <AuthModal />
    </div>
  );
}
