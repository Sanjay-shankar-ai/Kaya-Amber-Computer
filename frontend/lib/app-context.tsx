"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { amberApi } from "./api-client";
import { CITATIONS, SOURCE_DOCUMENTS } from "./fixtures";
import { SourceDocumentView, SourceRef } from "./types";

export interface ToastItem {
  id: string;
  title: string;
  detail?: string;
  tone: "ok" | "warn" | "risk" | "info";
}

export type ChatThemeMode = "light" | "dark";
export type AuthModalTab = "login" | "register";

export interface AuthUser {
  user_id: string;
  full_name: string;
  email: string;
  role_title: string;
  company: string;
  created_at: string;
}

const CHAT_THEME_KEY = "amber_chat_theme";
const AUTH_TOKEN_KEY = "amber_auth_token";

async function authFetch(path: string, init?: RequestInit): Promise<any> {
  const res = await fetch(`/amber-api${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers || {}),
    },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data?.detail || `Request failed (${res.status})`);
  }
  return data;
}

interface AppContextValue {
  backendOnline: boolean;

  // Chat-only theme (applies strictly on /chat and /chatbot; never landing page)
  chatTheme: ChatThemeMode;
  setChatTheme: (theme: ChatThemeMode) => void;
  toggleChatTheme: () => void;

  // Scroll-triggered header CTA visibility (driven by IntersectionObserver on hero CTA)
  heroCtaVisible: boolean;
  setHeroCtaVisible: (visible: boolean) => void;

  // Landing page 6-second cinematic intro -> 7th-second UI reveal state
  landingIntroDone: boolean;
  setLandingIntroDone: (done: boolean) => void;

  // Source Viewer Drawer
  sourceDrawerOpen: boolean;
  activeCitation: SourceRef | null;
  activeSourceDoc: SourceDocumentView | null;
  allCitations: SourceRef[];
  openSourceViewer: (citation: SourceRef) => Promise<void>;
  closeSourceViewer: () => void;
  stepCitation: (delta: -1 | 1) => void;

  // User Authentication Modal & Session
  authUser: AuthUser | null;
  authToken: string | null;
  authModalOpen: boolean;
  authModalTab: AuthModalTab;
  setAuthModalTab: (tab: AuthModalTab) => void;
  openAuthModal: (tab?: AuthModalTab) => void;
  closeAuthModal: () => void;
  loginUser: (email: string, password: string) => Promise<void>;
  registerUser: (payload: {
    full_name: string;
    email: string;
    password: string;
    role_title?: string;
    company?: string;
  }) => Promise<void>;
  logoutUser: () => Promise<void>;

  // Toasts
  toasts: ToastItem[];
  pushToast: (title: string, detail?: string, tone?: ToastItem["tone"]) => void;
  dismissToast: (id: string) => void;
}

const AppContext = createContext<AppContextValue | null>(null);

export function AppProvider({ children }: { children: React.ReactNode }) {
  const [backendOnline, setBackendOnline] = useState(false);
  const [chatTheme, setChatThemeState] = useState<ChatThemeMode>("light");
  const [heroCtaVisible, setHeroCtaVisible] = useState(true);
  const [landingIntroDone, setLandingIntroDone] = useState(false);

  useEffect(() => {
    try {
      const saved = window.localStorage.getItem(CHAT_THEME_KEY);
      if (saved === "light" || saved === "dark") {
        setChatThemeState(saved);
      }
    } catch {}
  }, []);

  const setChatTheme = useCallback((theme: ChatThemeMode) => {
    setChatThemeState(theme);
    try {
      window.localStorage.setItem(CHAT_THEME_KEY, theme);
    } catch {}
  }, []);

  const toggleChatTheme = useCallback(() => {
    setChatThemeState((prev) => {
      const next: ChatThemeMode = prev === "dark" ? "light" : "dark";
      try {
        window.localStorage.setItem(CHAT_THEME_KEY, next);
      } catch {}
      return next;
    });
  }, []);

  const [sourceDrawerOpen, setSourceDrawerOpen] = useState(false);
  const [activeCitation, setActiveCitation] = useState<SourceRef | null>(null);
  const [activeSourceDoc, setActiveSourceDoc] = useState<SourceDocumentView | null>(null);

  const [authUser, setAuthUser] = useState<AuthUser | null>(null);
  const [authToken, setAuthToken] = useState<string | null>(null);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [authModalTab, setAuthModalTab] = useState<AuthModalTab>("login");

  const [toasts, setToasts] = useState<ToastItem[]>([]);

  useEffect(() => {
    try {
      const savedToken = window.localStorage.getItem(AUTH_TOKEN_KEY);
      if (savedToken) {
        setAuthToken(savedToken);
        authFetch("/api/auth/me", {
          headers: { Authorization: `Bearer ${savedToken}` },
        })
          .then((d) => {
            if (d?.user) setAuthUser(d.user);
          })
          .catch(() => {
            try {
              window.localStorage.removeItem(AUTH_TOKEN_KEY);
            } catch {}
            setAuthToken(null);
          });
      }
    } catch {}
  }, []);

  const pushToast = useCallback(
    (title: string, detail?: string, tone: ToastItem["tone"] = "info") => {
      const id = `t-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
      setToasts((prev) => [...prev.slice(-3), { id, title, detail, tone }]);
      window.setTimeout(() => {
        setToasts((prev) => prev.filter((x) => x.id !== id));
      }, 4500);
    },
    []
  );

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((x) => x.id !== id));
  }, []);

  // Probe live backend health silently once on mount
  useEffect(() => {
    amberApi
      .health()
      .then(() => setBackendOnline(true))
      .catch(() => setBackendOnline(false));
  }, []);

  const allCitations = Object.values(CITATIONS);

  const openSourceViewer = useCallback(
    async (citation: SourceRef) => {
      setActiveCitation(citation);
      setSourceDrawerOpen(true);

      const key = `${citation.document}|${citation.locator}`;
      if (backendOnline) {
        try {
          const doc = await amberApi.fetchSource(citation.document, citation.locator);
          setActiveSourceDoc(doc);
          return;
        } catch {
          // fallback cleanly to fixture or inline excerpt view
        }
      }
      if (SOURCE_DOCUMENTS[key]) {
        setActiveSourceDoc(SOURCE_DOCUMENTS[key]);
      } else {
        setActiveSourceDoc({
          document: citation.document,
          title: citation.document.toUpperCase(),
          source_type: citation.source_type,
          locator: citation.locator,
          pdf_lines: [
            { lineNo: 1, text: `SOURCE LOCATOR: ${citation.locator}` },
            { lineNo: 2, text: citation.excerpt, highlight: true },
          ],
          cited_by: citation.citedBy || ["Active Query Finding"],
        });
      }
    },
    [backendOnline]
  );

  const closeSourceViewer = useCallback(() => {
    setSourceDrawerOpen(false);
  }, []);

  const stepCitation = useCallback(
    (delta: -1 | 1) => {
      if (!activeCitation) return;
      const idx = allCitations.findIndex(
        (c) => c.document === activeCitation.document && c.locator === activeCitation.locator
      );
      if (idx === -1) return;
      const next = allCitations[(idx + delta + allCitations.length) % allCitations.length];
      void openSourceViewer(next);
    },
    [activeCitation, allCitations, openSourceViewer]
  );

  const openAuthModal = useCallback((tab: AuthModalTab = "login") => {
    setAuthModalTab(tab);
    setAuthModalOpen(true);
  }, []);

  const closeAuthModal = useCallback(() => {
    setAuthModalOpen(false);
  }, []);

  const loginUser = useCallback(
    async (email: string, password: string) => {
      const data = await authFetch("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      setAuthUser(data.user);
      setAuthToken(data.token);
      try {
        window.localStorage.setItem(AUTH_TOKEN_KEY, data.token);
      } catch {}
      setAuthModalOpen(false);
      pushToast("Signed in", `Welcome back, ${data.user.full_name}.`, "ok");
    },
    [pushToast]
  );

  const registerUser = useCallback(
    async (payload: {
      full_name: string;
      email: string;
      password: string;
      role_title?: string;
      company?: string;
    }) => {
      const data = await authFetch("/api/auth/register", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      setAuthUser(data.user);
      setAuthToken(data.token);
      try {
        window.localStorage.setItem(AUTH_TOKEN_KEY, data.token);
      } catch {}
      setAuthModalOpen(false);
      pushToast("Account created", `Signed in as ${data.user.full_name}.`, "ok");
    },
    [pushToast]
  );

  const logoutUser = useCallback(async () => {
    const tok = authToken;
    setAuthUser(null);
    setAuthToken(null);
    setAuthModalOpen(false);
    try {
      window.localStorage.removeItem(AUTH_TOKEN_KEY);
    } catch {}
    if (tok) {
      await authFetch("/api/auth/logout", {
        method: "POST",
        headers: { Authorization: `Bearer ${tok}` },
      }).catch(() => {});
    }
    pushToast("Signed out", "You have been signed out.", "info");
  }, [authToken, pushToast]);

  return (
    <AppContext.Provider
      value={{
        backendOnline,
        chatTheme,
        setChatTheme,
        toggleChatTheme,
        heroCtaVisible,
        setHeroCtaVisible,
        landingIntroDone,
        setLandingIntroDone,
        sourceDrawerOpen,
        activeCitation,
        activeSourceDoc,
        allCitations,
        openSourceViewer,
        closeSourceViewer,
        stepCitation,
        authUser,
        authToken,
        authModalOpen,
        authModalTab,
        setAuthModalTab,
        openAuthModal,
        closeAuthModal,
        loginUser,
        registerUser,
        logoutUser,
        toasts,
        pushToast,
        dismissToast,
      }}
    >
      {children}
    </AppContext.Provider>
  );
}

export function useApp() {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error("useApp must be used inside AppProvider");
  return ctx;
}
