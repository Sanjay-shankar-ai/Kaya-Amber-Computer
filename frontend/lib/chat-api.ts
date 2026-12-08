/**
 * Typed client for Amber Computer's Query-Driven Chat, Conversations, Project View & Reports API.
 */
import { SourceRef } from "./types";

export const API_BASE =
  process.env.NEXT_PUBLIC_AMBER_API_URL || "http://127.0.0.1:8100";

export type ChatIntent =
  | "conversational"
  | "reminders"
  | "materials_status"
  | "delay_analysis"
  | "vendor_decision"
  | "product_sourcing"
  | "vendor_followup_email"
  | "generate_report"
  | "vendor_info"
  | "cost_budget"
  | "floor_product_question"
  | "document_memory_question"
  | "general_project_question"
  | "out_of_scope";

export interface ExtractedVendorContact {
  vendor_name: string;
  contact_person?: string | null;
  email?: string | null;
  phone?: string | null;
  role_or_trade?: string | null;
  notes?: string | null;
}

export interface UploadedDocumentRecord {
  doc_id: string;
  session_id: string;
  filename: string;
  file_type: string;
  file_size_bytes: number;
  page_count: number;
  summary: string;
  structured_facts: string[];
  vendor_contacts: ExtractedVendorContact[];
  created_at: string;
}

export interface VendorContactMemoryItem {
  contact_id: string;
  session_id: string;
  vendor_name: string;
  vendor_id?: string | null;
  contact_person?: string | null;
  email?: string | null;
  phone?: string | null;
  role_or_trade?: string | null;
  notes?: string | null;
  source_doc_id?: string | null;
  source_doc_name: string;
  created_at: string;
  updated_at: string;
}

export interface MemoryListResponse {
  session_id: string;
  documents_count: number;
  contacts_count: number;
  documents: UploadedDocumentRecord[];
  vendor_contacts: VendorContactMemoryItem[];
}

export interface AuditLogTableStat {
  name: string;
  rows: number;
}

export interface AuditLogEntry {
  log_id: number;
  job_id: string;
  timestamp: string;
  simulated_day: number;
  actor: string;
  action_type: string;
  category: string;
  status: string;
  summary: string;
  idempotency_key?: string | null;
  approval_id?: string | null;
  latency_ms: number;
  cost_inr: number;
  request: Record<string, unknown>;
  response?: Record<string, unknown> | null;
}

export interface AuditLogResponse {
  scope: string;
  session_id: string;
  currency: "INR";
  total_returned: number;
  storage: {
    database: {
      engine: string;
      state_db_path: string;
      state_db_exists: boolean;
      state_db_size_bytes: number;
      checkpoint_db_path: string;
      checkpoint_db_exists: boolean;
      total_tables: number;
      total_rows: number;
      tables: AuditLogTableStat[];
    };
    documents: {
      jsonl_path: string;
      jsonl_exists: boolean;
      jsonl_entries: number;
      audit_markdown_path: string;
      audit_markdown_exists: boolean;
    };
  };
  telemetry: {
    total_llm_calls: number;
    total_cost_inr: number;
    total_latency_ms: number;
    models_used: string[];
  };
  entries: AuditLogEntry[];
}

export interface DocumentUploadResponse {
  document: UploadedDocumentRecord;
  assistant_turn?: ChatQueryResponse | null;
  documents_count: number;
  contacts_count: number;
}

export interface VendorBudgetAlert {
  alert_id: string;
  session_id: string;
  vendor_name: string;
  vendor_id?: string | null;
  product_or_scope: string;
  sent_budget_inr?: number | null;
  revised_budget_inr?: number | null;
  increase_inr?: number | null;
  increase_pct?: number | null;
  reason?: string | null;
  source_channel: string;
  source_ref?: string | null;
  status: "SENT_BUDGET" | "PENDING_REMINDER" | "ACKNOWLEDGED";
  created_at: string;
  updated_at: string;
}

export interface BudgetAlertsListResponse {
  session_id: string;
  pending_count: number;
  alerts: VendorBudgetAlert[];
}

export interface ProjectHighlightTarget {
  kind: "floor" | "product";
  id: string;
  label: string;
}

