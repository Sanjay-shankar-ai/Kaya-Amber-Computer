/** TypeScript mirrors of Amber Computer backend Pydantic models (INR-native). */

export type SourceType =
  | "pdf"
  | "csv"
  | "json"
  | "email"
  | "schedule"
  | "bid"
  | "vendor_registry";

export interface SourceRef {
  id: string;
  source_type: SourceType;
  document: string;
  locator: string;
  excerpt: string;
  verified: boolean;
  citedBy?: string[];
}

export interface Confidence {
  score: number;
  rationale: string;
  missing_data: string[];
  requires_human_handoff: boolean;
}

export interface SourceDocumentView {
  document: string;
  title: string;
  source_type: SourceType;
  locator: string;
  page?: number;
  total_pages?: number;
  pdf_lines?: Array<{ lineNo: number; text: string; highlight?: boolean }>;
  csv_headers?: string[];
  csv_rows?: Array<{ rowNum: number; cells: string[]; highlight?: boolean }>;
  email?: {
    email_id: string;
    date: string;
    from: string;
    to: string;
    subject: string;
    attachments: string[];
    body_lines: Array<{ text: string; highlight?: boolean }>;
  };
  cited_by: string[];
}
