"use client";

import React, { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import {
  AlertCircle,
  ArrowUp,
  Bell,
  BookOpen,
  Building2,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Circle,
  FastForward,
  History,
  Loader2,
  MailPlus,
  MessageSquare,
  Mic,
  MicOff,
  Paperclip,
  Plus,
  RefreshCw,
  RotateCcw,
  TrendingUp,
  X,
} from "lucide-react";
import {
  BudgetAlertsListResponse,
  ChatQueryResponse,
  ConversationDetailResponse,
  ConversationRecord,
  FloorDetail,
  FloorOverviewItem,
  MemoryListResponse,
  PendingItem,
  PendingListResponse,
  ProductChipItem,
  ProductDetail,
  ProjectHighlightTarget,
  ProjectSummary,
  RecoveryNotice,
  ReportCardPayload,
  VendorBudgetAlert,
  VendorEmailDraftApproval,
  chatApi,
} from "@/lib/chat-api";
import { useApp } from "@/lib/app-context";
import { cn, formatIndianDate } from "@/lib/utils";
import {
  ConversationHistorySidebar,
  ConversationTopBar,
} from "@/components/chat/conversation-bar";
import {
  ChatbotRightSidebar,
  FollowupSplitPopupModal,
} from "@/components/chat/right-context-panel";
import { WorkspaceDrawers } from "@/components/chat/workspace-drawers";
import { AuditLogDrawer } from "@/components/chat/audit-log-drawer";
import { ChatTurnItem, ChatTurnView } from "@/components/chat/query-cards";
import type { SourcingCardActions, SourcingCardActionTarget } from "@/components/chat/sourcing-cards";
import { ReportViewerModal } from "@/components/chat/report-modal";
import { ProjectView } from "@/components/project/project-view";
import { FloorDetailModal } from "@/components/project/floor-modal";
import { ProductDetailModal } from "@/components/project/product-modal";

const SESSION_ID = "CHAT-ALPHA-MAIN";
const ACTIVE_CONV_KEY = "amber_active_conversation_id";
const RECOVERY_ACK_BOOT_KEY = "amber_recovery_ack_boot";
const PROJECT_VIEW_CACHE_KEY = "amber_project_view_cache_v1";

interface ProjectViewCacheSnapshot {
  summary: ProjectSummary | null;
  floors: FloorOverviewItem[];
  products: ProductChipItem[];
  pending: PendingListResponse | null;
  conversations: ConversationRecord[] | null;
}

const _memProjectCache: ProjectViewCacheSnapshot = {
  summary: null,
  floors: [],
  products: [],
  pending: null,
  conversations: null,
};

function readWarmProjectCache(): ProjectViewCacheSnapshot {
  if (_memProjectCache.summary || _memProjectCache.floors.length > 0) {
    return _memProjectCache;
  }
  if (typeof window !== "undefined") {
    try {
      const raw = window.sessionStorage.getItem(PROJECT_VIEW_CACHE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw) as Partial<ProjectViewCacheSnapshot>;
        _memProjectCache.summary = parsed.summary ?? null;
        _memProjectCache.floors = Array.isArray(parsed.floors) ? parsed.floors : [];
        _memProjectCache.products = Array.isArray(parsed.products) ? parsed.products : [];
        _memProjectCache.pending = parsed.pending ?? null;
        _memProjectCache.conversations = Array.isArray(parsed.conversations)
          ? parsed.conversations
          : null;
      }
    } catch {}
  }
  return _memProjectCache;
}

function writeWarmProjectCache(patch: Partial<ProjectViewCacheSnapshot>): void {
  Object.assign(_memProjectCache, patch);
  if (typeof window !== "undefined") {
    try {
      window.sessionStorage.setItem(PROJECT_VIEW_CACHE_KEY, JSON.stringify(_memProjectCache));
    } catch {}
  }
}

const PROJECT_TASK_PATTERN =
  /\b(floor|floors|material|materials|product|products|delay|delayed|delays|late|overdue|vendor|vendors|supplier|suppliers|rfq|rfqs|quote|quotes|quotation|quotations|budget|cost|spent|spend|po\b|purchase|report|reports|pdf|docx|upload|document|documents|project\s*alpha|status|progress|schedule|completion|variance|submittal|switchgear|chiller|chillers|generator|generators|crah|pdu|pdus|busway|transformer|concrete|rebar|conduit|compare|cheapest|alternate|email|mail|chase|follow[- ]?up|audit|summary|overview|reminder|reminders|remainder|remainders|pending|waiting)\b/i;

const CONVERSATIONAL_PATTERN =
  /^(?:hi+|hello+|hey+|helo+|hii+|yo+|hiya|namaste|greetings|good\s+(?:morning|afternoon|evening|night|day)|how\s+(?:are\s+you|r\s+u|is\s+it\s+going)|what'?s\s+up|whats\s+up|are\s+you\s+there|you\s+there|thanks?(?:\s+you|\s+a\s+lot|\s+so\s+much)?|thx|ty|ok(?:ay)?|got\s+it|sounds?\s+good|cool|great|nice|awesome|perfect|bye+|goodbye|see\s+you(?:\s+later)?|who\s+are\s+you|what\s+are\s+you|what\s+can\s+you\s+do|how\s+can\s+you\s+help(?:\s+me)?|introduce\s+yourself)(?:\s+(?:amber|assistant|bro|bot|mate|there|please))?[\s!?.]*$/i;

function getLoadingStepsForQuery(query: string): string[] | null {
  const q = (query || "").trim();
  if (!q) return null;
  if (
    CONVERSATIONAL_PATTERN.test(q) ||
    (!PROJECT_TASK_PATTERN.test(q) && q.split(/\s+/).length <= 5)
  ) {
    return null;
  }
  const low = q.toLowerCase();
  if (/\b(reminder|reminders|remainder|remainders|pending|waiting|missed)\b/.test(low)) {
    return [
      "Checking active reminders & RFQs...",
      "Fetching pending approvals & vendor updates...",
      "Formatting your reminder summary...",
    ];
  }
  if (/\b(reports?|pdf|docx|brief)\b/.test(low)) {
    return [
      "Analyzing report request & compiling project metrics...",
      "Drafting executive report summary...",
      "Preparing downloadable report card...",
    ];
  }
  if (/\b(rank|ranking|performance|communication speed|on-time)\b/.test(low) && /\b(vendor|vendors|supplier|suppliers)\b/.test(low)) {
    return [
      "Analyzing vendor performance...",
      "Comparing delivery and communication records...",
      "Computing weighted vendor rankings...",
    ];
  }
  if (/\b(vendor|vendors|supplier|rfq|quote|quotes|quotation|compare|cheapest|email|mail|follow)\b/.test(low)) {
    return [
      "Checking vendor directory & quotes...",
      "Comparing pricing & delivery lead times...",
      "Preparing grounded response...",
    ];
  }
  if (/\b(delay|delayed|delays|late|overdue|schedule|behind|finish on time|critical)\b/.test(low)) {
    return [
      "Checking delivery dates & schedule...",
      "Analyzing critical-path delays...",
      "Summarizing schedule impact...",
    ];
  }
  if (/\b(budget|cost|spent|spend|committed|paid|variance|po\b|money|price)\b/.test(low)) {
    return [
      "Checking approved budget & POs...",
      "Reviewing committed spend & variance...",
      "Summarizing financial figures...",
    ];
  }
  if (/\b(upload|document|documents|doc|contact|phone|mobile|memory)\b/.test(low)) {
    return [
      "Searching uploaded documents...",
      "Checking saved vendor contacts...",
      "Preparing grounded answer...",
    ];
  }
  if (/\b(floor|floors|material|materials|product|products|bom|inventory|on site|yet to arrive)\b/.test(low)) {
    return [
      "Searching 30 materials & 7 floors...",
      "Checking site stock & purchase orders...",
      "Preparing verified summary...",
    ];
  }
  return [
    "Analyzing your request...",
    "Searching Project Alpha records...",
    "Preparing verified response...",
  ];
}

interface SpeechRecognitionAlternativeLike {
  transcript: string;
}

interface SpeechRecognitionResultLike {
  isFinal: boolean;
  length: number;
  0: SpeechRecognitionAlternativeLike;
}

interface SpeechRecognitionEventLike {
  results: ArrayLike<SpeechRecognitionResultLike>;
}

interface SpeechRecognitionErrorEventLike {
  error: string;
}

interface SpeechRecognitionLike {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: SpeechRecognitionErrorEventLike) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
}

type SpeechRecognitionCtor = new () => SpeechRecognitionLike;

const EMPTY_SUGGESTIONS = [
  "Which materials are yet to arrive?",
  "Why is the project delayed?",
  "Compare delayed vendors and find cheaper alternatives",
  "Generate today's report",
];