export interface RecoveryNotice {
  resumed: boolean;
  boot_id?: string | null;
  badge?: string | null;
  summary?: string | null;
  recovered_sends: number;
  duplicates_prevented: number;
  waiting_items: Record<string, any>[];
}

export interface DelayedMaterialRow {
  material_id: string;
  material_name: string;
  package_name: string;
  quantity_display: string;
  vendor_id: string;
  vendor_name: string;
  vendor_email: string;
  po_number: string;
  order_date: string;
  required_on_site_date: string;
  expected_delivery_range: string;
  float_days: number;
  days_late: number;
  status: string;
  plain_status?: string;
  status_flag: string;
  is_delayed_or_at_risk: boolean;
  reason: string;
  confidence: number;
  confidence_label?: string;
  needs_human_review: boolean;
  cost_inr: number;
  latest_safe_order_date?: string | null;
  floor_labels?: string[];
  impact_tier?: "drives_finish" | "watch" | "has_float";
  drives_finish_date?: boolean;
  impact_on_finish_days?: number;
  is_confirmed?: boolean;
  citations: SourceRef[];
}

export interface KeyMetricTile {
  label: string;
  value: string;
  tone: "default" | "risk" | "warning" | "success";
}

export interface SuspectedCauseNote {
  material_id?: string | null;
  material_name: string;
  vendor_name: string;
  vendor_id?: string | null;
  summary: string;
  missing_evidence?: string;
  citations: SourceRef[];
}

export interface SuggestedActionItem {
  action_id: "draft_emails" | "show_cost_impact" | "generate_report" | "review_pending";
  label: string;
  query?: string | null;
  count?: number | null;
}

export interface StructuredAnswerPayload {
  card_kind: "delay_analysis" | "materials_status";
  verdict_line: string;
  forecast_finish_date?: string;
  contract_finish_date?: string;
  forecast_delay_days?: number;
  key_numbers: KeyMetricTile[];
  top_drivers: DelayedMaterialRow[];
  other_items: DelayedMaterialRow[];
  suspected_causes: SuspectedCauseNote[];
  amber_suggests_text: string;
  suggested_actions: SuggestedActionItem[];
  pending_approvals_notice?: string | null;
  follow_up_chips: string[];
}

export interface VendorEmailDraftApproval {
  approval_id: string;
  material_id: string;
  material_name: string;
  quantity_display: string;
  po_number: string;
  vendor_id: string;
  vendor_name: string;
  to_email?: string | null;
  subject: string;
  body: string;
  why: string;
  response_deadline: string;
  idempotency_key: string;
  confidence: number;
  confidence_label?: string;
  irreversible: boolean;
  needs_human_review: boolean;
  missing_contact: boolean;
  human_review_prompt?: string | null;
  status: "PENDING" | "SENT" | "REJECTED" | "NEEDS_HUMAN_REVIEW" | "WAITING_REPLY";
  sent_log_id?: number | null;
  sent_message_id?: string | null;
  citations: SourceRef[];
}

export interface PendingItem {
  item_id: string;
  kind: "approval_email" | "approval_gate" | "vendor_reply";
  title: string;
  summary: string;
  vendor_id?: string | null;
  vendor_name?: string | null;
  material_id?: string | null;
  material_name?: string | null;
  created_at: string;
  draft?: VendorEmailDraftApproval | null;
  reply_email?: {
    email_id?: string;
    date?: string;
    from?: string;
    subject?: string;
    body?: string;
  } | null;
  replan_summary?: string | null;
  updated_range?: Record<string, any> | null;
  citations: SourceRef[];
}

export interface PendingListResponse {
  count: number;
  items: PendingItem[];
  waiting_replies_count?: number;
  waiting_replies?: Record<string, any>[];
  recovery_notice?: RecoveryNotice | null;
  simulated_day: number;
  as_of_date: string;
}

export interface ReportCardPayload {
  currency: "INR";
  report_id: string;
  job_id: string;
  state_hash: string;
  verdict: "ON TRACK" | "AT RISK" | "DELAYED";
  scope_confirmation: string;
  report_date: string;
  simulated_day_range: string;
  contract_finish_date: string;
  forecast_finish_range: string;
  will_finish_on_time: string;
  kpis: { label: string; value: string; delta: string; tone: string }[];
  pdf_url: string;
  docx_url?: string;
  json_url: string;
  title?: string;
  project_name?: string;
  filename?: string;
  file_size_bytes?: number;
  report_json: Record<string, any>;
}

