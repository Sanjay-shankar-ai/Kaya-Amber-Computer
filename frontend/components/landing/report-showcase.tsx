"use client";

import React, { useState } from "react";
import Link from "next/link";
import { motion } from "framer-motion";
import { ArrowRight, Layers } from "lucide-react";
import { SectionHeading } from "@/components/ui-primitives";
import {
  ElevationFloorItem,
  RealisticBuildingElevation,
} from "@/components/project/realistic-building-elevation";
import { FinishedBuilding3D } from "@/components/project/finished-building-3d";
import { GuardrailSandbox } from "@/components/landing/guardrail-sandbox";

const PREVIEW_FLOORS: ElevationFloorItem[] = [
  {
    floor_id: "FLR-ROOF",
    floor_number: 7,
    is_roof: true,
    short_label: "Roof",
    name: "Roof & Cooling Plant",
    status: "REMAINING",
    plain_status: "Remaining",
    pct_complete: 15,
    product_count: 1,
    delay_count: 0,
    has_delay: false,
  },
  {
    floor_id: "FLR-06",
    floor_number: 6,
    is_roof: false,
    short_label: "Floor 6",
    name: "Floor 6 · Chiller Plant",
    status: "REMAINING",
    plain_status: "Remaining",
    pct_complete: 0,
    product_count: 2,
    delay_count: 0,
    has_delay: false,
  },
  {
    floor_id: "FLR-05",
    floor_number: 5,
    is_roof: false,
    short_label: "Floor 5",
    name: "Floor 5 · Generator Deck",
    status: "REMAINING",
    plain_status: "Remaining",
    pct_complete: 5,
    product_count: 3,
    delay_count: 1,
    has_delay: true,
  },
  {
    floor_id: "FLR-04",
    floor_number: 4,
    is_roof: false,
    short_label: "Floor 4",
    name: "Floor 4 · Data Hall B",
    status: "REMAINING",
    plain_status: "Remaining",
    pct_complete: 10,
    product_count: 4,
    delay_count: 3,
    has_delay: true,
  },
  {
    floor_id: "FLR-03",
    floor_number: 3,
    is_roof: false,
    short_label: "Floor 3",
    name: "Floor 3 · Power Room",
    status: "IN_PROGRESS",
    plain_status: "In progress",
    pct_complete: 55,
    product_count: 4,
    delay_count: 4,
    has_delay: true,
  },
  {
    floor_id: "FLR-02",
    floor_number: 2,
    is_roof: false,
    short_label: "Floor 2",
    name: "Floor 2 · Data Hall A",
    status: "BUILT",
    plain_status: "Built",
    pct_complete: 100,
    product_count: 3,
    delay_count: 0,
    has_delay: false,
  },
  {
    floor_id: "FLR-01",
    floor_number: 1,
    is_roof: false,
    short_label: "Floor 1",
    name: "Floor 1 · Lobby & Vault",
    status: "BUILT",
    plain_status: "Built",
    pct_complete: 100,
    product_count: 3,
    delay_count: 0,
    has_delay: false,
  },
];

export function ReportShowcase() {
  const [hoveredFloorNum, setHoveredFloorNum] = useState<number | null>(3);
  const [hoveredFloorLabel, setHoveredFloorLabel] = useState<string | null>("Floor 3");

  return (
    <section className="border-t border-sand bg-beige py-20 lg:py-24">
      <div className="mx-auto max-w-site px-4 sm:px-6 space-y-16">
        {/* Part 1: Realistic Elevation + 3D Finished Building Interactive Preview */}
        <motion.div
          initial={{ opacity: 0, y: 22 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true, amount: 0.15 }}
          transition={{ duration: 0.4 }}
        >
          <div className="flex flex-col justify-between gap-6 md:flex-row md:items-end">
            <SectionHeading
              eyebrow="Live project view"
              title="See every floor, realistic structure, and 3D vision beside your chat"
              description="Hover any level on the architectural elevation to highlight that story on the 3D completed model, or open the workspace to inspect every product and delay."
            />
            <Link href="/chat?new=1" className="btn-secondary shrink-0 self-start md:self-auto">
              <Layers className="h-4 w-4 text-gold-ink" />
              <span>Explore interactive view</span>
              <ArrowRight className="h-4 w-4" />
            </Link>
          </div>

          <div className="mt-10 grid gap-6 lg:grid-cols-12 rounded-card border border-sand bg-white p-6 sm:p-8 shadow-card">
            {/* Realistic Elevation Left */}
            <div className="lg:col-span-7 flex flex-col justify-between rounded-control border border-sand bg-paper p-4 sm:p-5">
              <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
                <div>
                  <p className="text-xs font-semibold text-navy">
                    Project Alpha · Realistic building elevation
                  </p>
                  <p className="mt-0.5 text-xs text-ink-muted">
                    2 of 6 floors built · Floor 3 in progress
                  </p>
                </div>
                <span className="rounded-full border border-sand bg-white px-2.5 py-0.5 text-[11px] font-medium text-navy">
                  Hover a floor
                </span>
              </div>

              <RealisticBuildingElevation
                floors={PREVIEW_FLOORS}
                hoveredFloorNumber={hoveredFloorNum}
                onHoverFloor={(num, label) => {
                  setHoveredFloorNum(num);
                  setHoveredFloorLabel(label);
                }}
              />
            </div>

            {/* Right: 3D Moving Finished Building + Summary Tiles */}
            <div className="lg:col-span-5 flex flex-col justify-between space-y-4">
              <FinishedBuilding3D
                activeFloorNumber={hoveredFloorNum}
                activeFloorLabel={hoveredFloorLabel}
                compact
              />

              <div className="grid grid-cols-2 gap-3">
                <div className="rounded-control border border-sand bg-paper p-3.5">
                  <p className="text-[11px] text-ink-muted">Overall completion</p>
                  <p className="mt-0.5 font-heading text-xl font-bold text-navy">14.9%</p>
                </div>
                <div className="rounded-control border border-sand bg-paper p-3.5">
                  <p className="text-[11px] text-ink-muted">Budget used</p>
                  <p className="mt-0.5 font-heading text-xl font-bold text-navy">₹24.66 Cr</p>
                </div>
              </div>
            </div>
          </div>
        </motion.div>

        {/* Part 2: Interactive Zero-Mistake Guardrail Sandbox (unique to landing page) */}
        <GuardrailSandbox />
      </div>
    </section>
  );
}
