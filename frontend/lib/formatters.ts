/**
 * Shared Indian Rupee (INR) and DD-MM-YYYY date formatting utilities.
 * Single source of truth across landing page, chat workspace, tables, KPIs, and report modal.
 * Never mixes Lakh/Crore with Million/Billion; never emits "$" or "USD".
 */

export interface FormatINROptions {
  /** Use compact Indian units (₹12.5 L / ₹14.5 Cr) for KPI tiles and chart labels. */
  compact?: boolean;
  /** Fixed decimal places for non-compact figures (default 0 for whole rupees) or compact when fixedDecimals=true. */
  decimals?: number;
  /** Keep fixed trailing decimal zeroes even in compact Indian units (e.g. ₹104.50 Cr). */
  fixedDecimals?: boolean;
  /** Prefix positive non-zero values with "+". */
  signed?: boolean;
}

const ISO_DATE_RE = /\b(\d{4})-(\d{2})-(\d{2})\b/g;

function stripTrailingZeros(value: number, maxDecimals = 2): string {
  return value.toFixed(maxDecimals).replace(/\.?0+$/, "");
}

/**
 * Format an amount in Indian Rupees (₹) using Intl.NumberFormat('en-IN')
 * or compact Indian units (Lakh / Crore).
 *
 * Examples:
 *   formatINR(0)                                  -> "₹0"
 *   formatINR(145000000)                          -> "₹14,50,00,000"
 *   formatINR(1250000, { compact: true })         -> "₹12.5 L"
 *   formatINR(145000000, { compact: true })       -> "₹14.5 Cr"
 *   formatINR(-1250000)                           -> "-₹12,50,000"
 *   formatINR(-1250000, { compact: true })        -> "-₹12.5 L"
 *   formatINR(125000.5, { decimals: 2 })          -> "₹1,25,000.50"
 */
export function formatINR(
  amount: number | null | undefined,
  options: FormatINROptions = {}
): string {
  if (amount == null || Number.isNaN(amount) || !Number.isFinite(amount)) {
    return "Data not available";
  }

  const { compact = false, decimals = 0, fixedDecimals = false, signed = false } = options;
  const isNeg = amount < 0;
  const abs = Math.abs(amount);
  const signPrefix = isNeg ? "-" : signed && abs > 0 ? "+" : "";

  if (compact) {
    const compactPlaces = fixedDecimals ? (decimals || 2) : 2;
    const fmtCompact = (val: number) =>
      fixedDecimals ? val.toFixed(compactPlaces) : stripTrailingZeros(val, compactPlaces);
    if (abs >= 1e7) {
      return `${signPrefix}₹${fmtCompact(abs / 1e7)} Cr`;
    }
    if (abs >= 1e5) {
      return `${signPrefix}₹${fmtCompact(abs / 1e5)} L`;
    }
  }

  const formatted = new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(abs);

  // Normalize any non-breaking space that some runtimes insert after ₹
  const clean = formatted.replace(/\u00A0/g, "");
  return `${signPrefix}${clean}`;
}

/**
 * Convert ISO YYYY-MM-DD dates anywhere inside a string into Indian DD-MM-YYYY format.
 * Leaves non-ISO text (e.g. "Data not available", "Not ordered") untouched.
 */
export function formatIndianDate(value: string | null | undefined): string {
  if (!value) return "Data not available";
  return value.replace(ISO_DATE_RE, (_match, year, month, day) => `${day}-${month}-${year}`);
}

/**
 * Format an earliest/likely/latest ISO date range into Indian DD-MM-YYYY.
 */
export function formatIndianDateRange(
  earliest: string,
  likely: string,
  latest: string
): string {
  return `${formatIndianDate(earliest)} to ${formatIndianDate(latest)} (likely ${formatIndianDate(likely)})`;
}

const MONTH_NAMES = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];

/**
 * Format ISO YYYY-MM-DD or DD-MM-YYYY into readable enterprise date ("30 May 2027").
 */
export function formatPrettyDate(value: string | null | undefined): string {
  if (!value) return "Not available";
  const iso = value.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (iso) {
    const mIdx = Number(iso[2]) - 1;
    const mName = MONTH_NAMES[mIdx] || iso[2];
    return `${Number(iso[3])} ${mName} ${iso[1]}`;
  }
  const dmy = value.match(/^(\d{2})-(\d{2})-(\d{4})$/);
  if (dmy) {
    const mIdx = Number(dmy[2]) - 1;
    const mName = MONTH_NAMES[mIdx] || dmy[2];
    return `${Number(dmy[1])} ${mName} ${dmy[3]}`;
  }
  return value;
}