export interface BidExclusionDetail {
  item: string;
  estimated_add_cost_inr?: number | null;
  impact_note: string;
  citation: SourceRef;
  allowance_citation?: SourceRef | null;
}

export interface BidComparisonNumberCite {
  metric: string;
  label: string;
  value_display: string;
  numeric_value?: number | null;
  formula?: string | null;
  citations: SourceRef[];
}

export interface BidComparisonRow {
  rank: number;
  bid_id: string;
  vendor_id: string;
  vendor_name: string;
  model_number?: string | null;
  status_label: string;
  base_price_inr?: number | null;
  exclusions_add_inr: number;
  leveled_price_inr?: number | null;
  budget_delta_inr?: number | null;
  within_budget?: boolean | null;
  quoted_delivery_date?: string | null;
  meets_target_date?: boolean | null;
  scope_completeness_pct: number;
  exclusions: BidExclusionDetail[];
  spec_flags: string[];
  missing_fields: string[];
  cited_numbers: BidComparisonNumberCite[];
  citations: SourceRef[];
}

export interface BidLevelingComparisonPayload {
  package_id: string;
  bid_count: number;
  currency: "INR";
  budget_limit_inr: number;
  target_date: string;
  recommended_vendor_id?: string | null;
  recommended_vendor_name?: string | null;
  rationale: string;
  common_scope_items: string[];
  bids: BidComparisonRow[];
  cited_numbers: BidComparisonNumberCite[];
}

export interface ChatQueryResponse {
  currency: "INR";
  query_id: string;
  session_id: string;
  conversation_id?: string | null;
  intent: ChatIntent;
  intent_confidence: number;
  answer_text: string;
  details_text?: string | null;
  scope_note?: string | null;
  needs_clarification?: boolean;
  clarifying_question?: string | null;
  highlight_target?: ProjectHighlightTarget | null;
  materials_table: DelayedMaterialRow[];
  vendors_table: Record<string, any>[];
  bid_comparison?: BidLevelingComparisonPayload | null;
  cost_summary?: Record<string, any> | null;
  email_drafts: VendorEmailDraftApproval[];
  sourcing_result?: Record<string, any> | null;
  vendor_ranking?: Record<string, any> | null;
  risk_assessment?: Record<string, any> | null;
  po_preview?: Record<string, any> | null;
  report_card?: ReportCardPayload | null;
  structured_card?: StructuredAnswerPayload | null;
  steps_taken?: string[];
  orchestrator_job_id?: string | null;
  execution_trail?: Record<string, any>[];
  cost_meter?: {
    total_llm_calls?: number;
    total_tokens?: number;
    llm_latency_ms?: number;
    tool_latency_ms?: number;
    total_cost_usd?: number;
    total_cost_inr?: number;
  } | null;
  rfq_barrier?: Record<string, any> | null;
  pending_count: number;
  citations: SourceRef[];
  confidence: {
    score: number;
    rationale: string;
    missing_data: string[];
    requires_human_handoff: boolean;
  };
  confidence_label?: string;
  needs_human_review: boolean;
  log_id?: number | null;
  created_at: string;
}

export interface ApprovalExecutionItem {
  approval_id: string;
  status: "SENT" | "REJECTED" | "SKIPPED_DUPLICATE" | "NEEDS_HUMAN_REVIEW";
  vendor_id: string;
  vendor_name: string;
  to_email?: string | null;
  confirmation_text: string;
  waiting_status?: string | null;
  log_id?: number | null;
  message_id?: string | null;
  idempotency_key: string;
}

export interface BatchApprovalResponse {
  results: ApprovalExecutionItem[];
  remaining_pending_count: number;
}

export interface ConversationRecord {
  conversation_id: string;
  session_id: string;
  title: string;
  created_at: string;
  updated_at: string;
  message_count?: number;
}

export interface MessageRecord {
  message_id: string;
  conversation_id: string;
  role: "user" | "assistant" | "system";
  content: string;
  payload?: ChatQueryResponse | null;
  created_at: string;
}

export interface ConversationDetailResponse {
  conversation: ConversationRecord;
  messages: MessageRecord[];
  recovery_notice?: RecoveryNotice | null;
}

