"use client";

import React from "react";

export interface ElevationFloorItem {
  floor_id: string;
  floor_number: number;
  is_roof?: boolean;
  short_label: string;
  name: string;
  status: "BUILT" | "IN_PROGRESS" | "REMAINING";
  plain_status: string;
  pct_complete: number;
  product_count: number;
  delay_count: number;
  has_delay: boolean;
}

const ELEVATION_METERS: Record<number, string> = {
  1: "+0.0m",
  2: "+4.5m",
  3: "+9.0m",
  4: "+13.5m",
  5: "+18.0m",
  6: "+22.5m",
  7: "+27.0m",
};

export function RealisticBuildingElevation({
  floors,
  highlightedFloorId = null,
  hoveredFloorNumber = null,
  onHoverFloor,
  onClickFloor,
}: {
  floors: ElevationFloorItem[];
  highlightedFloorId?: string | null;
  hoveredFloorNumber?: number | null;
  onHoverFloor?: (floorNumber: number | null, label: string | null) => void;
  onClickFloor?: (floorId: string) => void;
}) {
  // Ordered Roof (7) -> Floor 6 -> ... -> Floor 1
  const ordered = [...floors].sort((a, b) => b.floor_number - a.floor_number);
  const bldgX = 96;
  const bldgW = 296;
  const storyH = 44;
  const storyGap = 4;
  const topOffset = 46;
  const groundY = topOffset + ordered.length * (storyH + storyGap) + 4;

  return (
    <svg
      viewBox={`0 0 536 ${groundY + 34}`}
      className="w-full h-auto select-none"
      role="img"
      aria-label="Realistic interactive architectural cross-section of Project Alpha showing built, in-progress, and remaining building floors"
    >
      <defs>
        {/* Architectural navy curtain-wall glazing gradient for built floors */}
        <linearGradient id="builtGlassGrad" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stopColor="#1B3556" />
          <stop offset="52%" stopColor="#12263F" />
          <stop offset="100%" stopColor="#0B1A2E" />
        </linearGradient>

        {/* Subtle warm daylight glass reflection */}
        <linearGradient id="glassReflectGrad" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stopColor="#FFFFFF" stopOpacity="0.16" />
          <stop offset="45%" stopColor="#FFFFFF" stopOpacity="0.03" />
          <stop offset="100%" stopColor="#C9A24B" stopOpacity="0.06" />
        </linearGradient>

        {/* Warm ground-floor lobby interior illumination */}
        <linearGradient id="lobbyWarmGrad" x1="0%" y1="100%" x2="0%" y2="0%">
          <stop offset="0%" stopColor="#E6B85C" stopOpacity="0.34" />
          <stop offset="100%" stopColor="#12263F" stopOpacity="0.08" />
        </linearGradient>

        {/* In-progress structural steel bay shading */}
        <linearGradient id="inProgressFillGrad" x1="0%" y1="0%" x2="100%" y2="0%">
          <stop offset="0%" stopColor="#FDF3DC" />
          <stop offset="100%" stopColor="#F8E7C0" />
        </linearGradient>

        {/* Subtle diagonal steel scaffolding hatch for active floor */}
        <pattern
          id="steelScaffoldHatch"
          width="14"
          height="14"
          patternUnits="userSpaceOnUse"
        >
          <path
            d="M0 14 L14 0 M0 0 L14 14"
            stroke="#C9A24B"
            strokeOpacity="0.34"
            strokeWidth="0.9"
          />
        </pattern>

        {/* Sub-grade earth foundation cross-hatch */}
        <pattern
          id="earthHatch"
          width="10"
          height="10"
          patternUnits="userSpaceOnUse"
          patternTransform="rotate(45)"
        >
          <line x1="0" y1="0" x2="0" y2="10" stroke="#C8B99D" strokeWidth="1.2" />
        </pattern>
      </defs>

      {/* Architectural Left Tower Crane (Mast + Jib + Hoist Cable) */}
      <g aria-hidden="true">
        {/* Mast base concrete pad */}
        <rect x="26" y={groundY - 5} width="26" height="5" rx="1" fill="#8E99A8" />
        {/* Vertical lattice mast */}
        <line x1="34" y1="14" x2="34" y2={groundY - 5} stroke="#9E8245" strokeWidth="1.6" />
        <line x1="44" y1="14" x2="44" y2={groundY - 5} stroke="#9E8245" strokeWidth="1.6" />
        {Array.from({ length: 18 }).map((_, i) => {
          const cy = 22 + i * 19;
          if (cy + 16 > groundY - 6) return null;
          return (
            <path
              key={i}
              d={`M34 ${cy} L44 ${cy + 10} M44 ${cy} L34 ${cy + 10}`}
              stroke="#C9A24B"
              strokeOpacity="0.7"
              strokeWidth="0.9"
            />
          );
        })}
        {/* Crane apex & horizontal jib boom */}
        <path d="M39 5 L12 18 L244 18 L39 5 Z" fill="none" stroke="#9E8245" strokeWidth="1.2" />
        <line x1="10" y1="21" x2="246" y2="21" stroke="#C9A24B" strokeWidth="1.6" />
        {/* Counterweight block */}
        <rect x="11" y="16" width="11" height="8" rx="1" fill="#12263F" fillOpacity="0.72" />
        {/* Operator cab */}
        <rect x="44" y="21" width="10" height="8" rx="1" fill="#12263F" fillOpacity="0.82" />
        {/* Hoist trolley & subtle bobbing hook */}
        <g className="crane-hoist-bob">
          <rect x="214" y="21" width="10" height="4" rx="1" fill="#12263F" />
          <line
            x1="219"
            y1="25"
            x2="219"
            y2="42"
            stroke="#5B6675"
            strokeWidth="1"
            strokeDasharray="2 1.5"
          />
          <path
            d="M216 42 H222 L219 46 Z"
            fill="#C9A24B"
            stroke="#12263F"
            strokeWidth="0.6"
          />
        </g>
      </g>

      {/* Architectural Concrete Foundation, Plinth & Sub-Grade Earth */}
      <g aria-hidden="true">
        {/* Concrete raft foundation slab */}
        <rect
          x={bldgX - 10}
          y={groundY}
          width={bldgW + 20}
          height="9"
          rx="1.5"
          fill="#263B54"
        />
        <rect
          x={bldgX - 10}
          y={groundY}
          width={bldgW + 20}
          height="2.5"
          fill="#C9A24B"
          fillOpacity="0.55"
        />
        {/* Ground datum line extending across site */}
        <line
          x1="14"
          y1={groundY + 9}
          x2="416"
          y2={groundY + 9}
          stroke="#12263F"
          strokeWidth="1.6"
        />
        {/* Sub-grade earth hatch strip */}
        <rect
          x="22"
          y={groundY + 10}
          width="386"
          height="11"
          fill="url(#earthHatch)"
          opacity="0.55"
        />
        <text
          x="420"
          y={groundY + 14}
          fill="#6C7787"
          fontSize="9.5"
          fontFamily="IBM Plex Mono, monospace"
        >
          GRADE 0.0m
        </text>
      </g>

      {/* Story-by-Story Realistic Architectural Elevation */}
      {ordered.map((fl, idx) => {
        const y = topOffset + idx * (storyH + storyGap);
        const isBuilt = fl.status === "BUILT";
        const isInProgress = fl.status === "IN_PROGRESS";
        const isRoof = Boolean(fl.is_roof) || fl.floor_number >= 7;
        const isHighlighted =
          (highlightedFloorId &&
            highlightedFloorId.toUpperCase() === fl.floor_id.toUpperCase()) ||
          hoveredFloorNumber === fl.floor_number;

        const pctClamped = Math.max(0, Math.min(100, fl.pct_complete));
        const fillWidth = Math.round((bldgW - 8) * (pctClamped / 100));
        const elevLabel = ELEVATION_METERS[fl.floor_number] || "";

        return (
          <g
            key={fl.floor_id}
            role="button"
            tabIndex={0}
            data-testid={`floor-bar-${fl.floor_id}`}
            aria-label={`${fl.name}, ${fl.plain_status}, ${Math.round(fl.pct_complete)} percent complete. Click to inspect.`}
            onClick={() => onClickFloor?.(fl.floor_id)}
            onMouseEnter={() => onHoverFloor?.(fl.floor_number, fl.short_label)}
            onMouseLeave={() => onHoverFloor?.(null, null)}
            onFocus={() => onHoverFloor?.(fl.floor_number, fl.short_label)}
            onBlur={() => onHoverFloor?.(null, null)}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                onClickFloor?.(fl.floor_id);
              }
            }}
            className="cursor-pointer focus:outline-none group"
          >
            {/* Left Elevation Datum Marker (EL +4.5m, etc.) */}
            <text
              x={bldgX - 10}
              y={y + storyH / 2 + 3}
              textAnchor="end"
              fill={isHighlighted ? "#12263F" : "#7A8493"}
              fontSize="9"
              fontWeight={isHighlighted ? "700" : "500"}
              fontFamily="IBM Plex Mono, monospace"
            >
              {elevLabel}
            </text>
            <line
              x1={bldgX - 7}
              y1={y + storyH / 2}
              x2={bldgX - 2}
              y2={y + storyH / 2}
              stroke={isHighlighted ? "#C9A24B" : "#C9BEAA"}
              strokeWidth="1"
            />

            {/* Subtle Hover / Active Gold Highlight Halo */}
            {isHighlighted && (
              <rect
                x={bldgX - 4}
                y={y - 3}
                width={bldgW + 8}
                height={storyH + 6}
                rx="5"
                fill="rgba(201, 162, 75, 0.08)"
                stroke="#C9A24B"
                strokeWidth="2"
              />
            )}

            {/* === ROOFTOP MECHANICAL CHILLER LEVEL === */}
            {isRoof ? (
              <g>
                {/* Parapet wall & brushed gold cornice coping */}
                <rect
                  x={bldgX - 3}
                  y={y + storyH - 6}
                  width={bldgW + 6}
                  height="6"
                  rx="1"
                  fill="#EDE5D5"
                  stroke="#B8AA92"
                  strokeWidth="1"
                />
                <line
                  x1={bldgX - 4}
                  y1={y + storyH - 6}
                  x2={bldgX + bldgW + 4}
                  y2={y + storyH - 6}
                  stroke="#C9A24B"
                  strokeWidth="1.6"
                />
                {/* Left rooftop acoustic louver screen & chiller bay */}
                <rect
                  x={bldgX + 12}
                  y={y + 7}
                  width="126"
                  height={storyH - 13}
                  rx="2"
                  fill={isBuilt ? "url(#builtGlassGrad)" : isInProgress ? "url(#inProgressFillGrad)" : "#FAF8F3"}
                  stroke={isBuilt ? "#0C1B2E" : isInProgress ? "#C9A24B" : "#94A1B2"}
                  strokeWidth="1.2"
                  strokeDasharray={isBuilt || isInProgress ? undefined : "4 2.5"}
                />
                {/* Chiller louver slats */}
                {[14, 19, 24, 29].map((ly) => (
                  <line
                    key={ly}
                    x1={bldgX + 20}
                    y1={y + ly}
                    x2={bldgX + 130}
                    y2={y + ly}
                    stroke={isBuilt ? "#C9A24B" : "#C8BEAA"}
                    strokeOpacity={isBuilt ? "0.55" : "1"}
                    strokeWidth="0.9"
                  />
                ))}
                {/* Right rooftop cooling unit block */}
                <rect
                  x={bldgX + 150}
                  y={y + 11}
                  width="134"
                  height={storyH - 17}
                  rx="2"
                  fill={isBuilt ? "url(#builtGlassGrad)" : isInProgress ? "#FDF3DC" : "#F5F1E8"}
                  stroke={isBuilt ? "#0C1B2E" : isInProgress ? "#C9A24B" : "#94A1B2"}
                  strokeWidth="1.2"
                />
                {/* Progress bar strip */}
                <rect
                  x={bldgX + 4}
                  y={y + storyH - 5}
                  width={Math.max(18, fillWidth)}
                  height="3.5"
                  rx="1.5"
                  fill="#C9A24B"
                  style={{ transition: "width 450ms ease" }}
                />
                {/* Crisp rooftop label pill */}
                <rect
                  x={bldgX + 8}
                  y={y + 10}
                  width="74"
                  height="22"
                  rx="4"
                  fill="#FFFFFF"
                  fillOpacity="0.94"
                  stroke="#DFD5C2"
                  strokeWidth="1"
                />
                <text
                  x={bldgX + 18}
                  y={y + 24.5}
                  fill="#12263F"
                  fontSize="11.5"
                  fontWeight="700"
                  fontFamily="Plus Jakarta Sans, sans-serif"
                >
                  {fl.short_label}
                </text>
                <text
                  x={bldgX + 148}
                  y={y + 25}
                  fill={isBuilt ? "#E8DEC9" : "#5B6675"}
                  fontSize="10"
                  fontWeight="500"
                  fontFamily="DM Sans, sans-serif"
                >
                  Chiller plant · {fl.product_count} {fl.product_count === 1 ? "item" : "items"}
                </text>
                <text
                  x={bldgX + bldgW - 12}
                  y={y + 25}
                  textAnchor="end"
                  fill={isBuilt ? "#E7C97B" : "#12263F"}
                  fontSize="11"
                  fontWeight="700"
                  fontFamily="IBM Plex Mono, monospace"
                >
                  {Math.round(fl.pct_complete)}%
                </text>
              </g>
            ) : isBuilt ? (
              /* === BUILT ARCHITECTURAL GLASS FACADE STORY (Floors 1 & 2) === */
              <g className="transition-opacity duration-150 group-hover:opacity-95">
                {/* Structural outer dark glass wall */}
                <rect
                  x={bldgX}
                  y={y}
                  width={bldgW}
                  height={storyH}
                  rx="2.5"
                  fill="url(#builtGlassGrad)"
                  stroke="#0C1B2E"
                  strokeWidth="1.2"
                />
                {/* Warm interior lobby glow on Floor 1 */}
                {fl.floor_number === 1 && (
                  <rect
                    x={bldgX + 2}
                    y={y + 5}
                    width={bldgW - 4}
                    height={storyH - 9}
                    fill="url(#lobbyWarmGrad)"
                  />
                )}
                {/* Architectural glass reflection sheen */}
                <rect
                  x={bldgX + 1}
                  y={y + 4}
                  width={bldgW - 2}
                  height={storyH - 8}
                  fill="url(#glassReflectGrad)"
                />
                {/* Recessed Architectural Window Bays & Champagne-Gold Vertical Louver Fins */}
                {[0, 1, 2, 3, 4, 5, 6].map((bay) => {
                  const bx = bldgX + 8 + bay * 40.5;
                  const isLouverBay = bay === 0 || bay === 6;
                  return (
                    <g key={bay}>
                      <rect
                        x={bx}
                        y={y + 6}
                        width="35"
                        height={storyH - 12}
                        rx="1"
                        fill={fl.floor_number === 1 && (bay === 2 || bay === 3 || bay === 4) ? "rgba(245, 206, 128, 0.16)" : "rgba(255, 255, 255, 0.04)"}
                        stroke="rgba(255, 255, 255, 0.14)"
                        strokeWidth="0.8"
                      />
                      {/* Champagne-gold architectural louver fins on flanking bays matching the 3D render */}
                      {isLouverBay && (
                        <>
                          <line x1={bx + 8} y1={y + 6} x2={bx + 8} y2={y + storyH - 6} stroke="#C9A24B" strokeOpacity="0.6" strokeWidth="1.2" />
                          <line x1={bx + 17} y1={y + 6} x2={bx + 17} y2={y + storyH - 6} stroke="#C9A24B" strokeOpacity="0.6" strokeWidth="1.2" />
                          <line x1={bx + 26} y1={y + 6} x2={bx + 26} y2={y + storyH - 6} stroke="#C9A24B" strokeOpacity="0.6" strokeWidth="1.2" />
                        </>
                      )}
                    </g>
                  );
                })}
                {/* Precast Limestone Floor Slab Band (top cornice) */}
                <rect
                  x={bldgX - 3}
                  y={y}
                  width={bldgW + 6}
                  height="5"
                  rx="1"
                  fill="#EDE6D8"
                  stroke="#B8AC96"
                  strokeWidth="0.7"
                />
                {/* Crisp readable label badge on left */}
                <rect
                  x={bldgX + 10}
                  y={y + 11}
                  width="68"
                  height="22"
                  rx="4"
                  fill="#0B1A2E"
                  fillOpacity="0.86"
                  stroke="rgba(201,162,75,0.55)"
                  strokeWidth="0.9"
                />
                <text
                  x={bldgX + 20}
                  y={y + 25.5}
                  fill="#FFFFFF"
                  fontSize="11.5"
                  fontWeight="700"
                  fontFamily="Plus Jakarta Sans, sans-serif"
                >
                  {fl.short_label}
                </text>
                {/* Center product count pill */}
                <rect
                  x={bldgX + 112}
                  y={y + 12}
                  width="76"
                  height="20"
                  rx="10"
                  fill="#0B1A2E"
                  fillOpacity="0.72"
                />
                <text
                  x={bldgX + 150}
                  y={y + 25}
                  textAnchor="middle"
                  fill="#E8DEC9"
                  fontSize="10"
                  fontWeight="500"
                  fontFamily="DM Sans, sans-serif"
                >
                  {fl.product_count} {fl.product_count === 1 ? "product" : "products"}
                </text>
                {/* Right 100% completion badge */}
                <rect
                  x={bldgX + bldgW - 56}
                  y={y + 12}
                  width="46"
                  height="20"
                  rx="4"
                  fill="#0B1A2E"
                  fillOpacity="0.85"
                />
                <text
                  x={bldgX + bldgW - 33}
                  y={y + 25.5}
                  textAnchor="middle"
                  fill="#E7C97B"
                  fontSize="11"
                  fontWeight="700"
                  fontFamily="IBM Plex Mono, monospace"
                >
                  {Math.round(fl.pct_complete)}%
                </text>
              </g>
            ) : isInProgress ? (
              /* === ACTIVE IN-PROGRESS CONSTRUCTION FLOOR (Floor 3 — Steel Framing + Partial Glazing) === */
              <g>
                {/* Open steel frame enclosure */}
                <rect
                  x={bldgX}
                  y={y}
                  width={bldgW}
                  height={storyH}
                  rx="2.5"
                  fill="url(#inProgressFillGrad)"
                  stroke="#C9A24B"
                  strokeWidth="1.5"
                />
                {/* Scaffolding cross-bracing across remaining section */}
                <rect
                  x={bldgX + 2}
                  y={y + 5}
                  width={bldgW - 4}
                  height={storyH - 8}
                  fill="url(#steelScaffoldHatch)"
                />
                {/* Completed % structural wall progress fill (e.g. 55%) */}
                <rect
                  x={bldgX + 2}
                  y={y + 5}
                  width={Math.max(10, fillWidth)}
                  height={storyH - 8}
                  fill="#12263F"
                  fillOpacity="0.14"
                  style={{ transition: "width 450ms ease" }}
                />
                {/* Live progress gold vertical frontier line */}
                <line
                  x1={bldgX + 2 + fillWidth}
                  y1={y + 4}
                  x2={bldgX + 2 + fillWidth}
                  y2={y + storyH - 3}
                  stroke="#B88B2E"
                  strokeWidth="2"
                />
                {/* Exposed Structural Steel I-Beam Columns */}
                {[0, 1, 2, 3, 4, 5, 6].map((col) => {
                  const cx = bldgX + 6 + col * 47;
                  return (
                    <rect
                      key={col}
                      x={cx}
                      y={y + 4}
                      width="3.2"
                      height={storyH - 7}
                      fill="#2B425E"
                      fillOpacity="0.72"
                    />
                  );
                })}
                {/* Top concrete formwork deck */}
                <rect
                  x={bldgX - 3}
                  y={y}
                  width={bldgW + 6}
                  height="5"
                  rx="1"
                  fill="#E4C883"
                  stroke="#B88B2E"
                  strokeWidth="0.8"
                />
                {/* Readable white pills over steel truss */}
                <rect
                  x={bldgX + 10}
                  y={y + 11}
                  width="68"
                  height="22"
                  rx="4"
                  fill="#FFFFFF"
                  fillOpacity="0.96"
                  stroke="#C9A24B"
                  strokeWidth="1"
                />
                <text
                  x={bldgX + 20}
                  y={y + 25.5}
                  fill="#12263F"
                  fontSize="11.5"
                  fontWeight="700"
                  fontFamily="Plus Jakarta Sans, sans-serif"
                >
                  {fl.short_label}
                </text>
                <rect
                  x={bldgX + 112}
                  y={y + 12}
                  width="76"
                  height="20"
                  rx="10"
                  fill="#FFFFFF"
                  fillOpacity="0.92"
                />
                <text
                  x={bldgX + 150}
                  y={y + 25}
                  textAnchor="middle"
                  fill="#12263F"
                  fontSize="10"
                  fontWeight="600"
                  fontFamily="DM Sans, sans-serif"
                >
                  {fl.product_count} {fl.product_count === 1 ? "product" : "products"}
                </text>
                <rect
                  x={bldgX + bldgW - 56}
                  y={y + 12}
                  width="46"
                  height="20"
                  rx="4"
                  fill="#12263F"
                />
                <text
                  x={bldgX + bldgW - 33}
                  y={y + 25.5}
                  textAnchor="middle"
                  fill="#FFFFFF"
                  fontSize="11"
                  fontWeight="700"
                  fontFamily="IBM Plex Mono, monospace"
                >
                  {Math.round(fl.pct_complete)}%
                </text>
              </g>
            ) : (
              /* === REMAINING UPPER BLUEPRINT STRUCTURAL FLOORS (Floors 4–6) === */
              <g className="transition-opacity duration-150 group-hover:opacity-95">
                <rect
                  x={bldgX}
                  y={y}
                  width={bldgW}
                  height={storyH}
                  rx="2.5"
                  fill="#FBF9F4"
                  stroke="#A4AFBE"
                  strokeWidth="1.2"
                  strokeDasharray="6 3"
                />
                {/* Structural blueprint steel column grid lines */}
                {[1, 2, 3, 4, 5].map((col) => {
                  const cx = bldgX + col * (bldgW / 6);
                  return (
                    <line
                      key={col}
                      x1={cx}
                      y1={y + 4}
                      x2={cx}
                      y2={y + storyH - 4}
                      stroke="#CBD3DE"
                      strokeWidth="1"
                      strokeDasharray="3 3"
                    />
                  );
                })}
                {/* Top planned concrete slab outline */}
                <rect
                  x={bldgX - 2}
                  y={y}
                  width={bldgW + 4}
                  height="4"
                  rx="1"
                  fill="#EFE9DC"
                  stroke="#C4BAA7"
                  strokeWidth="0.7"
                />
                {/* Subtle proportional progress fill strip along bottom of slab */}
                {fillWidth > 0 && (
                  <rect
                    x={bldgX + 4}
                    y={y + storyH - 5}
                    width={Math.max(10, fillWidth)}
                    height="3.5"
                    rx="1.5"
                    fill="#C9A24B"
                  />
                )}
                <text
                  x={bldgX + 16}
                  y={y + 26}
                  fill="#12263F"
                  fontSize="11.5"
                  fontWeight="700"
                  fontFamily="Plus Jakarta Sans, sans-serif"
                >
                  {fl.short_label}
                </text>
                <text
                  x={bldgX + 150}
                  y={y + 26}
                  textAnchor="middle"
                  fill="#5B6675"
                  fontSize="10.5"
                  fontFamily="DM Sans, sans-serif"
                >
                  {fl.product_count} {fl.product_count === 1 ? "product" : "products"}
                </text>
                <text
                  x={bldgX + bldgW - 14}
                  y={y + 26}
                  textAnchor="end"
                  fill="#12263F"
                  fontSize="11"
                  fontWeight="600"
                  fontFamily="IBM Plex Mono, monospace"
                >
                  {Math.round(fl.pct_complete)}%
                </text>
              </g>
            )}

            {/* Right-Side Clean Architectural Status & Delay Callout */}
            <g>
              <line
                x1={bldgX + bldgW + 4}
                y1={y + storyH / 2}
                x2={bldgX + bldgW + 14}
                y2={y + storyH / 2}
                stroke={isHighlighted ? "#C9A24B" : "#D4C6AE"}
                strokeWidth="1"
              />
              <text
                x={bldgX + bldgW + 20}
                y={y + 19}
                fill="#12263F"
                fontSize="11.5"
                fontWeight="700"
                fontFamily="DM Sans, sans-serif"
              >
                {fl.plain_status}
              </text>
              <text
                x={bldgX + bldgW + 20}
                y={y + 34}
                fill={fl.has_delay ? "#B4402F" : "#4E6A58"}
                fontSize="10.5"
                fontWeight={fl.has_delay ? "600" : "500"}
                fontFamily="DM Sans, sans-serif"
              >
                {fl.has_delay
                  ? `${fl.delay_count} ${fl.delay_count === 1 ? "delay" : "delays"}`
                  : "On track"}
              </text>
            </g>
          </g>
        );
      })}
    </svg>
  );
}
