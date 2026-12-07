"use client";

import React, { useMemo, useState } from "react";
import { AlertCircle, RefreshCw } from "lucide-react";
import {
  FloorOverviewItem,
  ProductChipItem,
  ProjectHighlightTarget,
  ProjectSummary,
} from "@/lib/chat-api";
import { cn, formatINR, formatIndianDate } from "@/lib/utils";
import { StatusChip, TermHint } from "@/components/ui-primitives";
import { RealisticBuildingElevation } from "@/components/project/realistic-building-elevation";
import { FinishedBuilding3D } from "@/components/project/finished-building-3d";

type ProductFilter = "all" | "delayed" | "to_buy" | "on_site";

function dotColor(p: ProductChipItem): string {
  if (p.waiting_for_vendor_reply) return "bg-status-warning";
  if (p.is_delayed || p.raw_status === "YET_TO_BUY") return "bg-status-risk";
  if (p.raw_status === "DELIVERED") return "bg-status-success";
  if (p.raw_status === "IN_TRANSIT") return "bg-navy";
  return "bg-gold";
}

export function ProjectView({
  summary,
  floors,
  products,
  loading,
  error,
  highlight,
  onRetry,
  onClickFloor,
  onClickProduct,
}: {
  summary: ProjectSummary | null;
  floors: FloorOverviewItem[];
  products: ProductChipItem[];
  loading: boolean;
  error: string | null;
  highlight: ProjectHighlightTarget | null;
  onRetry: () => void;
  onClickFloor: (floorId: string) => void;
  onClickProduct: (code: string) => void;
}) {
  const [filter, setFilter] = useState<ProductFilter>("all");
  const [hoveredFloorNum, setHoveredFloorNum] = useState<number | null>(null);
  const [hoveredFloorLabel, setHoveredFloorLabel] = useState<string | null>(null);

  const filteredProducts = useMemo(() => {
    if (filter === "delayed") {
      return products.filter((p) => p.is_delayed || p.waiting_for_vendor_reply);
    }
    if (filter === "to_buy") {
      return products.filter((p) => p.qty_to_buy > 0);
    }
    if (filter === "on_site") {
      return products.filter((p) => p.qty_installed > 0 || p.qty_on_site > 0);
    }
    return products;
  }, [products, filter]);

  if (error && !summary) {
    return (
      <div className="flex h-full items-center justify-center p-6">
        <div className="max-w-sm rounded-card border border-status-risk/30 bg-white p-6 text-center shadow-soft">
          <AlertCircle className="mx-auto h-6 w-6 text-status-risk" />
          <p className="mt-2 font-heading text-base font-bold text-navy">
            Could not load project view
          </p>
          <p className="mt-1 text-xs text-ink-muted">{error}</p>
          <button
            type="button"
            onClick={onRetry}
            className="btn-secondary mt-4 px-4 py-2 text-xs cursor-pointer"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>Try again</span>
          </button>
        </div>
      </div>
    );
  }

  // Floors ordered Roof -> Floor 6 -> ... -> Floor 1
  const orderedFloors = [...floors].sort((a, b) => b.floor_number - a.floor_number);

  return (
    <div className="h-full overflow-y-auto px-4 py-5 sm:px-6 space-y-6">
      {/* Quiet Project Title Strip */}
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h1 className="font-heading text-xl sm:text-2xl font-bold tracking-tight text-navy">
            {summary?.project_name || "Project Alpha — 24MW Tier III Data Center"}
          </h1>
          <p className="mt-0.5 text-xs text-ink-muted">
            As of {summary ? formatIndianDate(summary.as_of_date) : "10-08-2026"} · All figures in
            ₹ (excl. GST)
          </p>
        </div>
        {summary && (
          <StatusChip
            label={summary.project_status}
            tone={
              summary.verdict_code === "DELAYED"
                ? "risk"
                : summary.verdict_code === "AT RISK"
                ? "warning"
                : "success"
            }
          />
        )}
      </div>

      {/* Top: 4 Summary Tiles */}
      <div className="grid grid-cols-2 xl:grid-cols-4 gap-3">
        {loading && !summary ? (
          Array.from({ length: 4 }).map((_, i) => (
            <div
              key={i}
              className="h-24 rounded-card border border-sand bg-paper animate-pulse"
            />
          ))
        ) : summary ? (
          <>
            <div className="rounded-card border border-sand bg-paper p-4 shadow-soft">
              <p className="text-xs text-ink-muted">
                <TermHint
                  label="Overall completion"
                  explanation="Weighted by package budget across all 26 construction activities."
                />
              </p>
              <p className="mt-1.5 font-heading text-2xl font-bold text-navy">
                {summary.overall_completion_pct.toFixed(1)}%
              </p>
              <p className="mt-0.5 text-[11px] text-ink-muted">
                vs. {summary.planned_completion_pct.toFixed(1)}% planned
              </p>
            </div>

            <div className="rounded-card border border-sand bg-paper p-4 shadow-soft">
              <p className="text-xs text-ink-muted">Budget used</p>
              <p className="mt-1.5 font-heading text-2xl font-bold text-navy">
                {formatINR(summary.budget_spent_inr, { compact: true })}
              </p>
              <p className="mt-0.5 text-[11px] text-ink-muted">
                of {formatINR(summary.budget_total_inr, { compact: true })} total
              </p>
            </div>

            <div className="rounded-card border border-sand bg-paper p-4 shadow-soft">
              <p className="text-xs text-ink-muted">Floors built</p>
              <p className="mt-1.5 font-heading text-2xl font-bold text-navy">
                {summary.floors_built} of {summary.floors_total}
              </p>
              <p className="mt-0.5 text-[11px] text-ink-muted">
                {summary.floors_in_progress > 0
                  ? `${summary.floors_in_progress} floor in progress`
                  : "No active floor work"}
              </p>
            </div>

            <div className="rounded-card border border-sand bg-paper p-4 shadow-soft">
              <p className="text-xs text-ink-muted">Project status</p>
              <p
                className={cn(
                  "mt-1.5 font-heading text-2xl font-bold",
                  summary.verdict_code === "DELAYED"
                    ? "text-status-risk"
                    : summary.verdict_code === "AT RISK"
                    ? "text-status-warning-ink"
                    : "text-status-success"
                )}
              >
                {summary.project_status}
              </p>
              <p
                title={`${summary.confidence_label} (${Math.round(summary.confidence_score * 100)}%)`}
                className="mt-0.5 text-[11px] text-ink-muted cursor-help"
              >
                Finish {formatIndianDate(summary.forecast_finish_earliest)} –{" "}
                {formatIndianDate(summary.forecast_finish_latest)}
              </p>
            </div>
          </>
        ) : null}
      </div>

      {/* Main Visual: Realistic Architectural Elevation (left) + 3D Moving Finished Building (right) */}
      <section
        aria-label="Building cross-section and 3D finished vision"
        className="rounded-card border border-sand bg-white p-5 shadow-soft"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
          <div>
            <h2 className="font-heading text-base font-bold text-navy">
              Building progress by floor
            </h2>
            <p className="text-xs text-ink-muted">
              Hover or click any floor on the architectural elevation to inspect tasks — compare alongside the 3D completed view
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3 text-[11px] text-ink-muted">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-3.5 rounded-sm bg-navy" />
              Built
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span
                className="h-2.5 w-3.5 rounded-sm border border-gold"
                style={{
                  backgroundImage:
                    "repeating-linear-gradient(45deg, #FDF5E6, #FDF5E6 3px, #C9A24B 3px, #C9A24B 5px)",
                }}
              />
              In progress
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-3.5 rounded-sm border border-dashed border-ink-muted/60 bg-paper" />
              Remaining
            </span>
          </div>
        </div>

        <div className="grid items-stretch gap-5 lg:grid-cols-12">
          {/* Left: Realistic Architectural Elevation */}
          <div className="lg:col-span-7 flex items-center justify-center rounded-control border border-sand/80 bg-paper/55 p-3">
            <RealisticBuildingElevation
              floors={orderedFloors}
              highlightedFloorId={highlight?.kind === "floor" ? highlight.id : null}
              hoveredFloorNumber={hoveredFloorNum}
              onHoverFloor={(num, label) => {
                setHoveredFloorNum(num);
                setHoveredFloorLabel(label);
              }}
              onClickFloor={onClickFloor}
            />
          </div>

          {/* Right: 3D Moving Finished Building Preview */}
          <div className="lg:col-span-5 flex">
            <FinishedBuilding3D
              activeFloorNumber={
                hoveredFloorNum ??
                (highlight?.kind === "floor"
                  ? orderedFloors.find(
                      (f) => f.floor_id.toUpperCase() === highlight.id.toUpperCase()
                    )?.floor_number ?? null
                  : null)
              }
              activeFloorLabel={
                hoveredFloorLabel ??
                (highlight?.kind === "floor"
                  ? orderedFloors.find(
                      (f) => f.floor_id.toUpperCase() === highlight.id.toUpperCase()
                    )?.short_label ?? highlight.label
                  : null)
              }
              compact
              className="w-full"
            />
          </div>
        </div>
      </section>

      {/* Clickable Products List */}
      <section
        aria-label="Project products"
        className="rounded-card border border-sand bg-white p-5 shadow-soft"
      >
        <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
          <div>
            <h2 className="font-heading text-base font-bold text-navy">
              Products ({products.length})
            </h2>
            <p className="text-xs text-ink-muted">
              Click any product to check quantities, delivery window, cost in ₹, or ask Amber
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            {(
              [
                { id: "all", label: "All" },
                { id: "delayed", label: "Delayed" },
                { id: "to_buy", label: "Not ordered yet" },
                { id: "on_site", label: "On site" },
              ] as const
            ).map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setFilter(tab.id)}
                className={cn(
                  "rounded-full px-3 py-1 text-xs font-medium transition-colors cursor-pointer",
                  filter === tab.id
                    ? "bg-navy text-white"
                    : "border border-sand bg-paper text-ink-muted hover:text-navy"
                )}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        <div className="flex flex-wrap gap-2">
          {filteredProducts.map((p) => {
            const isHighlighted =
              highlight?.kind === "product" &&
              highlight.id.toUpperCase() === p.material_id.toUpperCase();
            return (
              <button
                key={p.material_id}
                type="button"
                data-testid={`product-chip-${p.material_id}`}
                onClick={() => onClickProduct(p.material_id)}
                className={cn(
                  "inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-left text-xs transition-all duration-150 cursor-pointer",
                  isHighlighted
                    ? "border-gold bg-status-warning-bg/70 ring-2 ring-gold/60 shadow-soft"
                    : "border-sand bg-paper hover:border-navy/40 hover:bg-white"
                )}
              >
                <span className={cn("h-2 w-2 shrink-0 rounded-full", dotColor(p))} />
                <span className="font-medium text-navy max-w-[200px] truncate">{p.name}</span>
                <span className="font-mono text-[11px] text-ink-muted">({p.material_id})</span>
              </button>
            );
          })}
        </div>
      </section>
    </div>
  );
}