export interface ProjectSummary {
  currency: "INR";
  project_id: string;
  project_name: string;
  location: string;
  simulated_day: number;
  as_of_date: string;
  overall_completion_pct: number;
  planned_completion_pct: number;
  budget_total_inr: number;
  budget_committed_inr: number;
  budget_spent_inr: number;
  budget_remaining_inr: number;
  forecast_final_cost_inr: number;
  floors_built: number;
  floors_in_progress: number;
  floors_total: number;
  project_status: "On track" | "At risk" | "Delayed";
  verdict_code: "ON TRACK" | "AT RISK" | "DELAYED";
  contract_finish_date: string;
  forecast_finish_earliest: string;
  forecast_finish_likely: string;
  forecast_finish_latest: string;
  forecast_delay_days_likely: number;
  confidence_label: "High confidence" | "Medium confidence" | "Low confidence";
  confidence_score: number;
  waiting_replies_count: number;
  pending_approvals_count: number;
  delayed_items_count: number;
  gst_note: string;
}

export interface FloorOverviewItem {
  floor_id: string;
  floor_number: number;
  is_roof: boolean;
  short_label: string;
  name: string;
  status: "BUILT" | "IN_PROGRESS" | "REMAINING";
  plain_status: "Built" | "In progress" | "Remaining";
  pct_complete: number;
  product_count: number;
  delay_count: number;
  has_delay: boolean;
  product_codes: string[];
}

export interface FloorProductSummary {
  material_id: string;
  name: string;
  plain_status: string;
  raw_status: string;
  qty_needed: number;
  qty_installed: number;
  qty_on_site: number;
  qty_in_transit: number;
  qty_ordered: number;
  qty_to_buy: number;
  unit: string;
  is_delayed: boolean;
  days_late: number;
  waiting_for_vendor_reply: boolean;
}

export interface FloorDelaySummary {
  delay_id: string;
  material_id: string;
  material_name: string;
  vendor_id: string;
  vendor_name: string;
  days_late: number;
  cause_category: string;
  cause_detail: string;
  cause_certainty: "Confirmed" | "Suspected";
  confidence_label: "High confidence" | "Medium confidence" | "Low confidence";
  confidence_score: number;
  needs_human_review: boolean;
}

export interface FloorDetail extends FloorOverviewItem {
  work_done: string[];
  work_remaining: string[];
  products: FloorProductSummary[];
  delays: FloorDelaySummary[];
}

export interface ProductChipItem {
  material_id: string;
  name: string;
  package_name: string;
  plain_status: string;
  raw_status: string;
  qty_needed: number;
  qty_installed: number;
  qty_on_site: number;
  qty_in_transit: number;
  qty_ordered: number;
  qty_to_buy: number;
  unit: string;
  total_cost_inr: number;
  vendor_id: string;
  vendor_name: string;
  floor_ids: string[];
  floor_labels: string[];
  is_delayed: boolean;
  days_late: number;
  waiting_for_vendor_reply: boolean;
}

export interface ProductDetail extends ProductChipItem {
  currency: "INR";
  unit_cost_inr: number;
  vendor_email?: string | null;
  po_number: string;
  required_on_site_date: string;
  expected_delivery_earliest: string;
  expected_delivery_likely: string;
  expected_delivery_latest: string;
  expected_delivery_range: string;
  latest_safe_order_date?: string | null;
  delay_note?: string | null;
  replan_note?: string | null;
  confidence_label: "High confidence" | "Medium confidence" | "Low confidence";
  confidence_score: number;
  needs_human_review: boolean;
  suggested_question: string;
  citations: SourceRef[];
}

export function getAuthHeaders(): Record<string, string> {
  if (typeof window === "undefined") return {};
  try {
    const tok = window.localStorage.getItem("amber_auth_token");
    if (tok && tok.trim()) {
      return { Authorization: `Bearer ${tok.trim()}` };
    }
  } catch {
    // ignore storage restriction
  }
  return {};
}

const CONVERSATION_CACHE_MAX = 30;
const CONVERSATION_CACHE = new Map<string, ConversationDetailResponse>();
const CONVERSATION_INFLIGHT = new Map<string, Promise<ConversationDetailResponse>>();

