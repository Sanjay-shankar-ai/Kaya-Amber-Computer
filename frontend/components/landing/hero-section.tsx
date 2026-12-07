"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { motion, useScroll, useTransform } from "framer-motion";
import { ArrowRight, ChevronDown, RotateCcw } from "lucide-react";
import { useApp } from "@/lib/app-context";
import { cn } from "@/lib/utils";

const INTRO_DURATION_SECONDS = 6;
const INTRO_DURATION_MS = INTRO_DURATION_SECONDS * 1000;
const INTRO_SEEN_KEY = "amber_intro_seen";

interface NetworkInformationLike {
  saveData?: boolean;
}

export function HeroSection() {
  const { setHeroCtaVisible, landingIntroDone, setLandingIntroDone } = useApp();
  const heroSectionRef = useRef<HTMLElement | null>(null);
  const heroCtaRef = useRef<HTMLAnchorElement | null>(null);
  const videoRef = useRef<HTMLVideoElement | null>(null);

  const [usePosterOnly, setUsePosterOnly] = useState(false);
  const progressBarRef = useRef<HTMLDivElement | null>(null);
  const [replayKey, setReplayKey] = useState(0);

  const setBarProgress = useCallback((p: number) => {
    if (progressBarRef.current) {
      progressBarRef.current.style.transform = `scaleX(${Math.max(0, Math.min(1, p))})`;
    }
  }, []);

  // Smooth scroll-linked parallax depth across hero video & foreground content
  const { scrollYProgress } = useScroll({
    target: heroSectionRef,
    offset: ["start start", "end start"],
  });
  const videoScale = useTransform(scrollYProgress, [0, 1], [1, 1.09]);
  const videoY = useTransform(scrollYProgress, [0, 1], ["0%", "14%"]);
  const contentY = useTransform(scrollYProgress, [0, 1], ["0%", "-10%"]);
  const contentOpacity = useTransform(scrollYProgress, [0, 0.78], [1, 0.2]);
  const scrollCueOpacity = useTransform(scrollYProgress, [0, 0.16], [1, 0]);

  // Determine whether reduced-motion or mobile Save-Data requires poster-only & instant UI
  useEffect(() => {
    if (typeof window === "undefined") return;

    const prefersReduced =
      window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches ?? false;
    const navConn = (navigator as Navigator & { connection?: NetworkInformationLike })
      .connection;
    const saveData = Boolean(navConn?.saveData);

    const markIntroSeen = () => {
      try {
        window.sessionStorage.setItem(INTRO_SEEN_KEY, "1");
      } catch {}
    };

    if (prefersReduced || saveData) {
      markIntroSeen();
      setUsePosterOnly(true);
      setLandingIntroDone(true);
      setBarProgress(1);
      return;
    }

    // Play the 6-second intro only on first website entry (or explicit "Replay intro"),
    // NEVER again when returning out of the /chat workspace
    let alreadySeen = false;
    try {
      alreadySeen = window.sessionStorage.getItem(INTRO_SEEN_KEY) === "1";
    } catch {}

    if (alreadySeen && replayKey === 0) {
      setLandingIntroDone(true);
      setBarProgress(1);
      const vid = videoRef.current;
      if (vid && Number.isFinite(vid.duration) && vid.duration >= INTRO_DURATION_SECONDS) {
        vid.currentTime = INTRO_DURATION_SECONDS;
      }
      return;
    }

    // Start 6-second intro on first entry (or explicit replay); UI reveals at the 7th second
    setLandingIntroDone(false);
    setBarProgress(0);

    const startTime = performance.now();
    let rafId = 0;

    const tick = (now: number) => {
      const elapsed = now - startTime;
      const vid = videoRef.current;
      const vidProgress =
        vid && !vid.paused && vid.currentTime > 0
          ? vid.currentTime / INTRO_DURATION_SECONDS
          : 0;
      const timeProgress = elapsed / INTRO_DURATION_MS;
      const combined = Math.min(1, Math.max(vidProgress, timeProgress));
      setBarProgress(combined);

      if (combined >= 1) {
        markIntroSeen();
        setLandingIntroDone(true);
        return;
      }
      rafId = window.requestAnimationFrame(tick);
    };

    rafId = window.requestAnimationFrame(tick);
    const hardTimeout = window.setTimeout(() => {
      markIntroSeen();
      setBarProgress(1);
      setLandingIntroDone(true);
    }, INTRO_DURATION_MS + 120);

    return () => {
      window.cancelAnimationFrame(rafId);
      window.clearTimeout(hardTimeout);
      setLandingIntroDone(true);
    };
  }, [replayKey, setBarProgress, setLandingIntroDone]);

  // Pause background video whenever hero leaves viewport; resume on return
  useEffect(() => {
    const section = heroSectionRef.current;
    if (!section || usePosterOnly || typeof IntersectionObserver === "undefined") return;

    const observer = new IntersectionObserver(
      (entries) => {
        const entry = entries[0];
        const vid = videoRef.current;
        if (!entry || !vid) return;
        if (entry.isIntersecting) {
          vid.play().catch(() => {});
        } else {
          vid.pause();
        }
      },
      { threshold: 0.05 }
    );

    observer.observe(section);
    return () => observer.disconnect();
  }, [usePosterOnly]);

  // Observe the hero "Chat with AI" CTA directly with IntersectionObserver for the header button
  useEffect(() => {
    const el = heroCtaRef.current;
    if (!el || typeof IntersectionObserver === "undefined") {
      setHeroCtaVisible(true);
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        const entry = entries[0];
        if (entry) {
          setHeroCtaVisible(entry.isIntersecting);
        }
      },
      {
        root: null,
        rootMargin: "-64px 0px 0px 0px",
        threshold: 0,
      }
    );

    observer.observe(el);
    return () => {
      observer.disconnect();
      setHeroCtaVisible(true);
    };
  }, [setHeroCtaVisible]);

  const handleVideoTimeUpdate = useCallback(() => {
    const vid = videoRef.current;
    if (!vid || landingIntroDone) return;
    if (vid.currentTime >= INTRO_DURATION_SECONDS) {
      try {
        window.sessionStorage.setItem(INTRO_SEEN_KEY, "1");
      } catch {}
      setBarProgress(1);
      setLandingIntroDone(true);
    }
  }, [landingIntroDone, setBarProgress, setLandingIntroDone]);

  const handleVideoError = useCallback(() => {
    try {
      window.sessionStorage.setItem(INTRO_SEEN_KEY, "1");
    } catch {}
    setUsePosterOnly(true);
    setBarProgress(1);
    setLandingIntroDone(true);
  }, [setBarProgress, setLandingIntroDone]);

  const handleSkipIntro = useCallback(() => {
    const vid = videoRef.current;
    if (vid && Number.isFinite(vid.duration) && vid.duration >= INTRO_DURATION_SECONDS) {
      vid.currentTime = INTRO_DURATION_SECONDS;
    }
    try {
      window.sessionStorage.setItem(INTRO_SEEN_KEY, "1");
    } catch {}
    setBarProgress(1);
    setLandingIntroDone(true);
  }, [setBarProgress, setLandingIntroDone]);

  const handleReplayIntro = useCallback(() => {
    if (usePosterOnly) return;
    const vid = videoRef.current;
    if (vid) {
      vid.currentTime = 0;
      vid.play().catch(() => {});
    }
    window.scrollTo({ top: 0, behavior: "smooth" });
    setReplayKey((k) => k + 1);
  }, [usePosterOnly]);

  const scrollToExplore = () => {
    const el = document.getElementById("safeguards");
    if (el) el.scrollIntoView({ behavior: "smooth" });
  };

  return (
    <section
      ref={heroSectionRef}
      className={cn(
        "relative flex w-full items-center overflow-hidden border-b border-sand bg-navy-deep transition-[min-height] duration-700 ease-out",
        landingIntroDone ? "min-h-[92svh] pt-16" : "min-h-[100svh]"
      )}
    >
      {/* Full-width Background Aerial Construction Video with Smooth Scroll Parallax */}
      <motion.div
        style={{ scale: videoScale, y: videoY }}
        className="absolute inset-0 z-0 overflow-hidden bg-navy-deep will-change-transform motion-reduce:transform-none"
      >
        {usePosterOnly ? (
          <img
            src="/video/hero-poster.jpg"
            alt="Aerial view of Project Alpha 24MW data center under construction at golden dawn"
            className="h-full w-full object-cover object-center"
          />
        ) : (
          <video
            ref={videoRef}
            autoPlay
            muted
            loop
            playsInline
            preload="metadata"
            poster="/video/hero-poster-start.jpg"
            onTimeUpdate={handleVideoTimeUpdate}
            onError={handleVideoError}
            className="h-full w-full object-cover object-center"
          >
            <source src="/video/hero.mp4" type="video/mp4" />
          </video>
        )}

        {/* Subtle cinematic frame vignette during seconds 0-6 */}
        <div
          aria-hidden="true"
          className={cn(
            "absolute inset-0 bg-gradient-to-t from-navy-deep/45 via-transparent to-navy-deep/20 transition-opacity duration-700",
            landingIntroDone ? "opacity-0" : "opacity-100"
          )}
        />

        {/* Directional Navy Readability Gradient (68% left -> 18% right) letting the aerial site breathe on the right */}
        <div
          aria-hidden="true"
          className={cn(
            "absolute inset-0 transition-opacity duration-700 ease-out motion-reduce:transition-none",
            landingIntroDone ? "opacity-100" : "opacity-0"
          )}
          style={{
            background:
              "linear-gradient(96deg, rgba(11, 26, 46, 0.76) 0%, rgba(11, 26, 46, 0.56) 44%, rgba(11, 26, 46, 0.16) 100%)",
          }}
        />
      </motion.div>

      {/* Seconds 0-6 Minimal Intro Bar + Accessible Skip Control */}
      {!landingIntroDone && (
        <div
          data-testid="hero-intro-overlay"
          className="absolute inset-x-0 bottom-0 z-20 px-4 pb-6 sm:px-8 sm:pb-8"
        >
          <div className="mx-auto max-w-site">
            <div className="flex items-center justify-between gap-4 text-xs text-beige/90">
              <div className="flex items-center gap-2.5">
                <span className="inline-block h-2 w-2 rounded-full bg-gold animate-pulse" />
                <span className="font-heading font-semibold tracking-wide text-white drop-shadow-sm">
                  Amber Computer
                </span>
                <span className="hidden text-beige/75 sm:inline">
                  · Project Alpha 24MW Data Center
                </span>
              </div>

              <button
                type="button"
                onClick={handleSkipIntro}
                data-testid="skip-intro-btn"
                className="rounded-full border border-beige/35 bg-navy-deep/55 px-3.5 py-1.5 text-xs font-medium text-beige backdrop-blur-sm transition-colors hover:border-gold hover:bg-navy-deep/80 hover:text-white cursor-pointer"
              >
                Skip intro
              </button>
            </div>

            <div className="mt-3 h-[2px] w-full overflow-hidden rounded-full bg-white/20">
              <div
                ref={progressBarRef}
                className="h-full w-full origin-left bg-gold will-change-transform"
                style={{ transform: "scaleX(0)" }}
              />
            </div>
          </div>
        </div>
      )}

      {/* Clean Full-Video Hero Copy (No floating preview card blocking the construction footage) */}
      <motion.div
        data-testid="hero-ui-stage"
        aria-hidden={!landingIntroDone}
        style={landingIntroDone ? { y: contentY, opacity: contentOpacity } : undefined}
        className={cn(
          "relative z-10 mx-auto w-full max-w-site px-4 py-16 sm:px-6 lg:py-24 transition-all duration-700 ease-out motion-reduce:transition-none",
          landingIntroDone
            ? "opacity-100 translate-y-0 pointer-events-auto visible"
            : "opacity-0 translate-y-6 pointer-events-none invisible select-none"
        )}
      >
        <motion.div
          initial={false}
          animate={landingIntroDone ? { opacity: 1, y: 0 } : { opacity: 0, y: 18 }}
          transition={{ duration: 0.55, ease: "easeOut" }}
          className="max-w-2xl"
        >
          <div
            className={cn(
              "h-[2px] bg-gold transition-all duration-700 ease-out",
              landingIntroDone ? "w-16" : "w-0"
            )}
            aria-hidden="true"
          />
          <p className="mt-4 text-sm font-medium text-beige/90">
            Construction procurement intelligence · Kaya AI Track 01
          </p>

          <h1 className="mt-3 font-heading text-[2.45rem] leading-[1.06] font-bold tracking-tight text-white drop-shadow-sm sm:text-[3.45rem] lg:text-[4rem]">
            Hand it the job. Amber handles the paperwork.
          </h1>

          <p className="mt-5 max-w-xl text-scale-18 text-beige/90 leading-relaxed">
            Ask about pending materials, delayed equipment, building progress by floor,
            or request today&apos;s project report — all inside one calm, source-verified
            chat workspace where nothing sends without your approval.
          </p>

          <div className="mt-8 flex flex-wrap items-center gap-4">
            <Link
              ref={heroCtaRef}
              href="/chat?new=1"
              data-testid="hero-chat-cta"
              tabIndex={landingIntroDone ? 0 : -1}
              className="btn-primary border border-gold/80 px-6 py-3 text-sm shadow-card hover:border-gold hover:scale-[1.02] active:scale-[0.99]"
            >
              <span>Chat with AI</span>
              <ArrowRight className="h-4 w-4" />
            </Link>
          </div>

          <div className="mt-12 grid max-w-lg grid-cols-3 gap-6 border-t border-white/20 pt-6">
            <div>
              <p className="font-heading text-2xl sm:text-3xl font-bold text-white">₹104.5 Cr</p>
              <p className="mt-0.5 text-xs text-beige/80">Tracked budget (excl. GST)</p>
            </div>
            <div>
              <p className="font-heading text-2xl sm:text-3xl font-bold text-white">100%</p>
              <p className="mt-0.5 text-xs text-beige/80">Human-approved emails</p>
            </div>
            <div>
              <p className="font-heading text-2xl sm:text-3xl font-bold text-white">0</p>
              <p className="mt-0.5 text-xs text-beige/80">Duplicate sends on retry</p>
            </div>
          </div>
        </motion.div>
      </motion.div>

      {/* Interactive Scroll-Down Cue (fades out cleanly as soon as the user scrolls) */}
      {landingIntroDone && (
        <motion.button
          type="button"
          onClick={scrollToExplore}
          style={{ opacity: scrollCueOpacity }}
          aria-label="Scroll to explore Amber Computer"
          className="absolute bottom-5 left-1/2 z-20 -translate-x-1/2 inline-flex items-center gap-2 rounded-full border border-beige/30 bg-navy-deep/55 px-4 py-1.5 text-xs font-medium text-beige/90 backdrop-blur-sm transition-colors hover:border-gold hover:text-white cursor-pointer"
        >
          <span>Scroll to explore</span>
          <motion.span
            animate={{ y: [0, 3, 0] }}
            transition={{ duration: 1.8, repeat: Infinity, ease: "easeInOut" }}
          >
            <ChevronDown className="h-3.5 w-3.5 text-gold" />
          </motion.span>
        </motion.button>
      )}

      {/* Subtle Replay Control after the 7th-second reveal */}
      {landingIntroDone && !usePosterOnly && (
        <button
          type="button"
          onClick={handleReplayIntro}
          title="Replay 6-second construction timelapse intro"
          className="absolute bottom-5 right-4 z-20 inline-flex items-center gap-1.5 rounded-full border border-beige/25 bg-navy-deep/55 px-3 py-1.5 text-[11px] font-medium text-beige/85 backdrop-blur-sm transition-colors hover:border-gold hover:bg-navy-deep/85 hover:text-white cursor-pointer"
        >
          <RotateCcw className="h-3 w-3" />
          <span>Replay intro</span>
        </button>
      )}
    </section>
  );
}
