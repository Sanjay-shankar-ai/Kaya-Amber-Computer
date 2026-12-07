import { SourceDocumentView } from "./types";

const DEFAULT_API_BASE =
  process.env.NEXT_PUBLIC_AMBER_API_URL || "http://127.0.0.1:8100";

export class AmberApiClient {
  baseUrl: string;

  constructor(baseUrl: string = DEFAULT_API_BASE) {
    this.baseUrl = baseUrl.replace(/\/$/, "");
  }

  async health(): Promise<{
    status: string;
    llm_provider: string;
    strong_model: string;
    cheap_model: string;
    specialists: string[];
  }> {
    const res = await fetch(`${this.baseUrl}/api/health`, { cache: "no-store" });
    if (!res.ok) throw new Error(`Backend offline (${res.status})`);
    return res.json();
  }

  async fetchSource(document: string, locator: string): Promise<SourceDocumentView> {
    const url = `${this.baseUrl}/api/sources?doc=${encodeURIComponent(document)}&locator=${encodeURIComponent(locator)}`;
    const res = await fetch(url, { cache: "no-store" });
    if (!res.ok) throw new Error(`GET /api/sources failed (${res.status})`);
    return res.json();
  }
}

export const amberApi = new AmberApiClient();