function _convCacheScope(): string {
  if (typeof window === "undefined") return "guest";
  try {
    const tok = window.localStorage.getItem("amber_auth_token");
    return tok && tok.trim() ? `tok:${tok.trim().slice(-12)}` : "guest";
  } catch {
    return "guest";
  }
}

function _convCacheKey(conversationId: string): string {
  return `${_convCacheScope()}::${conversationId}`;
}

function _putConvCache(conversationId: string, detail: ConversationDetailResponse): void {
  const key = _convCacheKey(conversationId);
  if (CONVERSATION_CACHE.has(key)) {
    CONVERSATION_CACHE.delete(key);
  }
  CONVERSATION_CACHE.set(key, detail);
  while (CONVERSATION_CACHE.size > CONVERSATION_CACHE_MAX) {
    const oldest = CONVERSATION_CACHE.keys().next().value;
    if (oldest !== undefined) CONVERSATION_CACHE.delete(oldest);
    else break;
  }
}

async function reqJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...getAuthHeaders(),
      ...(init?.headers || {}),
    },
  });
  if (!res.ok) {
    const detail = await res.text().catch(() => res.statusText);
    throw new Error(`API ${res.status}: ${detail}`);
  }
  return (await res.json()) as T;
}

export function resolveBackendUrl(path: string): string {
  if (!path) return "";
  if (path.startsWith("http://") || path.startsWith("https://")) return path;
  return `${API_BASE}${path}`;
}

export async function downloadReportFile(
  pathOrUrl: string,
  fallbackFilename: string,
  stateHash?: string
): Promise<void> {
  let rel = pathOrUrl;
  if (rel.startsWith("http://") || rel.startsWith("https://")) {
    try {
      const parsed = new URL(rel);
      rel = `${parsed.pathname}${parsed.search}`;
    } catch {
      // Keep original URL if unparseable
    }
  }
  const addParam = (u: string, key: string, val: string) => {
    if (u.includes(`${key}=`)) return u;
    return `${u}${u.includes("?") ? "&" : "?"}${key}=${encodeURIComponent(val)}`;
  };
  rel = addParam(rel, "download", "true");
  if (stateHash) {
    rel = addParam(rel, "state_hash", stateHash);
  }

  // Prefer same-origin Next.js proxy (/amber-api/...) so browser downloads stay on the same site without CORS issues.
  const sameOriginUrl = rel.startsWith("/") ? `/amber-api${rel}` : rel;
  let res: Response;
  try {
    res = await fetch(sameOriginUrl, { method: "GET", headers: getAuthHeaders() });
    if (!res.ok && res.status === 404 && rel.startsWith("/")) {
      res = await fetch(resolveBackendUrl(rel), { method: "GET", headers: getAuthHeaders() });
    }
  } catch {
    res = await fetch(resolveBackendUrl(rel), { method: "GET", headers: getAuthHeaders() });
  }

  if (!res.ok) {
    const detail = await res.text().catch(() => res.statusText);
    throw new Error(`Download failed (${res.status}): ${detail}`);
  }
  const disp = res.headers.get("Content-Disposition") || "";
  const match = disp.match(/filename="?([^"]+)"?/i);
  const filename = match?.[1] || fallbackFilename;
  const blob = await res.blob();
  const objUrl = window.URL.createObjectURL(blob);
  try {
    const a = document.createElement("a");
    a.href = objUrl;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
  } finally {
    window.setTimeout(() => window.URL.revokeObjectURL(objUrl), 1500);
  }
}

