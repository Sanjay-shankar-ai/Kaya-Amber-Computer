import { SourceDocumentView, SourceRef } from "./types";
import { formatINR } from "./utils";

/* --------------------------------------------------------------------------
 * Grounded Project Alpha Citations (INR, DD-MM-YYYY) — offline fallback only
 * -------------------------------------------------------------------------- */
export const CITATIONS: Record<string, SourceRef> = {
  SPEC_P2: {
    id: "cit-spec-p2",
    source_type: "pdf",
    document: "specs/SPEC-26-24-13-480V-Switchgear.pdf",
    locator: "page=2",
    excerpt:
      "REQ-SWG-03: Minimum 65 kAIC RMS Symmetrical at 480V. REQ-SWG-04: Silver- or Tin-Plated Copper ONLY (Aluminum prohibited).",
    verified: true,
    citedBy: ["Switchgear Bid Leveling", "Apex Spec Deviation", "Meridian Compliance Audit"],
  },
  SPEC_P3: {
    id: "cit-spec-p3",
    source_type: "pdf",
    document: "specs/SPEC-26-24-13-480V-Switchgear.pdf",
    locator: "page=3",
    excerpt:
      "Standard Leveling Allowances (excl. GST): Seismic Zone 4 Bracing ₹80,00,000 | Factory Witness Test ₹38,00,000 | FOB Freight ₹32,00,000 | 2x 800A Spares ₹28,50,000 | Relay Study ₹18,50,000.",
    verified: true,
    citedBy: ["Switchgear Bid Leveling", "Executive Report"],
  },
  BID2_P1: {
    id: "cit-bid2-p1",
    source_type: "bid",
    document: "bids/BID-002-Meridian-Switchgear-Works.pdf",
    locator: "page=1",
    excerpt:
      "Base Lump-Sum Price: ₹11,85,00,000 (excl. GST, turnkey scope inside ₹12,20,00,000 CapEx cap). Quoted Delivery Date on Bid Form: 01-03-2027.",
    verified: true,
    citedBy: ["Switchgear Bid Leveling", "Meridian Delivery Conflict"],
  },
  EML_008: {
    id: "cit-eml-008",
    source_type: "email",
    document: "emails/inbox/EML-008.json",
    locator: "email_id=EML-008",
    excerpt:
      "[09-08-2026] Meridian VP Ops: Breaker sub-assembly backlog pushes realistic FOB Jobsite delivery for BID-002 to 28-04-2027 (44 days AFTER 15-03-2027).",
    verified: true,
    citedBy: ["Delayed Materials Audit", "ACT-105 Schedule Risk"],
  },
  EML_006: {
    id: "cit-eml-006",
    source_type: "email",
    document: "emails/inbox/EML-006.json",
    locator: "email_id=EML-006",
    excerpt:
      "[07-08-2026] Ironclad Structural: Structural PE on leave; uploaded PDF for SUB-017 is unstamped catalog draft and Zone 4 lateral calculation sheet failed to attach.",
    verified: true,
    citedBy: ["SUB-017 Needs Human Review"],
  },
  ACT_105: {
    id: "cit-act-105",
    source_type: "schedule",
    document: "schedule.json",
    locator: "activity_id=ACT-105",
    excerpt:
      "ACT-105 | 480V Main Switchgear Fabrication & Delivery | Critical Path | Float: 0d | Hard Milestone: 15-03-2027.",
    verified: true,
    citedBy: ["Delayed Materials Audit", "Executive Report"],
  },
};

export const SOURCE_DOCUMENTS: Record<string, SourceDocumentView> = {
  "emails/inbox/EML-008.json|email_id=EML-008": {
    document: "emails/inbox/EML-008.json",
    title: "INBOX THREAD — EML-008",
    source_type: "email",
    locator: "email_id=EML-008",
    email: {
      email_id: "EML-008",
      date: "09-08-2026",
      from: "Elena Rostova <bids@meridianswg.example.com>",
      to: "procurement@projectalpha.example.com",
      subject: "URGENT Factory Allocation Notice — BID-002 (480V Switchgear Lead Time Update)",
      attachments: [],
      body_lines: [
        { text: "Following up on our BID-002 (₹11,85,00,000 excl. GST for MSW-480V-65K):" },
        {
          text: "Although the bid form listed 01-03-2027, our breaker sub-assembly plant just confirmed a 6-week copper breaker allocation backlog.",
          highlight: true,
        },
        {
          text: "Realistic FOB Jobsite delivery for Project Alpha is now 28-04-2027 (44 days AFTER 15-03-2027) unless expedited (+₹29,50,000).",
          highlight: true,
        },
      ],
    },
    cited_by: ["Delayed Materials Audit", "ACT-105 Schedule Risk"],
  },
};

/* --------------------------------------------------------------------------
 * Landing Page Sample Executive Brief Preview (Reconciled INR, excl. GST)
 * -------------------------------------------------------------------------- */
export const LANDING_SAMPLE_BRIEF = {
  project_no: "PA-24MW-2026",
  title: "Project Alpha Procurement & Delay Brief",
  project_name: "Project Alpha — 24MW Tier III Data Center",
  date_range: "10-08-2026 · Simulated Day 1",
  kpis: [
    {
      label: "Total project budget (excl. GST)",
      value: formatINR(1045000000, { compact: true }),
      delta: "13 reconciled packages",
    },
    {
      label: "480V switchgear CapEx cap",
      value: formatINR(122000000, { compact: true }),
      delta: "Meridian bid ₹11.85 Cr",
    },
    {
      label: "Critical-path delay",
      value: "+44 days",
      delta: "Forecast finish 28-04-2027",
    },
    {
      label: "Switchgear expedite quote",
      value: formatINR(2950000, { compact: true }),
      delta: "Keeps total inside ₹12.2 Cr cap",
    },
  ],
  bid_comparison: [
    {
      bid_id: "BID-002",
      vendor_name: "Meridian Switchgear Works",
      model_number: "MSW-480V-65K",
      base_price_inr: 118500000,
      exclusions_total_inr: 0,
      leveled_price_inr: 118500000,
      live_projected_delivery: "2027-04-28",
      meets_milestone: false as boolean | null,
    },
    {
      bid_id: "BID-001",
      vendor_name: "Apex Power Systems",
      model_number: "APX-SWG-480A",
      base_price_inr: 108000000,
      exclusions_total_inr: 17850000,
      leveled_price_inr: 125850000,
      live_projected_delivery: "2027-03-08",
      meets_milestone: true as boolean | null,
    },
    {
      bid_id: "BID-003",
      vendor_name: "Northstar Electrical Supply",
      model_number: "NES-SG480-CU65",
      base_price_inr: 125800000,
      exclusions_total_inr: 1850000,
      leveled_price_inr: 127650000,
      live_projected_delivery: "2027-02-20",
      meets_milestone: true as boolean | null,
    },
    {
      bid_id: "BID-004",
      vendor_name: "VoltEdge Distribution",
      model_number: "VED-480-PRO",
      base_price_inr: 113500000,
      exclusions_total_inr: 0,
      leveled_price_inr: 113500000,
      live_projected_delivery: "",
      meets_milestone: null as boolean | null,
    },
  ],
};
