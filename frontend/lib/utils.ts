import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";
export { formatINR, formatIndianDate, formatIndianDateRange } from "./formatters";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function formatPct(score: number): string {
  return `${Math.round(score * 100)}%`;
}

export function shortKey(key: string): string {
  if (key.length <= 24) return key;
  return `${key.slice(0, 14)}…${key.slice(-8)}`;
}