export const chatApi = {
  // Pending & recovery
  fetchPending: (sessionId = "CHAT-ALPHA-MAIN") =>
    reqJson<PendingListResponse>(`/pending?session_id=${encodeURIComponent(sessionId)}`),

  fetchRecovery: (sessionId = "CHAT-ALPHA-MAIN") =>
    reqJson<RecoveryNotice>(`/api/chat/recovery?session_id=${encodeURIComponent(sessionId)}`),

  // Conversations (SQLite persistent history)
  listConversations: (sessionId = "CHAT-ALPHA-MAIN") =>
    reqJson<ConversationRecord[]>(
      `/api/conversations?session_id=${encodeURIComponent(sessionId)}`
    ),

  createConversation: (sessionId = "CHAT-ALPHA-MAIN", title = "New conversation") =>
    reqJson<ConversationRecord>("/api/conversations", {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId, title }),
    }),

  getCachedConversation: (conversationId: string): ConversationDetailResponse | null => {
    const key = _convCacheKey(conversationId);
    return CONVERSATION_CACHE.get(key) ?? null;
  },

  invalidateConversationCache: (conversationId?: string): void => {
    if (!conversationId) {
      CONVERSATION_CACHE.clear();
      CONVERSATION_INFLIGHT.clear();
      return;
    }
    const key = _convCacheKey(conversationId);
    CONVERSATION_CACHE.delete(key);
    CONVERSATION_INFLIGHT.delete(key);
  },

  getConversation: (
    conversationId: string,
    opts?: { forceRefresh?: boolean }
  ): Promise<ConversationDetailResponse> => {
    const key = _convCacheKey(conversationId);
    if (!opts?.forceRefresh) {
      const cached = CONVERSATION_CACHE.get(key);
      if (cached) return Promise.resolve(cached);
      const pending = CONVERSATION_INFLIGHT.get(key);
      if (pending) return pending;
    }
    const req = reqJson<ConversationDetailResponse>(
      `/api/conversations/${encodeURIComponent(conversationId)}?include_memory=0`
    )
      .then((detail) => {
        _putConvCache(conversationId, detail);
        return detail;
      })
      .finally(() => {
        CONVERSATION_INFLIGHT.delete(key);
      });
    CONVERSATION_INFLIGHT.set(key, req);
    return req;
  },

  prefetchConversation: (conversationId: string): void => {
    if (!conversationId) return;
    const key = _convCacheKey(conversationId);
    if (CONVERSATION_CACHE.has(key) || CONVERSATION_INFLIGHT.has(key)) return;
    void chatApi.getConversation(conversationId).catch(() => {});
  },

  prefetchConversationsBatch: async (conversationIds: string[]): Promise<void> => {
    const missing = conversationIds
      .filter((id) => {
        if (!id) return false;
        const key = _convCacheKey(id);
        return !CONVERSATION_CACHE.has(key) && !CONVERSATION_INFLIGHT.has(key);
      })
      .slice(0, 6);
    if (missing.length === 0) return;
    try {
      const res = await reqJson<{ conversations: Record<string, ConversationDetailResponse> }>(
        `/api/conversations/batch?ids=${encodeURIComponent(missing.join(","))}&include_memory=0`
      );
      if (res?.conversations) {
        for (const [cid, detail] of Object.entries(res.conversations)) {
          _putConvCache(cid, detail);
        }
      }
    } catch {
      // ignore background prefetch errors
    }
  },

  renameConversation: (conversationId: string, title: string) => {
    chatApi.invalidateConversationCache(conversationId);
    return reqJson<ConversationRecord>(
      `/api/conversations/${encodeURIComponent(conversationId)}`,
      { method: "PATCH", body: JSON.stringify({ title }) }
    );
  },

  deleteConversation: (conversationId: string) => {
    chatApi.invalidateConversationCache(conversationId);
    return reqJson<{ deleted: boolean; conversation_id: string }>(
      `/api/conversations/${encodeURIComponent(conversationId)}`,
      { method: "DELETE" }
    );
  },

  // Chat Query & Approvals
  query: (query: string, sessionId = "CHAT-ALPHA-MAIN", conversationId?: string) =>
    reqJson<ChatQueryResponse>("/api/chat/query", {
      method: "POST",
      body: JSON.stringify({
        query,
        session_id: sessionId,
        conversation_id: conversationId || null,
        use_llm: true,
      }),
    }),

  queryStream: async (
    query: string,
    sessionId = "CHAT-ALPHA-MAIN",
    conversationId?: string,
    onProgress?: (prog: { mode: "typing" | "steps"; label: string; intent?: ChatIntent | null }) => void,
    onPartial?: (partial: Partial<ChatQueryResponse>) => void
  ): Promise<ChatQueryResponse> => {
    const res = await fetch(`${API_BASE}/api/chat/query/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "text/event-stream", ...getAuthHeaders() },
      body: JSON.stringify({
        query,
        session_id: sessionId,
        conversation_id: conversationId || null,
        use_llm: true,
      }),
    });
    if (!res.ok || !res.body) {
      return chatApi.query(query, sessionId, conversationId);
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let finalResponse: ChatQueryResponse | null = null;
    let streamError: string | null = null;

    const processBlock = (block: string) => {
      let evName = "message";
      const dataLines: string[] = [];
      for (const rawLine of block.split(/\r?\n/)) {
        if (rawLine.startsWith("event:")) {
          evName = rawLine.slice(6).trim();
        } else if (rawLine.startsWith("data:")) {
          dataLines.push(rawLine.slice(5).trim());
        }
      }
      if (dataLines.length === 0) return;
      try {
        const parsed = JSON.parse(dataLines.join("\n"));
        if (evName === "progress" && onProgress && parsed?.label) {
          onProgress({
            mode: parsed.mode === "typing" ? "typing" : "steps",
            label: String(parsed.label),
            intent: parsed.intent ?? null,
          });
        } else if (evName === "delta" && onPartial && parsed?.text != null) {
          onPartial({ answer_text: String(parsed.text) });
        } else if (evName === "partial" && onPartial && parsed) {
          onPartial(parsed as Partial<ChatQueryResponse>);
        } else if (evName === "result" && parsed?.response) {
          finalResponse = parsed.response as ChatQueryResponse;
        } else if (evName === "error" && parsed?.detail) {
          streamError = String(parsed.detail);
        }
      } catch {
        // ignore partial JSON noise
      }
    };

    try {
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const blocks = buffer.split(/\r?\n\r?\n/);
        buffer = blocks.pop() || "";
        for (const blk of blocks) {
          if (blk.trim()) processBlock(blk);
        }
      }
      if (buffer.trim()) processBlock(buffer);
    } catch (streamReadErr) {
      if (streamError) {
        throw new Error(streamError);
      }
      if (finalResponse) {
        return finalResponse;
      }
      try {
        return await chatApi.query(query, sessionId, conversationId);
      } catch {
        throw streamReadErr;
      }
    }
    if (streamError) {
      throw new Error(streamError);
    }
    if (finalResponse) {
      return finalResponse;
    }
    return chatApi.query(query, sessionId, conversationId);
  },

  decideApprovals: (
    decisions: {
      approval_id: string;
      decision: "send" | "reject";
      edited_subject?: string;
      edited_body?: string;
      note?: string;
    }[],
    sessionId = "CHAT-ALPHA-MAIN"
  ) =>
    reqJson<BatchApprovalResponse>("/api/chat/approvals/decide", {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId, decisions }),
    }),

  ackPendingReply: (eventId: string, sessionId = "CHAT-ALPHA-MAIN") =>
    reqJson<{ acknowledged: string; remaining_pending_count: number }>(
      `/api/chat/pending/${encodeURIComponent(eventId)}/ack?session_id=${encodeURIComponent(sessionId)}`,
      { method: "POST" }
    ),

  // Interactive Project View
  fetchProjectSummary: (sessionId = "CHAT-ALPHA-MAIN") =>
    reqJson<ProjectSummary>(`/project/summary?session_id=${encodeURIComponent(sessionId)}`),

  fetchProjectFloors: (sessionId = "CHAT-ALPHA-MAIN") =>
    reqJson<FloorOverviewItem[]>(`/project/floors?session_id=${encodeURIComponent(sessionId)}`),

  fetchFloorDetail: (floorId: string, sessionId = "CHAT-ALPHA-MAIN") =>
    reqJson<FloorDetail>(
      `/floors/${encodeURIComponent(floorId)}?session_id=${encodeURIComponent(sessionId)}`
    ),

  fetchProjectProducts: (sessionId = "CHAT-ALPHA-MAIN") =>
    reqJson<ProductChipItem[]>(`/project/products?session_id=${encodeURIComponent(sessionId)}`),

  fetchProductDetail: (code: string, sessionId = "CHAT-ALPHA-MAIN") =>
    reqJson<ProductDetail>(
      `/products/${encodeURIComponent(code)}?session_id=${encodeURIComponent(sessionId)}`
    ),

  // Document & Vendor Contact Memory
  listMemory: (sessionId = "CHAT-ALPHA-MAIN") =>
    reqJson<MemoryListResponse>(
      `/api/chat/documents?session_id=${encodeURIComponent(sessionId)}`
    ),

  uploadDocument: async (
    file: File,
    sessionId = "CHAT-ALPHA-MAIN",
    conversationId?: string
  ): Promise<DocumentUploadResponse> => {
    const form = new FormData();
    form.append("file", file);
    form.append("session_id", sessionId);
    if (conversationId) form.append("conversation_id", conversationId);
    form.append("use_llm", "true");
    const res = await fetch(`${API_BASE}/api/chat/documents/upload`, {
      method: "POST",
      headers: getAuthHeaders(),
      body: form,
    });
    if (!res.ok) {
      const detail = await res.text().catch(() => res.statusText);
      throw new Error(`Upload failed (${res.status}): ${detail}`);
    }
    return (await res.json()) as DocumentUploadResponse;
  },

  deleteDocument: (docId: string, sessionId = "CHAT-ALPHA-MAIN") =>
    reqJson<{ deleted: boolean; doc_id: string; documents_count: number; contacts_count: number }>(
      `/api/chat/documents/${encodeURIComponent(docId)}?session_id=${encodeURIComponent(sessionId)}`,
      { method: "DELETE" }
    ),

  // Budget Tracker & Return Reminders
  fetchBudgetAlerts: (sessionId = "CHAT-ALPHA-MAIN") =>
    reqJson<BudgetAlertsListResponse>(
      `/api/chat/budget-alerts?session_id=${encodeURIComponent(sessionId)}`
    ),

  ackBudgetAlert: (alertId: string, sessionId = "CHAT-ALPHA-MAIN") =>
    reqJson<{ acknowledged: string; remaining_pending_count: number }>(
      `/api/chat/budget-alerts/${encodeURIComponent(alertId)}/ack?session_id=${encodeURIComponent(sessionId)}`,
      { method: "POST" }
    ),

  // Hidden dev simulation (?dev=1 only)
  devSimulate: (
    kind: "advance_day" | "inject_late_reply" | "force_restart",
    sessionId = "CHAT-ALPHA-MAIN"
  ) =>
    reqJson<PendingListResponse>(
      `/api/chat/dev/simulate?session_id=${encodeURIComponent(sessionId)}`,
      { method: "POST", body: JSON.stringify({ kind }) }
    ),

  // Persistent Audit Log & Storage Inspection
  fetchAuditLog: (sessionId = "CHAT-ALPHA-MAIN", scope: "all" | "session" = "all") =>
    reqJson<AuditLogResponse>(
      `/api/chat/audit-log?session_id=${encodeURIComponent(sessionId)}&scope=${scope}&limit=300`
    ),

  downloadAuditLog: async (
    format: "md" | "csv" | "json",
    sessionId = "CHAT-ALPHA-MAIN",
    scope: "all" | "session" = "all"
  ) => {
    await downloadReportFile(
      `/api/chat/audit-log/download?format=${format}&session_id=${encodeURIComponent(sessionId)}&scope=${scope}`,
      `Amber-Audit-Log.${format}`
    );
  },

  prepareSourcingRfq: (payload: {
    vendor_id: string;
    sku_id: string;
    material_id: string;
    quantity?: number;
    max_budget_inr?: number | null;
    required_delivery_date?: string | null;
    conversation_id?: string | null;
    session_id?: string;
  }) =>
    reqJson<ChatQueryResponse>("/api/chat/sourcing/prepare-rfq", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  prepareSourcingPo: (payload: {
    vendor_id: string;
    sku_id: string;
    material_id: string;
    quantity?: number;
    max_budget_inr?: number | null;
    required_delivery_date?: string | null;
    conversation_id?: string | null;
    session_id?: string;
  }) =>
    reqJson<ChatQueryResponse>("/api/chat/sourcing/prepare-po", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  confirmSourcingPo: (payload: {
    vendor_id: string;
    sku_id: string;
    material_id: string;
    quantity?: number;
    idempotency_key?: string;
    conversation_id?: string | null;
    session_id?: string;
    confirmed: boolean;
  }) =>
    reqJson<{ po_id: string; duplicate_suppressed: boolean; chat_response: ChatQueryResponse }>(
      "/api/chat/sourcing/confirm-po",
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    ),
};