function nowClock(): string {
  return new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function isoToClock(iso?: string): string {
  if (!iso) return nowClock();
  try {
    return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  } catch {
    return nowClock();
  }
}

function formatInrCompact(value?: number | null): string {
  if (typeof value !== "number" || Number.isNaN(value)) return "—";
  return `₹${Math.round(value).toLocaleString("en-IN")}`;
}

export type ChatWorkspaceMode = "split" | "standalone";

function ChatWorkspaceInner({ mode }: { mode: ChatWorkspaceMode }) {
  const isStandalone = mode === "standalone";
  const searchParams = useSearchParams();
  const isDevMode = searchParams.get("dev") === "1";
  const wantsNewChat = searchParams.get("new") === "1";
  const { pushToast, setLandingIntroDone, authUser } = useApp();
  const prevAuthUidRef = useRef<string | null>(null);

  // Persistent Conversations — switched via compact ConversationTopBar or standalone left sidebar
  const [conversations, setConversations] = useState<ConversationRecord[]>([]);
  const conversationsRef = useRef<ConversationRecord[]>([]);
  const [activeConvId, setActiveConvId] = useState<string | null>(null);
  const [switchingConv, setSwitchingConv] = useState(false);
  const openConvSeqRef = useRef(0);

  // Mobile Tab State ("chat" | "project") & standalone mobile sidebars
  const [mobileTab, setMobileTab] = useState<"chat" | "project">("chat");
  const [mobileHistoryOpen, setMobileHistoryOpen] = useState(false);
  const [mobileRightOpen, setMobileRightOpen] = useState(false);

  // Desktop Resizable Right Chat Width (default ~460px)
  const [chatWidth, setChatWidth] = useState(460);
  const draggingRef = useRef(false);

  // Chat Thread State
  const [turns, setTurns] = useState<ChatTurnItem[]>([]);
  const [draftStates, setDraftStates] = useState<Record<string, VendorEmailDraftApproval>>({});
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [loadingStep, setLoadingStep] = useState(0);
  const [activeLoadingSteps, setActiveLoadingSteps] = useState<string[] | null>(null);
  const [progressChecklist, setProgressChecklist] = useState<
    { label: string; status: "done" | "in_progress" | "pending" }[]
  >([]);
  const [streamProgress, setStreamProgress] = useState<{
    mode: "typing" | "steps";
    label: string;
  } | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [recoveryNotice, setRecoveryNotice] = useState<RecoveryNotice | null>(null);

  // Vendor Budget Increase Return Reminders
  const [budgetAlerts, setBudgetAlerts] = useState<BudgetAlertsListResponse>({
    session_id: SESSION_ID,
    pending_count: 0,
    alerts: [],
  });
  const [ackingAlertId, setAckingAlertId] = useState<string | null>(null);
  const [budgetAlertsExpanded, setBudgetAlertsExpanded] = useState(false);
  const [briefingReminders, setBriefingReminders] = useState<string[]>([]);
  const [showBriefingBanner, setShowBriefingBanner] = useState(true);

  // Passive Pending State
  const [pending, setPending] = useState<PendingListResponse>({
    count: 0,
    items: [],
    simulated_day: 1,
    as_of_date: "2026-08-10",
  });
  const [pendingDrawerOpen, setPendingDrawerOpen] = useState(false);
  const [followupPopupItemId, setFollowupPopupItemId] = useState<string | null>(null);

  // Uploaded Document & Vendor Contact Memory State
  const [memory, setMemory] = useState<MemoryListResponse>({
    session_id: SESSION_ID,
    documents_count: 0,
    contacts_count: 0,
    documents: [],
    vendor_contacts: [],
  });
  const [memoryDrawerOpen, setMemoryDrawerOpen] = useState(false);
  const [auditDrawerOpen, setAuditDrawerOpen] = useState(false);
  const [uploadingDoc, setUploadingDoc] = useState(false);
  const [isDraggingFile, setIsDraggingFile] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  // Interactive Project View State (Center Panel in split mode)
  const [summary, setSummary] = useState<ProjectSummary | null>(null);
  const [floors, setFloors] = useState<FloorOverviewItem[]>([]);
  const [products, setProducts] = useState<ProductChipItem[]>([]);
  const [projectLoading, setProjectLoading] = useState(!isStandalone);
  const [projectError, setProjectError] = useState<string | null>(null);
  const [highlightTarget, setHighlightTarget] = useState<ProjectHighlightTarget | null>(null);

  // Floor & Product Accessible Popups
  const [selectedFloor, setSelectedFloor] = useState<FloorDetail | null>(null);
  const [floorLoading, setFloorLoading] = useState(false);
  const [selectedProduct, setSelectedProduct] = useState<ProductDetail | null>(null);
  const [productLoading, setProductLoading] = useState(false);

  // On-Demand Report Preview Modal
  const [activeReportCard, setActiveReportCard] = useState<ReportCardPayload | null>(null);

  const feedEndRef = useRef<HTMLDivElement | null>(null);
  const latestUserTurnRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const bootedRef = useRef(false);

  // Voice dictation (Web Speech API)
  const [isListening, setIsListening] = useState(false);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const voiceBaseTextRef = useRef("");

  const stopVoiceInput = useCallback(() => {
    try {
      recognitionRef.current?.stop();
    } catch {
      // ignore if already stopped
    }
    recognitionRef.current = null;
    setIsListening(false);
  }, []);

  useEffect(() => {
    return () => {
      try {
        recognitionRef.current?.stop();
      } catch {}
    };
  }, []);

  const toggleVoiceInput = useCallback(() => {
    if (isListening) {
      stopVoiceInput();
      window.setTimeout(() => textareaRef.current?.focus(), 40);
      return;
    }

    if (typeof window === "undefined") return;
    const win = window as Window & {
      SpeechRecognition?: SpeechRecognitionCtor;
      webkitSpeechRecognition?: SpeechRecognitionCtor;
    };
    const SpeechRec = win.SpeechRecognition || win.webkitSpeechRecognition;
    if (!SpeechRec) {
      pushToast(
        "Voice input unavailable",
        "Use Chrome, Edge, or Safari on localhost/HTTPS to dictate by voice.",
        "warn"
      );
      return;
    }

    try {
      const recognition = new SpeechRec();
      recognition.continuous = true;
      recognition.interimResults = true;
      recognition.lang = navigator.language || "en-US";
      voiceBaseTextRef.current = input.trim();

      recognition.onresult = (event: SpeechRecognitionEventLike) => {
        let finalSeg = "";
        let interimSeg = "";
        for (let i = 0; i < event.results.length; i++) {
          const res = event.results[i];
          const txt = res[0]?.transcript || "";
          if (res.isFinal) {
            finalSeg += txt;
          } else {
            interimSeg += txt;
          }
        }
        const spoken = `${finalSeg}${interimSeg}`.trim();
        const base = voiceBaseTextRef.current;
        setInput(base && spoken ? `${base} ${spoken}` : base || spoken);
      };

      recognition.onerror = (event: SpeechRecognitionErrorEventLike) => {
        recognitionRef.current = null;
        setIsListening(false);
        if (event.error === "not-allowed" || event.error === "service-not-allowed") {
          pushToast(
            "Microphone access blocked",
            "Allow microphone permission in browser site settings to use voice input.",
            "warn"
          );
        } else if (event.error !== "aborted" && event.error !== "no-speech") {
          pushToast("Voice input stopped", `Speech error: ${event.error}`, "info");
        }
      };

      recognition.onend = () => {
        recognitionRef.current = null;
        setIsListening(false);
      };

      recognitionRef.current = recognition;
      setIsListening(true);
      recognition.start();
    } catch {
      recognitionRef.current = null;
      setIsListening(false);
      pushToast("Could not start microphone", "Check browser microphone permissions.", "warn");
    }
  }, [input, isListening, pushToast, stopVoiceInput]);

  const refreshProjectView = useCallback(async () => {
    if (isStandalone) return;
    if (!_memProjectCache.summary) {
      setProjectLoading(true);
    }
    setProjectError(null);
    const pFloors = chatApi
      .fetchProjectFloors(SESSION_ID)
      .then((flData) => {
        setFloors(flData);
        writeWarmProjectCache({ floors: flData });
      });
    const pSummary = chatApi
      .fetchProjectSummary(SESSION_ID)
      .then((sumData) => {
        setSummary(sumData);
        setProjectLoading(false);
        writeWarmProjectCache({ summary: sumData });
      });
    const pProducts = chatApi
      .fetchProjectProducts(SESSION_ID)
      .then((prData) => {
        setProducts(prData);
        writeWarmProjectCache({ products: prData });
      });
    try {
      await Promise.all([pFloors, pSummary, pProducts]);
    } catch (err) {
      if (!_memProjectCache.summary) {
        setProjectError(
          err instanceof Error ? err.message : "Could not load project details from backend."
        );
      }
    } finally {
      setProjectLoading(false);
    }
  }, [isStandalone]);

  const refreshPending = useCallback(async () => {
    try {
      const data = await chatApi.fetchPending(SESSION_ID);
      setPending(data);
      writeWarmProjectCache({ pending: data });
    } catch {
      // Quietly tolerate temporary offline state
    }
  }, []);

  const refreshBudgetAlerts = useCallback(async () => {
    try {
      const data = await chatApi.fetchBudgetAlerts(SESSION_ID);
      setBudgetAlerts(data);
    } catch {
      // Quietly tolerate temporary offline state
    }
  }, []);

  const refreshMemory = useCallback(async () => {
    try {
      const data = await chatApi.listMemory(SESSION_ID);
      setMemory(data);
    } catch {
      // Quietly tolerate temporary offline state
    }
  }, []);

  const refreshConversations = useCallback(async () => {
    try {
      const list = await chatApi.listConversations(SESSION_ID);
      conversationsRef.current = list;
      setConversations(list);
      return list;
    } catch {
      return [];
    }
  }, []);

  const applyConversationDetail = useCallback((detail: ConversationDetailResponse) => {
    const orderedMessages = detail.messages
      .map((m, idx) => ({ m, idx }))
      .sort((a, b) => {
        const ta = a.m.created_at || "";
        const tb = b.m.created_at || "";
        if (ta !== tb) return ta < tb ? -1 : 1;
        return a.idx - b.idx;
      })
      .map((entry) => entry.m);
    const restoredDrafts: Record<string, VendorEmailDraftApproval> = {};
    const restoredTurns: ChatTurnItem[] = orderedMessages.map((m) => {
      if (m.role === "user") {
        return {
          id: m.message_id,
          role: "user",
          timestamp: isoToClock(m.created_at),
          text: m.content,
        };
      }
      if (m.payload?.email_drafts) {
        for (const d of m.payload.email_drafts) {
          restoredDrafts[d.approval_id] = d;
        }
      }
      return {
        id: m.message_id,
        role: "assistant",
        timestamp: isoToClock(m.created_at),
        response: m.payload || undefined,
        text: m.content,
      };
    });
    setDraftStates(restoredDrafts);
    setTurns(restoredTurns);
  }, []);

  const openConversation = useCallback(
    async (convId: string) => {
      const reqSeq = ++openConvSeqRef.current;
      // Instant UI highlight & session tracking on click (0ms latency)
      setActiveConvId(convId);
      setErrorMsg(null);
      if (typeof window !== "undefined") {
        window.sessionStorage.setItem(ACTIVE_CONV_KEY, convId);
      }

      const cached = chatApi.getCachedConversation(convId);
      if (cached) {
        applyConversationDetail(cached);
        setSwitchingConv(false);
        const listMeta = conversationsRef.current.find((c) => c.conversation_id === convId);
        // Only revalidate silently if server updated_at differs from cached copy
        if (
          listMeta?.updated_at &&
          cached.conversation?.updated_at &&
          listMeta.updated_at !== cached.conversation.updated_at
        ) {
          void chatApi
            .getConversation(convId, { forceRefresh: true })
            .then((fresh) => {
              if (reqSeq === openConvSeqRef.current) {
                applyConversationDetail(fresh);
              }
            })
            .catch(() => {});
        }
        return;
      }

      setTurns([]);
      setDraftStates({});
      setSwitchingConv(true);
      try {
        const detail = await chatApi.getConversation(convId);
        if (reqSeq !== openConvSeqRef.current) return;
        applyConversationDetail(detail);
      } catch {
        // ignore if deleted
      } finally {
        if (reqSeq === openConvSeqRef.current) {
          setSwitchingConv(false);
        }
      }
    },
    [applyConversationDetail]
  );

  const startFreshChat = useCallback(() => {
    openConvSeqRef.current += 1;
    setSwitchingConv(false);
    setActiveConvId(null);
    setTurns([]);
    setDraftStates({});
    setErrorMsg(null);
    if (typeof window !== "undefined") {
      window.sessionStorage.removeItem(ACTIVE_CONV_KEY);
    }
  }, []);

  // Boot: hydrate warm cache immediately (zero blank skeleton flash across /chat <-> /chatbot navigation), then revalidate in background
  useEffect(() => {
    if (bootedRef.current) return;
    bootedRef.current = true;
    try {
      if (typeof window !== "undefined") {
        window.sessionStorage.setItem("amber_intro_seen", "1");
      }
    } catch {}
    setLandingIntroDone(true);

    const cached = readWarmProjectCache();
    if (!isStandalone) {
      if (cached.summary) {
        setSummary(cached.summary);
        setProjectLoading(false);
      }
      if (cached.floors.length > 0) setFloors(cached.floors);
      if (cached.products.length > 0) setProducts(cached.products);
    }
    if (cached.pending) setPending(cached.pending);
    if (cached.conversations && cached.conversations.length > 0) {
      setConversations(cached.conversations);
    }

    void refreshProjectView();
    void refreshPending();
    void refreshBudgetAlerts();
    void refreshMemory();
    void fetch(`${process.env.NEXT_PUBLIC_AMBER_API_URL || "http://127.0.0.1:8100"}/api/chat/briefing?session_id=${SESSION_ID}`, {
      cache: "no-store",
    })
      .then((r) => (r.ok ? r.json() : null))
      .then((b) => {
        if (b && Array.isArray(b.reminders) && b.reminders.length > 0) {
          setBriefingReminders(b.reminders);
        }
      })
      .catch(() => {});
    void chatApi
      .fetchRecovery(SESSION_ID)
      .then((rec) => {
        const hasRealCrashRecovery =
          rec.resumed && (rec.recovered_sends > 0 || rec.duplicates_prevented > 0);
        if (!hasRealCrashRecovery) return;
        const ackBoot =
          typeof window !== "undefined"
            ? window.sessionStorage.getItem(RECOVERY_ACK_BOOT_KEY)
            : null;
        if (!rec.boot_id || ackBoot !== rec.boot_id) {
          setRecoveryNotice(rec);
        }
      })
      .catch(() => {});

    void refreshConversations().then((list) => {
      if (wantsNewChat) {
        startFreshChat();
        if (list.length > 0) {
          void chatApi.prefetchConversationsBatch(list.slice(0, 6).map((c) => c.conversation_id));
        }
        return;
      }
      const savedId =
        typeof window !== "undefined" ? window.sessionStorage.getItem(ACTIVE_CONV_KEY) : null;
      let targetId: string | null = null;
      if (savedId && list.some((c) => c.conversation_id === savedId)) {
        targetId = savedId;
        void openConversation(savedId);
      } else if (list.length > 0 && !wantsNewChat) {
        // Reload restores the most recent open conversation automatically
        targetId = list[0].conversation_id;
        void openConversation(targetId);
      }
      const bgIds = list
        .map((c) => c.conversation_id)
        .filter((id) => id !== targetId)
        .slice(0, 6);
      if (bgIds.length > 0) {
        void chatApi.prefetchConversationsBatch(bgIds);
      }
    });
  }, [
    wantsNewChat,
    refreshProjectView,
    refreshPending,
    refreshBudgetAlerts,
    refreshMemory,
    refreshConversations,
    openConversation,
    startFreshChat,
    setLandingIntroDone,
  ]);

  // Re-scope conversation list cleanly if authenticated user signs in, switches, or logs out
  useEffect(() => {
    const uid = authUser?.user_id || "guest";
    if (prevAuthUidRef.current === null) {
      prevAuthUidRef.current = uid;
      return;
    }
    if (prevAuthUidRef.current === uid) return;
    prevAuthUidRef.current = uid;
    chatApi.invalidateConversationCache();
    startFreshChat();
    void refreshConversations().then((list) => {
      if (list.length > 0 && !wantsNewChat) {
        const firstId = list[0].conversation_id;
        void openConversation(firstId);
        const bgIds = list.slice(1, 7).map((c) => c.conversation_id);
        if (bgIds.length > 0) {
          void chatApi.prefetchConversationsBatch(bgIds);
        }
      }
    });
  }, [authUser?.user_id, wantsNewChat, startFreshChat, refreshConversations, openConversation]);

  // Passive pending & budget alert polling + immediate return detection when user focuses / returns to tab
  useEffect(() => {
    const timer = window.setInterval(() => {
      void refreshPending();
      void refreshBudgetAlerts();
    }, 30000);

    const onReturnCheck = () => {
      if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
      void refreshPending();
      void refreshBudgetAlerts();
    };

    window.addEventListener("focus", onReturnCheck);
    document.addEventListener("visibilitychange", onReturnCheck);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", onReturnCheck);
      document.removeEventListener("visibilitychange", onReturnCheck);
    };
  }, [refreshPending, refreshBudgetAlerts]);

  // Resizable right chat column drag handlers (split mode only)
  useEffect(() => {
    if (isStandalone) return;
    const onMove = (e: MouseEvent) => {
      if (!draggingRef.current) return;
      const nextWidth = window.innerWidth - e.clientX;
      setChatWidth(Math.min(560, Math.max(340, nextWidth)));
    };
    const onUp = () => {
      draggingRef.current = false;
      document.body.style.cursor = "";
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    return () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
  }, [isStandalone]);

  useEffect(() => {
    if (!loading || !activeLoadingSteps || activeLoadingSteps.length === 0) {
      setLoadingStep(0);
      return;
    }
    setLoadingStep(0);
    const maxIdx = activeLoadingSteps.length - 1;
    const id = window.setInterval(() => {
      setLoadingStep((s) => Math.min(maxIdx, s + 1));
    }, 850);
    return () => window.clearInterval(id);
  }, [loading, activeLoadingSteps]);

  useEffect(() => {
    if (turns.length === 0) return;
    const lastTurn = turns[turns.length - 1];
    if (!loading && lastTurn?.role === "assistant" && latestUserTurnRef.current) {
      // Keep the user's question cleanly visible at the top of its answer
      latestUserTurnRef.current.scrollIntoView({ behavior: "smooth", block: "start" });
    } else {
      feedEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
    }
  }, [turns.length, loading, turns]);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 96)}px`;
  }, [input]);

  const handleOpenFloor = useCallback(
    async (floorId: string) => {
      setSelectedProduct(null);
      setFloorLoading(true);
      try {
        const detail = await chatApi.fetchFloorDetail(floorId, SESSION_ID);
        setSelectedFloor(detail);
      } catch (err) {
        pushToast("Could not load floor", err instanceof Error ? err.message : "", "risk");
      } finally {
        setFloorLoading(false);
      }
    },
    [pushToast]
  );

  const handleOpenProduct = useCallback(
    async (code: string) => {
      setSelectedFloor(null);
      setProductLoading(true);
      try {
        const detail = await chatApi.fetchProductDetail(code, SESSION_ID);
        setSelectedProduct(detail);
      } catch (err) {
        pushToast("Could not load product", err instanceof Error ? err.message : "", "risk");
      } finally {
        setProductLoading(false);
      }
    },
    [pushToast]
  );

  const handleHighlightFromChat = useCallback(
    (target: ProjectHighlightTarget) => {
      setHighlightTarget(target);
      if (!isStandalone) {
        setMobileTab("project");
      }
      if (target.kind === "floor") {
        void handleOpenFloor(target.id);
      } else {
        void handleOpenProduct(target.id);
      }
    },
    [handleOpenFloor, handleOpenProduct, isStandalone]
  );

  const sendQueryRef = useRef<(rawText: string) => Promise<void>>(async () => {});
  const handleFollowUp = useCallback((prompt: string) => {
    void sendQueryRef.current(prompt);
  }, []);
  const handleOpenAuditLog = useCallback(() => {
    setAuditDrawerOpen(true);
  }, []);

  const sendQuery = useCallback(
    async (rawText: string) => {
      const text = rawText.trim();
      if (!text || loading) return;
      stopVoiceInput();
      setErrorMsg(null);
      setInput("");
      setMobileTab("chat");
      setRecoveryNotice((prev) => {
        if (prev?.boot_id && typeof window !== "undefined") {
          window.sessionStorage.setItem(RECOVERY_ACK_BOOT_KEY, prev.boot_id);
        }
        return null;
      });

      // Avoid a blocking round-trip before Turn 1 streaming; backend _persist_turn creates the row atomically
      let convId = activeConvId;
      if (!convId) {
        const randHex =
          typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
            ? crypto.randomUUID().replace(/-/g, "").slice(0, 8).toUpperCase()
            : Math.random().toString(16).slice(2, 10).toUpperCase();
        convId = `CONV-${randHex}`;
        setActiveConvId(convId);
        if (typeof window !== "undefined") {
          window.sessionStorage.setItem(ACTIVE_CONV_KEY, convId);
        }
      }

      const userTurn: ChatTurnItem = {
        id: `u-${Date.now()}`,
        role: "user",
        timestamp: nowClock(),
        text,
      };
      setTurns((prev) => [...prev, userTurn]);
      const localSteps = getLoadingStepsForQuery(text);
      setActiveLoadingSteps(localSteps);
      setProgressChecklist(
        localSteps
          ? localSteps.map((lbl, idx) => ({
              label: lbl.replace(/\.{3}$/, ""),
              status: idx === 0 ? "in_progress" : "pending",
            }))
          : []
      );
      setStreamProgress(
        localSteps
          ? { mode: "steps", label: localSteps[0] }
          : { mode: "typing", label: "Amber is replying..." }
      );
      setLoading(true);

      try {
        const res = await chatApi.queryStream(
          text,
          SESSION_ID,
          convId || undefined,
          (prog) => {
            setStreamProgress({ mode: prog.mode, label: prog.label });
            if (prog.mode === "steps" && prog.label) {
              const clean = prog.label.replace(/\.{3}$/, "").trim();
              setProgressChecklist((prev) => {
                const matchIdx = prev.findIndex(
                  (it) => it.label.toLowerCase() === clean.toLowerCase()
                );
                if (matchIdx >= 0) {
                  return prev.map((it, idx) => ({
                    ...it,
                    status: idx < matchIdx ? "done" : idx === matchIdx ? "in_progress" : "pending",
                  }));
                }
                const doneItems = prev
                  .filter((it) => it.status !== "pending")
                  .map((it) => ({ ...it, status: "done" as const }));
                const pendingItems = prev.filter((it) => it.status === "pending");
                return [
                  ...doneItems,
                  { label: clean, status: "in_progress" as const },
                  ...pendingItems,
                ].slice(0, 6);
              });
            }
          },
          (partial) => {
            if (partial?.answer_text) {
              setProgressChecklist((prev) =>
                prev.map((it) => ({ ...it, status: "done" as const }))
              );
              setStreamProgress({ mode: "typing", label: partial.answer_text });
            }
          }
        );
        if (res.email_drafts.length > 0) {
          setDraftStates((prev) => {
            const next = { ...prev };
            for (const d of res.email_drafts) {
              next[d.approval_id] = d;
            }
            return next;
          });
        }
        const assistantTurn: ChatTurnItem = {
          id: res.query_id,
          role: "assistant",
          timestamp: nowClock(),
          response: res,
        };
        setTurns((prev) => [...prev, assistantTurn]);
        if (convId) {
          chatApi.invalidateConversationCache(convId);
        }
        setLoading(false);
        setActiveLoadingSteps(null);
        setProgressChecklist([]);
        setStreamProgress(null);

        if (res.scope_note?.startsWith("floor_progress_updated") && res.highlight_target) {
          setHighlightTarget(res.highlight_target);
          pushToast(
            "Building view updated",
            `${res.highlight_target.label} progress synced.`,
            "ok"
          );
          if (
            selectedFloor &&
            selectedFloor.floor_id.toUpperCase() === res.highlight_target.id.toUpperCase()
          ) {
            void chatApi
              .fetchFloorDetail(res.highlight_target.id, SESSION_ID)
              .then((detail) => setSelectedFloor(detail))
              .catch(() => {});
          }
        }
        if (res.intent !== "conversational" && res.intent !== "out_of_scope") {
          void Promise.all([
            refreshPending(),
            refreshBudgetAlerts(),
            refreshConversations(),
            ...(res.scope_note?.startsWith("floor_progress_updated") || res.report_card
              ? [refreshProjectView()]
              : []),
          ]);
        } else {
          void refreshConversations();
        }
      } catch (err) {
        setErrorMsg(
          err instanceof Error
            ? err.message
            : "Could not reach the Amber MCP backend on port 8100."
        );
      } finally {
        setLoading(false);
        setActiveLoadingSteps(null);
        setProgressChecklist([]);
        setStreamProgress(null);
      }
    },
    [
      activeConvId,
      loading,
      pushToast,
      refreshPending,
      refreshBudgetAlerts,
      refreshConversations,
      refreshProjectView,
      selectedFloor,
      stopVoiceInput,
    ]
  );
  sendQueryRef.current = sendQuery;

  const handleUploadFiles = useCallback(
    async (files: FileList | File[]) => {
      const arr = Array.from(files || []);
      if (arr.length === 0 || uploadingDoc) return;

      setUploadingDoc(true);
      setErrorMsg(null);
      setMobileTab("chat");
      setRecoveryNotice((prev) => {
        if (prev?.boot_id && typeof window !== "undefined") {
          window.sessionStorage.setItem(RECOVERY_ACK_BOOT_KEY, prev.boot_id);
        }
        return null;
      });

      // Lazily ensure a persistent SQLite conversation exists for the uploaded card
      let convId = activeConvId;
      if (!convId) {
        try {
          const created = await chatApi.createConversation(
            SESSION_ID,
            `Doc: ${arr[0].name}`.slice(0, 44)
          );
          convId = created.conversation_id;
          setActiveConvId(convId);
          if (typeof window !== "undefined") {
            window.sessionStorage.setItem(ACTIVE_CONV_KEY, convId);
          }
        } catch {
          // continue cleanly
        }
      }

      try {
        for (const f of arr) {
          const userTurn: ChatTurnItem = {
            id: `u-upl-${Date.now()}-${f.name}`,
            role: "user",
            timestamp: nowClock(),
            text: `Uploaded document: ${f.name}`,
          };
          setTurns((prev) => [...prev, userTurn]);

          const res = await chatApi.uploadDocument(f, SESSION_ID, convId || undefined);
          if (convId) {
            chatApi.invalidateConversationCache(convId);
          }
          if (res.assistant_turn) {
            const assistantTurn: ChatTurnItem = {
              id: res.assistant_turn.query_id,
              role: "assistant",
              timestamp: nowClock(),
              response: res.assistant_turn,
            };
            setTurns((prev) => [...prev, assistantTurn]);
          }
          pushToast(
            `Memorized ${res.document.filename}`,
            `Saved ${res.document.vendor_contacts.length} vendor contact(s) & ${res.document.structured_facts.length} key fact(s).`,
            "ok"
          );
        }
        await Promise.all([
          refreshMemory(),
          refreshPending(),
          refreshBudgetAlerts(),
          refreshConversations(),
        ]);
      } catch (err) {
        setErrorMsg(
          err instanceof Error ? err.message : "Could not process uploaded document."
        );
      } finally {
        setUploadingDoc(false);
        if (fileInputRef.current) fileInputRef.current.value = "";
      }
    },
    [
      activeConvId,
      uploadingDoc,
      pushToast,
      refreshMemory,
      refreshPending,
      refreshBudgetAlerts,
      refreshConversations,
    ]
  );

  const handleDeleteMemorizedDoc = async (docId: string) => {
    try {
      await chatApi.deleteDocument(docId, SESSION_ID);
      await refreshMemory();
      pushToast("Removed document from memory", "", "info");
    } catch (err) {
      pushToast("Delete failed", err instanceof Error ? err.message : "", "risk");
    }
  };

  const handleAskAmberAboutProduct = useCallback((question: string) => {
    setMobileTab("chat");
    setInput(question);
    window.setTimeout(() => textareaRef.current?.focus(), 60);
  }, []);

  const handleApproveDrafts = useCallback(
    async (
      decisions: {
        approval_id: string;
        decision: "send" | "reject";
        edited_subject?: string;
        edited_body?: string;
      }[],
      options?: { silentChat?: boolean }
    ) => {
      try {
        const batchRes = await chatApi.decideApprovals(decisions, SESSION_ID);
        setDraftStates((prev) => {
          const next = { ...prev };
          for (const item of batchRes.results) {
            const cur = next[item.approval_id];
            if (cur) {
              next[item.approval_id] = {
                ...cur,
                status:
                  item.status === "SENT" || item.status === "SKIPPED_DUPLICATE"
                    ? "WAITING_REPLY"
                    : item.status === "REJECTED"
                    ? "REJECTED"
                    : "NEEDS_HUMAN_REVIEW",
                sent_log_id: item.log_id ?? cur.sent_log_id,
                sent_message_id: item.message_id ?? cur.sent_message_id,
              };
            }
          }
          return next;
        });

        if (options?.silentChat) {
          for (const r of batchRes.results) {
            pushToast(
              r.status === "REJECTED" ? "Follow-up draft rejected" : `Sent to ${r.vendor_name}`,
              r.confirmation_text,
              r.status === "REJECTED" ? "info" : "ok"
            );
          }
        } else {
          const confTurns: ChatTurnItem[] = batchRes.results.map((r, i) => ({
            id: `cf-${Date.now()}-${i}`,
            role: "confirmation",
            timestamp: nowClock(),
            confirmation: {
              status: r.status,
              text: r.confirmation_text,
              waitingStatus: r.waiting_status,
              logId: r.log_id,
              vendorId: r.vendor_id,
              vendorName: r.vendor_name,
            },
          }));
          setTurns((prev) => [...prev, ...confTurns]);
        }
        await Promise.all([refreshPending(), refreshBudgetAlerts(), refreshProjectView()]);
      } catch (err) {
        pushToast(
          "Could not send email",
          err instanceof Error ? err.message : "Please try again.",
          "risk"
        );
      }
    },
    [pushToast, refreshPending, refreshBudgetAlerts, refreshProjectView]
  );

  const appendAssistantTurn = useCallback((resp: ChatQueryResponse) => {
    if (resp.email_drafts?.length) {
      setDraftStates((prev) => {
        const next = { ...prev };
        for (const d of resp.email_drafts) next[d.approval_id] = d;
        return next;
      });
    }
    setTurns((prev) => [
      ...prev,
      { id: resp.query_id, role: "assistant", timestamp: nowClock(), response: resp },
    ]);
  }, []);

  const sourcingActions: SourcingCardActions = React.useMemo(
    () => ({
      onPrepareRfq: async (target: SourcingCardActionTarget) => {
        const resp = await chatApi.prepareSourcingRfq({
          ...target,
          conversation_id: activeConvId,
          session_id: SESSION_ID,
        });
        appendAssistantTurn(resp);
        await refreshPending();
      },
      onPreparePo: async (target: SourcingCardActionTarget) => {
        const resp = await chatApi.prepareSourcingPo({
          ...target,
          conversation_id: activeConvId,
          session_id: SESSION_ID,
        });
        appendAssistantTurn(resp);
        await refreshPending();
      },
      onConfirmPo: async (poPreview: Record<string, any>) => {
        const out = await chatApi.confirmSourcingPo({
          vendor_id: String(poPreview.vendor_id),
          sku_id: String(poPreview.sku_id),
          material_id: String(poPreview.material_id),
          quantity: Number(poPreview.quantity || 1),
          idempotency_key: poPreview.idempotency_key ? String(poPreview.idempotency_key) : undefined,
          conversation_id: activeConvId,
          session_id: SESSION_ID,
          confirmed: true,
        });
        appendAssistantTurn(out.chat_response);
        pushToast(
          out.duplicate_suppressed ? `Existing PO ${out.po_id}` : `Issued PO ${out.po_id}`,
          out.duplicate_suppressed ? "Duplicate prevented cleanly." : "Saved in Supabase eco_purchase_orders.",
          "ok"
        );
        await Promise.all([refreshPending(), refreshProjectView()]);
      },
    }),
    [activeConvId, appendAssistantTurn, pushToast, refreshPending, refreshProjectView]
  );

  const handleAckBudgetAlert = async (alertId: string) => {
    setAckingAlertId(alertId);
    try {
      await chatApi.ackBudgetAlert(alertId, SESSION_ID);
      await Promise.all([refreshBudgetAlerts(), refreshPending()]);
      pushToast("Reminder acknowledged", "Marked budget increase reminder as reviewed.", "ok");
    } catch (err) {
      pushToast(
        "Could not acknowledge reminder",
        err instanceof Error ? err.message : "",
        "risk"
      );
    } finally {
      setAckingAlertId(null);
    }
  };

  const handleCompareCheaperForAlert = (alert: VendorBudgetAlert) => {
    const scope = alert.product_or_scope || "the package";
    void sendQuery(
      `Compare cheaper alternate vendors for ${scope} since ${alert.vendor_name} increased the budget and draft approval outreach emails`
    );
  };

  const handleOpenPendingItem = async (item: PendingItem) => {
    setPendingDrawerOpen(false);
    setMobileRightOpen(false);
    if (item.draft) {
      setDraftStates((prev) => ({
        ...prev,
        [item.draft!.approval_id]: prev[item.draft!.approval_id] || item.draft!,
      }));
    }
    setFollowupPopupItemId(item.item_id);
  };

  const handleAckVendorReplyFromPopup = async (itemId: string) => {
    await chatApi.ackPendingReply(itemId, SESSION_ID).catch(() => {});
    pushToast("Vendor reply reviewed", "Marked incoming vendor reply as reviewed.", "ok");
    await Promise.all([refreshPending(), refreshBudgetAlerts(), refreshProjectView()]);
  };

  const handleRenameConversation = async (id: string, title: string) => {
    await chatApi.renameConversation(id, title);
    await refreshConversations();
  };

  const handleDeleteConversation = async (id: string) => {
    await chatApi.deleteConversation(id);
    if (activeConvId === id) {
      startFreshChat();
    }
    await refreshConversations();
  };

  const handleDevSim = async (
    kind: "advance_day" | "inject_late_reply" | "force_restart"
  ) => {
    try {
      const updated = await chatApi.devSimulate(kind, SESSION_ID);
      setPending(updated);
      if (updated.recovery_notice?.resumed) {
        setRecoveryNotice(updated.recovery_notice);
      }
      await Promise.all([refreshBudgetAlerts(), refreshProjectView()]);
      pushToast(
        kind === "advance_day"
          ? `Day ${updated.simulated_day} (${formatIndianDate(updated.as_of_date)})`
          : kind === "inject_late_reply"
          ? "Vendor reply arrived"
          : "Resumed after restart",
        `${updated.count} item(s) waiting for your attention.`,
        "info"
      );
    } catch (err) {
      pushToast("Simulation failed", err instanceof Error ? err.message : "", "risk");
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.nativeEvent.isComposing) return;
    if (e.key === "Enter" && !e.shiftKey && !e.altKey) {
      e.preventDefault();
      void sendQuery(input);
    }
  };

  const pendingBudgetAlerts = budgetAlerts.alerts.filter(
    (a) => a.status === "PENDING_REMINDER"
  );
  const activeConversation = conversations.find((c) => c.conversation_id === activeConvId) || null;

  return (
    <div className="flex h-[calc(100vh-64px)] flex-col bg-beige overflow-hidden">
      {/* Mobile Sub-Bar: only in split mode */}
      {!isStandalone && (
        <div className="flex lg:hidden items-center justify-center border-b border-sand bg-paper px-3 py-2">
          <div className="flex rounded-control border border-sand bg-beige p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setMobileTab("chat")}
              className={cn(
                "inline-flex items-center gap-1.5 rounded px-4 py-1.5 font-medium transition-colors cursor-pointer",
                mobileTab === "chat" ? "bg-navy text-white" : "text-ink-muted"
              )}
            >
              <MessageSquare className="h-3.5 w-3.5" />
              <span>Chat</span>
            </button>
            <button
              type="button"
              onClick={() => setMobileTab("project")}
              className={cn(
                "inline-flex items-center gap-1.5 rounded px-4 py-1.5 font-medium transition-colors cursor-pointer",
                mobileTab === "project" ? "bg-navy text-white" : "text-ink-muted"
              )}
            >
              <Building2 className="h-3.5 w-3.5" />
              <span>Project</span>
            </button>
          </div>
        </div>
      )}

      {/* Workspace Body: Split 2-pane (Project + Chat) OR Standalone (Left History + Right Conversation) */}
      <div className="flex flex-1 min-h-0 overflow-hidden">
        {isStandalone ? (
          <>
            {/* Desktop Left Pane: Always-visible Chat History */}
            <div className="hidden lg:block w-64 shrink-0 h-full">
              <ConversationHistorySidebar
                conversations={conversations}
                activeId={activeConvId}
                onNewChat={startFreshChat}
                onSelect={(id) => void openConversation(id)}
                onPrefetch={(id) => chatApi.prefetchConversation(id)}
                onRename={handleRenameConversation}
                onDelete={handleDeleteConversation}
              />
            </div>

            {/* Mobile History Drawer Overlay */}
            {mobileHistoryOpen && (
              <div className="fixed inset-0 z-50 flex lg:hidden">
                <div
                  className="fixed inset-0 bg-navy-deep/35 backdrop-blur-[1px]"
                  onClick={() => setMobileHistoryOpen(false)}
                />
                <div className="relative z-10 h-full w-72 max-w-[85vw] shadow-elevated">
                  <ConversationHistorySidebar
                    conversations={conversations}
                    activeId={activeConvId}
                    onNewChat={startFreshChat}
                    onSelect={(id) => void openConversation(id)}
                    onPrefetch={(id) => chatApi.prefetchConversation(id)}
                    onRename={handleRenameConversation}
                    onDelete={handleDeleteConversation}
                    onCloseMobile={() => setMobileHistoryOpen(false)}
                  />
                </div>
              </div>
            )}
          </>
        ) : (
          <>
            {/* LEFT / MAIN PANE: Interactive Project View */}
            <section
              aria-label="Interactive project view"
              className={cn(
                "flex-1 min-w-0 h-full overflow-hidden bg-beige",
                mobileTab === "project" ? "block" : "hidden lg:block"
              )}
            >
              <ProjectView
                summary={summary}
                floors={floors}
                products={products}
                loading={projectLoading}
                error={projectError}
                highlight={highlightTarget}
                onRetry={() => void refreshProjectView()}
                onClickFloor={(fid) => void handleOpenFloor(fid)}
                onClickProduct={(code) => void handleOpenProduct(code)}
              />
            </section>

            {/* Desktop Resize Handle */}
            <div
              role="separator"
              aria-orientation="vertical"
              aria-label="Resize chat panel"
              onMouseDown={() => {
                draggingRef.current = true;
                document.body.style.cursor = "col-resize";
              }}
              className="hidden lg:block w-1.5 shrink-0 cursor-col-resize bg-sand/70 hover:bg-gold/70 transition-colors"
            />
          </>
        )}

        {/* RIGHT PANE: Conversation (~460px in split mode, flex-1 full right area in standalone mode) */}
        <section
          aria-label="Amber chat"
          style={isStandalone ? undefined : { ["--chat-w" as string]: `${chatWidth}px` }}
          className={cn(
            "flex h-full flex-col bg-paper",
            isStandalone
              ? "flex-1 min-w-0"
              : cn(
                  "border-l border-sand w-full lg:w-[var(--chat-w)] shrink-0",
                  mobileTab === "chat" ? "flex" : "hidden lg:flex"
                )
          )}
        >
          {isStandalone ? (
            <div className="flex items-center justify-between gap-3 border-b border-sand bg-beige/65 px-4 py-2.5">
              <div className="flex min-w-0 items-center gap-2">
                <button
                  type="button"
                  onClick={() => setMobileHistoryOpen(true)}
                  aria-label="Open chat history"
                  className="inline-flex lg:hidden items-center gap-1.5 rounded-control border border-sand bg-white px-2.5 py-1 text-xs font-medium text-navy cursor-pointer"
                >
                  <History className="h-3.5 w-3.5 text-gold-ink" />
                  <span>History</span>
                </button>
                <span className="h-2 w-2 shrink-0 rounded-full bg-gold" aria-hidden="true" />
                <span className="truncate font-heading text-sm font-bold text-navy">
                  {activeConversation ? activeConversation.title : "New conversation"}
                </span>
              </div>
              <button
                type="button"
                onClick={() => setMobileRightOpen(true)}
                aria-label="Open reminders and memory"
                className="inline-flex lg:hidden items-center gap-1.5 rounded-control border border-sand bg-white px-2.5 py-1 text-xs font-medium text-navy cursor-pointer"
              >
                <Bell className="h-3.5 w-3.5 text-gold-ink" />
                <span>Reminders</span>
                {pendingBudgetAlerts.length + pending.count + (showBriefingBanner ? briefingReminders.length : 0) > 0 && (
                  <span className="rounded-full bg-status-warning-bg px-1.5 py-0.5 font-mono text-[10px] font-semibold text-gold-ink">
                    {pendingBudgetAlerts.length + pending.count + (showBriefingBanner ? briefingReminders.length : 0)}
                  </span>
                )}
              </button>
            </div>
          ) : (
            <ConversationTopBar
              conversations={conversations}
              activeId={activeConvId}
              onNewChat={startFreshChat}
              onSelect={(id) => void openConversation(id)}
              onPrefetch={(id) => chatApi.prefetchConversation(id)}
              onRename={handleRenameConversation}
              onDelete={handleDeleteConversation}
            />
          )}

          {/* Subtle Recovery Banner (ONLY shown after restart recovery) */}
          {recoveryNotice?.resumed && recoveryNotice.summary && (
            <div
              data-testid="recovery-notice-banner"
              className="flex items-start justify-between gap-2 border-b border-gold/40 bg-status-warning-bg/70 px-4 py-2.5 text-xs text-navy"
            >
              <div className="flex items-start gap-2">
                <RotateCcw className="mt-0.5 h-3.5 w-3.5 shrink-0 text-gold-ink" />
                <div>
                  <p className="font-semibold">{recoveryNotice.badge || "Resumed where it left off"}</p>
                  <p className="mt-0.5 text-ink-muted leading-snug">{recoveryNotice.summary}</p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => {
                  if (recoveryNotice.boot_id && typeof window !== "undefined") {
                    window.sessionStorage.setItem(RECOVERY_ACK_BOOT_KEY, recoveryNotice.boot_id);
                  }
                  setRecoveryNotice(null);
                }}
                aria-label="Dismiss recovery note"
                className="text-ink-muted hover:text-navy cursor-pointer"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          {/* Welcome-Back Vendor Budget Increase Reminder Banner (mobile / split mode; desktop standalone shows in Right Sidebar) */}
          {pendingBudgetAlerts.length > 0 && (
            <div
              data-testid="budget-return-reminder"
              className={cn(
                "border-b border-gold/50 bg-status-warning-bg/85 px-3.5 py-2.5 text-xs text-navy",
                isStandalone && "lg:hidden"
              )}
            >
              <div className="flex w-full items-center justify-between gap-2">
                <div className="flex min-w-0 items-center gap-2 font-semibold text-navy">
                  <TrendingUp className="h-3.5 w-3.5 shrink-0 text-gold-ink" />
                  <span className="truncate">Welcome back — Vendor Budget Increase Reminder</span>
                </div>
                <button
                  type="button"
                  onClick={() => setBudgetAlertsExpanded((v) => !v)}
                  aria-expanded={budgetAlertsExpanded}
                  data-testid="budget-pending-toggle"
                  className="inline-flex shrink-0 items-center gap-1 rounded-full border border-gold/60 bg-white px-2.5 py-0.5 text-[10.5px] font-semibold text-gold-ink shadow-soft transition-colors hover:bg-paper cursor-pointer"
                >
                  <span>{pendingBudgetAlerts.length} pending</span>
                  {budgetAlertsExpanded ? (
                    <ChevronUp className="h-3 w-3 text-ink-muted" />
                  ) : (
                    <ChevronDown className="h-3 w-3 text-ink-muted" />
                  )}
                </button>
              </div>

              {budgetAlertsExpanded && (
                <div className="mt-2 space-y-2 max-h-[300px] overflow-y-auto pr-0.5">
                  {pendingBudgetAlerts.map((alert) => {
                    const pctStr =
                      typeof alert.increase_pct === "number"
                        ? ` (+${alert.increase_pct.toFixed(1)}%)`
                        : "";
                    const incStr =
                      typeof alert.increase_inr === "number"
                        ? `+${formatInrCompact(alert.increase_inr)}${pctStr}`
                        : "Increase reported";
                    return (
                      <div
                        key={alert.alert_id}
                        className="rounded-control border border-gold/40 bg-white p-2.5 shadow-soft"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <p className="min-w-0 flex-1 text-xs font-semibold text-navy leading-snug">
                            <span className="truncate">{alert.vendor_name}</span>
                            <span className="font-normal text-ink-muted">
                              {" "}
                              · {alert.product_or_scope}
                            </span>
                          </p>
                          <span className="shrink-0 rounded-full bg-status-risk-bg px-2 py-0.5 font-mono text-[10.5px] font-semibold text-status-risk whitespace-nowrap">
                            {incStr}
                          </span>
                        </div>

                        <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-ink">
                          <span>
                            Sent:{" "}
                            <span className="font-mono font-medium">
                              {formatInrCompact(alert.sent_budget_inr)}
                            </span>{" "}
                            →{" "}
                            <span className="font-mono font-semibold text-status-risk">
                              {formatInrCompact(alert.revised_budget_inr)}
                            </span>
                          </span>
                          {alert.reason && (
                            <span className="text-ink-muted truncate">
                              Reason: {alert.reason}
                            </span>
                          )}
                        </div>

                        <div className="mt-2 flex items-center justify-between gap-2">
                          <span className="text-[10px] text-ink-muted truncate">
                            Source: {alert.source_channel}
                            {alert.source_ref ? ` (${alert.source_ref})` : ""}
                          </span>
                          <div className="flex shrink-0 items-center gap-1.5">
                            <button
                              type="button"
                              onClick={() => handleCompareCheaperForAlert(alert)}
                              className="rounded-control border border-navy/30 bg-beige px-2.5 py-1 text-[11px] font-semibold text-navy hover:bg-sand/50 cursor-pointer whitespace-nowrap"
                            >
                              Compare Cheaper
                            </button>
                            <button
                              type="button"
                              disabled={ackingAlertId === alert.alert_id}
                              onClick={() => void handleAckBudgetAlert(alert.alert_id)}
                              className="rounded-control bg-navy px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-navy-deep disabled:opacity-50 cursor-pointer whitespace-nowrap"
                            >
                              {ackingAlertId === alert.alert_id ? "Saving..." : "Acknowledge"}
                            </button>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {/* Chat Message Feed */}
          <div className="flex-1 overflow-y-auto px-4 pt-5 pb-6 scroll-pt-6">
            <div className={cn(isStandalone && "mx-auto w-full max-w-[760px]")}>
            {switchingConv && turns.length === 0 ? (
              <div
                data-testid="conversation-switch-skeleton"
                className="space-y-4 py-6 animate-pulse"
              >
                <div className="ml-auto h-10 w-2/3 rounded-card bg-sand/60" />
                <div className="space-y-2 rounded-card border border-sand bg-white/80 p-4">
                  <div className="h-3.5 w-32 rounded bg-sand/70" />
                  <div className="h-3 w-full rounded bg-sand/50" />
                  <div className="h-3 w-5/6 rounded bg-sand/50" />
                  <div className="h-3 w-2/3 rounded bg-sand/40" />
                </div>
              </div>
            ) : turns.length === 0 ? (
              <div className={cn("mx-auto mt-8 text-center", isStandalone ? "max-w-md" : "max-w-sm")}>
                <div className="mx-auto h-[2px] w-10 bg-gold" aria-hidden="true" />
                <h2 className="mt-4 font-heading text-xl font-bold tracking-tight text-navy">
                  Hello — how can I help with Project Alpha?
                </h2>
                <p className="mt-2 text-xs sm:text-sm text-ink-muted leading-relaxed">
                  {isStandalone
                    ? "Dedicated Chatbot page. Upload vendor budgets, compare cheaper alternatives, or ask about schedules, delays, and reminders."
                    : "Ask about any floor, product, delay, or budget figure — or click an item on the project view."}
                </p>

                <div className="mt-6 flex flex-col gap-2">
                  {EMPTY_SUGGESTIONS.map((s) => (
                    <button
                      key={s}
                      type="button"
                      onClick={() => void sendQuery(s)}
                      className="rounded-control border border-sand bg-white px-4 py-2.5 text-left text-xs sm:text-sm font-medium text-navy shadow-soft transition-colors hover:border-navy/40 hover:bg-beige cursor-pointer"
                    >
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="space-y-6 pb-4">
                {(() => {
                  let lastUserIdx = -1;
                  for (let i = turns.length - 1; i >= 0; i--) {
                    if (turns[i].role === "user") {
                      lastUserIdx = i;
                      break;
                    }
                  }
                  return turns.map((t, idx) => (
                    <div
                      key={t.id}
                      ref={idx === lastUserIdx ? latestUserTurnRef : undefined}
                      className="scroll-mt-5"
                    >
                      <ChatTurnView
                        turn={t}
                        editorial={isStandalone}
                        draftStates={draftStates}
                        onApproveDrafts={handleApproveDrafts}
                        onOpenReport={setActiveReportCard}
                        onHighlightTarget={handleHighlightFromChat}
                        onOpenAuditLog={handleOpenAuditLog}
                        onFollowUp={handleFollowUp}
                        sourcingActions={sourcingActions}
                      />
                    </div>
                  ));
                })()}

                {loading && (() => {
                  const effMode = streamProgress?.mode ?? (activeLoadingSteps ? "steps" : "typing");
                  const effLabel =
                    streamProgress?.label ||
                    (activeLoadingSteps
                      ? activeLoadingSteps[Math.min(loadingStep, activeLoadingSteps.length - 1)]
                      : "Amber is replying...");
                  if (effMode === "steps" || progressChecklist.length > 0) {
                    const items =
                      progressChecklist.length > 0
                        ? progressChecklist
                        : [{ label: effLabel.replace(/\.{3}$/, ""), status: "in_progress" as const }];
                    const isPreviewText = effMode === "typing" && effLabel.length > 90;
                    return (
                      <div className="space-y-2.5">
                        <div
                          data-testid="calm-stepped-progress"
                          className="rounded-card border border-sand bg-white px-4 py-3 shadow-soft space-y-2"
                        >
                          {items.map((step, sidx) => (
                            <div key={`${step.label}-${sidx}`} className="flex items-center gap-2.5 text-xs">
                              {step.status === "done" ? (
                                <CheckCircle2 className="h-4 w-4 shrink-0 text-status-success" />
                              ) : step.status === "in_progress" ? (
                                <Loader2 className="h-4 w-4 shrink-0 animate-spin text-gold-ink" />
                              ) : (
                                <Circle className="h-4 w-4 shrink-0 text-sand-strong" />
                              )}
                              <span
                                className={cn(
                                  "truncate",
                                  step.status === "done" && "text-ink-muted",
                                  step.status === "in_progress" && "font-medium text-navy",
                                  step.status === "pending" && "text-ink-muted/70"
                                )}
                              >
                                {step.label}
                              </span>
                            </div>
                          ))}
                        </div>
                        {isPreviewText && (
                          <div className="rounded-card border border-sand bg-white px-4 py-3 text-xs text-ink leading-relaxed shadow-soft whitespace-pre-wrap">
                            {effLabel.slice(0, 600)}
                          </div>
                        )}
                      </div>
                    );
                  }
                  return (
                    <div
                      data-testid="conversational-typing-indicator"
                      className={cn(
                        "inline-flex items-center gap-2 rounded-card border border-sand bg-white px-3.5 py-2.5 text-xs shadow-soft",
                        effLabel.length > 90 ? "block w-full text-ink leading-relaxed" : "text-ink-muted"
                      )}
                    >
                      <span className="h-2 w-2 shrink-0 rounded-full bg-gold animate-pulse" aria-hidden="true" />
                      <span className="whitespace-pre-wrap">{effLabel.slice(0, 600)}</span>
                    </div>
                  );
                })()}

                {errorMsg && (
                  <div className="flex items-start gap-2 rounded-card border border-status-risk/30 bg-status-risk-bg p-3 text-xs text-status-risk">
                    <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                    <span>{errorMsg}</span>
                  </div>
                )}

                <div ref={feedEndRef} />
              </div>
            )}
            </div>
          </div>

          {/* Sleek Single-Row Pill Composer Bar */}
          <div
            className={cn(
              "px-3.5",
              isStandalone
                ? "bg-paper pb-4 pt-2"
                : "border-t border-sand bg-beige/70 py-2.5"
            )}
          >
            <div className={cn(isStandalone && "mx-auto w-full max-w-[760px]")}>
            <div
              className={cn(
                "mb-1.5 flex flex-wrap items-center justify-between gap-2",
                isStandalone && "lg:hidden"
              )}
            >
              {pending.count > 0 ? (
                <button
                  type="button"
                  onClick={() => setPendingDrawerOpen(true)}
                  className="inline-flex items-center gap-1.5 rounded-full border border-gold/60 bg-white px-3 py-1 text-xs font-medium text-navy shadow-soft hover:bg-paper cursor-pointer"
                >
                  <span className="h-2 w-2 rounded-full bg-gold" aria-hidden="true" />
                  <Bell className="h-3 w-3 text-gold-ink" />
                  <span>
                    {pending.count} {pending.count === 1 ? "item" : "items"} waiting for you
                  </span>
                </button>
              ) : (
                <span />
              )}

              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => setAuditDrawerOpen(true)}
                  data-testid="audit-log-drawer-btn"
                  title="Open SQLite & document audit log"
                  className="inline-flex items-center gap-1.5 rounded-full border border-sand bg-white px-3 py-1 text-xs font-medium text-navy shadow-soft hover:border-navy/40 hover:bg-paper cursor-pointer"
                >
                  <History className="h-3 w-3 text-gold-ink" />
                  <span>Audit Log</span>
                </button>
                <button
                  type="button"
                  onClick={() => setMemoryDrawerOpen(true)}
                  data-testid="memory-drawer-btn"
                  title="Inspect uploaded PDFs, documents, and saved vendor contacts (name, email, phone)"
                  className="inline-flex items-center gap-1.5 rounded-full border border-sand bg-white px-3 py-1 text-xs font-medium text-navy shadow-soft hover:border-navy/40 hover:bg-paper cursor-pointer"
                >
                  <BookOpen className="h-3 w-3 text-gold-ink" />
                  <span>
                    Memory: {memory.documents_count} {memory.documents_count === 1 ? "doc" : "docs"} ·{" "}
                    {memory.contacts_count} {memory.contacts_count === 1 ? "contact" : "contacts"}
                  </span>
                </button>
              </div>
            </div>

            <div
              onDragOver={(e) => {
                e.preventDefault();
                setIsDraggingFile(true);
              }}
              onDragLeave={() => setIsDraggingFile(false)}
              onDrop={(e) => {
                e.preventDefault();
                setIsDraggingFile(false);
                if (e.dataTransfer?.files?.length) {
                  void handleUploadFiles(e.dataTransfer.files);
                }
              }}
              className={cn(
                "flex items-end gap-1.5 rounded-[26px] border bg-white px-2 py-1.5 shadow-soft transition-colors focus-within:border-navy/50",
                isDraggingFile ? "border-gold ring-2 ring-gold/40 bg-paper" : "border-sand"
              )}
            >
              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept=".pdf,.docx,.txt,.csv,.md,.json,.png,.jpg,.jpeg,.webp,.mp3,.wav,.m4a,.webm,.vtt,.srt"
                onChange={(e) => {
                  if (e.target.files?.length) {
                    void handleUploadFiles(e.target.files);
                  }
                }}
                aria-label="Upload documents, photos, or site-walk recordings to Amber memory"
                data-testid="doc-upload-input"
                className="hidden"
              />

              <button
                type="button"
                disabled={uploadingDoc}
                onClick={() => fileInputRef.current?.click()}
                data-testid="doc-upload-btn"
                title="Upload PDF, Word (.docx), TXT, or CSV"
                aria-label="Attach document"
                className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-navy transition-colors hover:bg-beige disabled:opacity-50 cursor-pointer"
              >
                <Plus className={cn("h-4 w-4", uploadingDoc && "animate-spin text-gold-ink")} />
              </button>

              <textarea
                ref={textareaRef}
                rows={1}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={handleKeyDown}
                placeholder={
                  isListening
                    ? "Listening... speak cleanly"
                    : isDraggingFile
                    ? "Drop PDF, Word, TXT, or CSV..."
                    : "Write a message..."
                }
                aria-label="Message Amber Computer"
                className="flex-1 min-h-[32px] max-h-24 resize-none bg-transparent py-1.5 px-1 text-sm text-ink placeholder:text-ink-muted focus:outline-none focus-visible:outline-none focus-visible:shadow-none leading-snug"
              />

              <div className="flex items-center gap-1 shrink-0">
                <button
                  type="button"
                  disabled={loading || uploadingDoc}
                  onClick={toggleVoiceInput}
                  aria-pressed={isListening}
                  aria-label={isListening ? "Stop voice input" : "Speak your question"}
                  data-testid="voice-mic-btn"
                  title={isListening ? "Stop listening" : "Dictate by voice"}
                  className={cn(
                    "flex h-8 w-8 items-center justify-center rounded-full transition-colors disabled:opacity-50 cursor-pointer",
                    isListening
                      ? "bg-status-risk-bg text-status-risk animate-pulse"
                      : "text-navy hover:bg-beige"
                  )}
                >
                  {isListening ? (
                    <MicOff className="h-4 w-4" />
                  ) : (
                    <Mic className="h-4 w-4 text-ink-muted hover:text-navy" />
                  )}
                </button>

                <button
                  type="button"
                  disabled={loading || uploadingDoc || !input.trim()}
                  onClick={() => void sendQuery(input)}
                  aria-label="Send message"
                  title="Send message"
                  className="flex h-8 w-8 items-center justify-center rounded-full bg-navy text-white transition-colors hover:bg-navy-deep disabled:bg-sand disabled:text-ink-muted cursor-pointer"
                >
                  <ArrowUp className="h-4 w-4" />
                </button>
              </div>
            </div>

            {/* Hidden Dev Toggle (?dev=1 ONLY — completely absent for normal users) */}
            {isDevMode && (
              <div className="mt-2 flex flex-wrap items-center justify-between gap-1.5 rounded-control border border-sand bg-paper px-2.5 py-1.5 text-[11px] text-ink-muted">
                <span className="font-mono">
                  Day {pending.simulated_day} · {formatIndianDate(pending.as_of_date)}
                </span>
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    onClick={() => void handleDevSim("advance_day")}
                    className="btn-subtle px-2 py-0.5 text-[11px] cursor-pointer"
                  >
                    <FastForward className="h-3 w-3 text-gold-ink" />
                    <span>+1d</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDevSim("inject_late_reply")}
                    className="btn-subtle px-2 py-0.5 text-[11px] cursor-pointer"
                  >
                    <MailPlus className="h-3 w-3 text-status-success" />
                    <span>Reply</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDevSim("force_restart")}
                    className="btn-subtle px-2 py-0.5 text-[11px] cursor-pointer"
                  >
                    <RefreshCw className="h-3 w-3 text-navy" />
                    <span>Restart</span>
                  </button>
                </div>
              </div>
            )}
            </div>
          </div>
        </section>

        {/* Right Pane on /chatbot: Persistent Reminders, Pending Items & Contacts Memory */}
        {isStandalone && (
          <>
            <div className="hidden lg:block w-80 shrink-0 h-full">
              <ChatbotRightSidebar
                pending={pending}
                pendingBudgetAlerts={pendingBudgetAlerts}
                briefingReminders={briefingReminders}
                showBriefingBanner={showBriefingBanner}
                onDismissBriefing={() => setShowBriefingBanner(false)}
                memory={memory}
                ackingAlertId={ackingAlertId}
                onOpenPendingItem={(it) => void handleOpenPendingItem(it)}
                onCompareCheaper={handleCompareCheaperForAlert}
                onAckAlert={(id) => void handleAckBudgetAlert(id)}
                onUploadClick={() => fileInputRef.current?.click()}
                onAskAboutDoc={(fn) => {
                  setInput(`Summarize key points and vendor contacts from ${fn}`);
                  window.setTimeout(() => textareaRef.current?.focus(), 60);
                }}
                onDeleteDoc={(docId) => void handleDeleteMemorizedDoc(docId)}
                onOpenAuditLog={() => setAuditDrawerOpen(true)}
              />
            </div>

            {mobileRightOpen && (
              <div className="fixed inset-0 z-50 flex justify-end lg:hidden">
                <div
                  className="fixed inset-0 bg-navy-deep/35 backdrop-blur-[1px]"
                  onClick={() => setMobileRightOpen(false)}
                />
                <div className="relative z-10 h-full w-80 max-w-[90vw] shadow-elevated">
                  <ChatbotRightSidebar
                    pending={pending}
                    pendingBudgetAlerts={pendingBudgetAlerts}
                    briefingReminders={briefingReminders}
                    showBriefingBanner={showBriefingBanner}
                    onDismissBriefing={() => setShowBriefingBanner(false)}
                    memory={memory}
                    ackingAlertId={ackingAlertId}
                    onOpenPendingItem={(it) => {
                      setMobileRightOpen(false);
                      void handleOpenPendingItem(it);
                    }}
                    onCompareCheaper={(al) => {
                      setMobileRightOpen(false);
                      handleCompareCheaperForAlert(al);
                    }}
                    onAckAlert={(id) => void handleAckBudgetAlert(id)}
                    onUploadClick={() => fileInputRef.current?.click()}
                    onAskAboutDoc={(fn) => {
                      setMobileRightOpen(false);
                      setInput(`Summarize key points and vendor contacts from ${fn}`);
                      window.setTimeout(() => textareaRef.current?.focus(), 60);
                    }}
                    onDeleteDoc={(docId) => void handleDeleteMemorizedDoc(docId)}
                    onOpenAuditLog={() => {
                      setMobileRightOpen(false);
                      setAuditDrawerOpen(true);
                    }}
                    onCloseMobile={() => setMobileRightOpen(false)}
                  />
                </div>
              </div>
            )}
          </>
        )}
      </div>

      {/* Pending, Memory & Audit Log Slide-Over Drawers */}
      <WorkspaceDrawers
        pendingDrawerOpen={pendingDrawerOpen}
        pending={pending}
        onClosePending={() => setPendingDrawerOpen(false)}
        onOpenPendingItem={(it) => void handleOpenPendingItem(it)}
        memoryDrawerOpen={memoryDrawerOpen}
        memory={memory}
        onCloseMemory={() => setMemoryDrawerOpen(false)}
        onUploadClick={() => fileInputRef.current?.click()}
        onAskAboutDoc={(fn) => {
          setMemoryDrawerOpen(false);
          setMobileTab("chat");
          setInput(`Summarize key points and vendor contacts from ${fn}`);
          window.setTimeout(() => textareaRef.current?.focus(), 60);
        }}
        onDeleteDoc={(docId) => void handleDeleteMemorizedDoc(docId)}
      />

      <AuditLogDrawer
        open={auditDrawerOpen}
        sessionId={SESSION_ID}
        onClose={() => setAuditDrawerOpen(false)}
      />

      {/* Accessible Floor & Product Popups (Bottom Sheet on Mobile) */}
      <FloorDetailModal
        floor={selectedFloor}
        loading={floorLoading}
        onClose={() => setSelectedFloor(null)}
        onSelectProduct={(code) => void handleOpenProduct(code)}
      />

      <ProductDetailModal
        product={selectedProduct}
        loading={productLoading}
        onClose={() => setSelectedProduct(null)}
        onAskAmber={handleAskAmberAboutProduct}
      />

      {/* On-Demand Report Preview Modal */}
      <ReportViewerModal
        reportCard={activeReportCard}
        onClose={() => setActiveReportCard(null)}
      />

      {/* Split-Pane Follow-up Reminders & Outreach Modal (Left = Reminders | Right = Follow-up Email) */}
      <FollowupSplitPopupModal
        open={Boolean(followupPopupItemId)}
        items={pending.items}
        selectedItemId={followupPopupItemId}
        draftStates={draftStates}
        onSelectItem={(id) => setFollowupPopupItemId(id)}
        onClose={() => setFollowupPopupItemId(null)}
        onDecideDraft={(decisions) => handleApproveDrafts(decisions, { silentChat: true })}
        onAckVendorReply={(id) => handleAckVendorReplyFromPopup(id)}
      />
    </div>
  );
}

export function ChatWorkspace({ mode = "split" }: { mode?: ChatWorkspaceMode }) {
  return (
    <Suspense
      fallback={
        <div className="flex h-[calc(100vh-64px)] items-center justify-center bg-beige text-sm text-ink-muted">
          Loading workspace...
        </div>
      }
    >
      <ChatWorkspaceInner mode={mode} />
    </Suspense>
  );
}
