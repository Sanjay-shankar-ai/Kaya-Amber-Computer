"use client";

import React, { useEffect, useRef, useState } from "react";
import { motion, useMotionValue, useSpring, useTransform } from "framer-motion";
import { Box, Eye, Pause, Play, Rotate3d } from "lucide-react";
import { cn } from "@/lib/utils";

/** Map floor_number (1..6, 7=Roof) to vertical % along the tight-cropped 3D studio image */
const FLOOR_Y_PCT: Record<number, number> = {
  7: 16, // Rooftop chiller plant
  6: 35, // Floor 6
  5: 44, // Floor 5
  4: 53, // Floor 4
  3: 62, // Floor 3
  2: 71, // Floor 2
  1: 81, // Floor 1 lobby
};

interface Pt2D {
  px: number;
  py: number;
  depth: number;
}

/**
 * Bilinear interpolation across a 3D projected quad (p00=bottom-left, p10=bottom-right, p11=top-right, p01=top-left)
 * so curtain-wall glass mullions, gold louvers, and illuminated Floor 1 windows wrap authentically in 3D perspective.
 */
function quadPoint(
  p00: Pt2D,
  p10: Pt2D,
  p11: Pt2D,
  p01: Pt2D,
  u: number,
  v: number
): { px: number; py: number } {
  const bx = p00.px + (p10.px - p00.px) * u;
  const by = p00.py + (p10.py - p00.py) * u;
  const tx = p01.px + (p11.px - p01.px) * u;
  const ty = p01.py + (p11.py - p01.py) * u;
  return {
    px: bx + (tx - bx) * v,
    py: by + (ty - by) * v,
  };
}

/** Interactive real-time 360-degree rotating 3D architectural building model (with backface culling & facade details) */
function InteractiveOrbit3DCanvas({
  activeFloorNumber,
  paused,
}: {
  activeFloorNumber: number | null;
  paused: boolean;
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const angleYRef = useRef(0.68);
  const pitchRef = useRef(0.42);
  const fanSpinRef = useRef(0);
  const draggingRef = useRef(false);
  const lastPtrRef = useRef({ x: 0, y: 0 });

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const prefersReduced =
      typeof window !== "undefined" &&
      (window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches ?? false);

    let rafId = 0;

    // Right-handed projection looking slightly DOWN at building (+Y up, +Z toward viewer)
    const project = (
      x: number,
      y: number,
      z: number,
      rotY: number,
      pitch: number,
      w: number,
      h: number,
      fov: number,
      camDist: number
    ): Pt2D => {
      const cosY = Math.cos(rotY);
      const sinY = Math.sin(rotY);
      const x1 = x * cosY - z * sinY;
      const z1 = x * sinY + z * cosY;

      const cosP = Math.cos(pitch);
      const sinP = Math.sin(pitch);
      const yView = y * cosP - z1 * sinP;
      const zView = y * sinP + z1 * cosP;

      const dist = Math.max(90, camDist - zView);
      const scale = fov / dist;
      return {
        px: w * 0.5 + x1 * scale,
        py: h * 0.555 - yView * scale,
        depth: dist,
      };
    };

    const fillPoly = (
      pts: { px: number; py: number }[],
      fill: string,
      stroke?: string,
      lw = 1
    ) => {
      ctx.beginPath();
      ctx.moveTo(pts[0].px, pts[0].py);
      for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i].px, pts[i].py);
      ctx.closePath();
      ctx.fillStyle = fill;
      ctx.fill();
      if (stroke) {
        ctx.strokeStyle = stroke;
        ctx.lineWidth = lw;
        ctx.stroke();
      }
    };

    const drawLine = (a: { px: number; py: number }, b: { px: number; py: number }, color: string, lw = 1) => {
      ctx.beginPath();
      ctx.moveTo(a.px, a.py);
      ctx.lineTo(b.px, b.py);
      ctx.strokeStyle = color;
      ctx.lineWidth = lw;
      ctx.stroke();
    };

    /**
     * Draw an opaque 3D axis-aligned box with true 2D screen-space backface culling.
     * Optional `onDrawWallDetail` renders windows, gold louvers, and lobby glow cleanly on visible vertical walls.
     */
    const drawSolidBox = (
      x0: number,
      x1: number,
      y0: number,
      y1: number,
      z0: number,
      z1: number,
      rotY: number,
      pitch: number,
      w: number,
      h: number,
      fov: number,
      camDist: number,
      colors: {
        top: string;
        wallSun: string;
        wallShade: string;
        stroke: string;
      },
      lw = 0.9,
      onDrawWallDetail?: (
        faceIdx: number,
        p00: Pt2D,
        p10: Pt2D,
        p11: Pt2D,
        p01: Pt2D,
        isSunlit: boolean
      ) => void
    ) => {
      const p = (x: number, y: number, z: number) =>
        project(x, y, z, rotY, pitch, w, h, fov, camDist);

      // 8 corners
      const v000 = p(x0, y0, z0);
      const v100 = p(x1, y0, z0);
      const v101 = p(x1, y0, z1);
      const v001 = p(x0, y0, z1);
      const v010 = p(x0, y1, z0);
      const v110 = p(x1, y1, z0);
      const v111 = p(x1, y1, z1);
      const v011 = p(x0, y1, z1);

      // Quads ordered CCW when viewed from OUTSIDE so screen signed area < 0 <=> facing camera
      const defs = [
        // Vertical walls (p00=bottom-left, p10=bottom-right, p11=top-right, p01=top-left)
        { pts: [v001, v101, v111, v011], nx: 0, nz: 1, isTop: false, idx: 0 }, // +Z Front
        { pts: [v101, v100, v110, v111], nx: 1, nz: 0, isTop: false, idx: 1 }, // +X Right
        { pts: [v100, v000, v010, v110], nx: 0, nz: -1, isTop: false, idx: 2 }, // -Z Back
        { pts: [v000, v001, v011, v010], nx: -1, nz: 0, isTop: false, idx: 3 }, // -X Left
        // Top cap
        { pts: [v011, v111, v110, v010], nx: 0, nz: 0, isTop: true, idx: 4 }, // +Y Top
      ];

      const visible: Array<typeof defs[number] & { avgDist: number; isSunlit: boolean }> = [];
      const cosY = Math.cos(rotY);
      const sinY = Math.sin(rotY);

      for (const d of defs) {
        const [q0, q1, q2] = d.pts;
        const cross2d =
          (q1.px - q0.px) * (q2.py - q0.py) - (q1.py - q0.py) * (q2.px - q0.px);
        if (cross2d >= -0.25) continue; // Backface culled cleanly!

        // View-space X normal to alternate sun-lit (left/front) vs shaded (right/side) walls smoothly during 360° spin
        const viewNx = d.nx * cosY - d.nz * sinY;
        const viewNz = d.nx * sinY + d.nz * cosY;
        const sunDot = -0.62 * viewNx + 0.78 * viewNz;
        const avgDist = d.pts.reduce((s, pt) => s + pt.depth, 0) / 4;
        visible.push({ ...d, avgDist, isSunlit: sunDot > 0.15 });
      }

      visible.sort((a, b) => b.avgDist - a.avgDist);
      for (const f of visible) {
        const fill = f.isTop
          ? colors.top
          : f.isSunlit
          ? colors.wallSun
          : colors.wallShade;
        fillPoly(f.pts, fill, colors.stroke, lw);
        if (!f.isTop && onDrawWallDetail) {
          onDrawWallDetail(f.idx, f.pts[0], f.pts[1], f.pts[2], f.pts[3], f.isSunlit);
        }
      }
    };

    const render = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const rect = canvas.getBoundingClientRect();
      const w = Math.max(260, Math.round(rect.width));
      const h = Math.max(300, Math.round(rect.height));
      if (canvas.width !== w * dpr || canvas.height !== h * dpr) {
        canvas.width = w * dpr;
        canvas.height = h * dpr;
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);

      if (!draggingRef.current && !paused && !prefersReduced) {
        angleYRef.current += 0.0052;
      }
      if (!paused && !prefersReduced) {
        fanSpinRef.current += 0.09;
      }

      const rotY = angleYRef.current;
      const pitch = pitchRef.current;

      // Dynamic scale so entire 6-story 360° building + granite plinth fits comfortably while filling ~88% of the card
      const minDim = Math.min(w, h);
      const camDist = 800;
      const fov = minDim * 2.04;

      const halfW = 90;
      const halfD = 78;
      const baseY = -126;
      const storyH = 36;

      // 1. Soft studio contact shadow underneath plinth
      const shCorners = [
        project(-halfW - 22, baseY - 12, -halfD - 22, rotY, pitch, w, h, fov, camDist),
        project(halfW + 28, baseY - 12, -halfD - 22, rotY, pitch, w, h, fov, camDist),
        project(halfW + 28, baseY - 12, halfD + 28, rotY, pitch, w, h, fov, camDist),
        project(-halfW - 22, baseY - 12, halfD + 28, rotY, pitch, w, h, fov, camDist),
      ];
      ctx.save();
      ctx.filter = "blur(10px)";
      fillPoly(shCorners, "rgba(18, 38, 63, 0.14)");
      ctx.restore();

      // 2. Dark Granite Site Plaza Base Slab + Green Courtyard Border
      drawSolidBox(
        -halfW - 22,
        halfW + 22,
        baseY - 10,
        baseY,
        -halfD - 22,
        halfD + 22,
        rotY,
        pitch,
        w,
        h,
        fov,
        camDist,
        {
          top: "#2D3745",
          wallSun: "#1F2834",
          wallShade: "#161D27",
          stroke: "rgba(18,38,63,0.45)",
        },
        0.9
      );

      // Green perimeter landscaping strip on top of plaza
      const lawn = [
        project(-halfW - 14, baseY + 0.5, -halfD - 14, rotY, pitch, w, h, fov, camDist),
        project(halfW + 14, baseY + 0.5, -halfD - 14, rotY, pitch, w, h, fov, camDist),
        project(halfW + 14, baseY + 0.5, halfD + 14, rotY, pitch, w, h, fov, camDist),
        project(-halfW - 14, baseY + 0.5, halfD + 14, rotY, pitch, w, h, fov, camDist),
      ];
      fillPoly(lawn, "#4C6B42", "rgba(255,255,255,0.22)", 0.8);

      // Stylized courtyard shrubs around perimeter (only front-side shrubs whose projected depth is closer than building center, drawn before floors so back shrubs never poke through walls!)
      const centerDepth = project(0, baseY + 6, 0, rotY, pitch, w, h, fov, camDist).depth;
      const shrubCoords = [
        [-halfW - 11, -halfD - 11],
        [halfW + 11, -halfD - 11],
        [halfW + 11, halfD + 11],
        [-halfW - 11, halfD + 11],
        [0, halfD + 12],
        [0, -halfD - 12],
        [halfW + 12, 0],
        [-halfW - 12, 0],
      ]
        .map(([tx, tz]) => ({
          pt: project(tx, baseY + 6, tz, rotY, pitch, w, h, fov, camDist),
        }))
        .sort((a, b) => b.pt.depth - a.pt.depth);

      // Draw far shrubs behind building first (before floors)
      for (const s of shrubCoords.filter((item) => item.pt.depth >= centerDepth)) {
        const rad = Math.max(4, fov / (s.pt.depth * 17));
        ctx.beginPath();
        ctx.arc(s.pt.px, s.pt.py, rad, 0, Math.PI * 2);
        ctx.fillStyle = "#4F6F3E";
        ctx.fill();
      }

      // 3. Stack Floors 1 -> 6 bottom-to-top (each story has solid curtain wall + precast limestone cornice slab)
      for (let f = 1; f <= 6; f++) {
        const y0 = baseY + (f - 1) * storyH;
        const yGlassTop = y0 + storyH - 5.5;
        const ySlabTop = y0 + storyH;
        const isActive = activeFloorNumber === f;
        const isLobby = f === 1;

        // Main story facade box
        drawSolidBox(
          -halfW,
          halfW,
          y0,
          yGlassTop,
          -halfD,
          halfD,
          rotY,
          pitch,
          w,
          h,
          fov,
          camDist,
          {
            top: "#1E344F",
            wallSun: isActive
              ? "#B68F3C"
              : isLobby
              ? "#293A4F"
              : "#1E3A5A",
            wallShade: isActive
              ? "#8E6D28"
              : isLobby
              ? "#1A293C"
              : "#11243B",
            stroke: isActive ? "#E6C77A" : "rgba(12, 26, 46, 0.55)",
          },
          isActive ? 1.5 : 0.85,
          (_faceIdx, p00, p10, p11, p01, isSunlit) => {
            // Render architectural bays (6 columns across each side)
            const cols = 6;
            for (let c = 0; c < cols; c++) {
              const u0 = 0.035 + (c / cols) * 0.93;
              const u1 = 0.035 + ((c + 1) / cols) * 0.93 - 0.015;
              const isLouverBay = c === 0 || c === cols - 1;
              const isLobbyDoor = isLobby && (c === 2 || c === 3);

              const panePts = [
                quadPoint(p00, p10, p11, p01, u0, 0.12),
                quadPoint(p00, p10, p11, p01, u1, 0.12),
                quadPoint(p00, p10, p11, p01, u1, 0.92),
                quadPoint(p00, p10, p11, p01, u0, 0.92),
              ];

              const glassColor = isActive
                ? "rgba(255, 240, 198, 0.45)"
                : isLobby
                ? isLobbyDoor
                  ? "rgba(247, 203, 118, 0.72)"
                  : "rgba(232, 185, 102, 0.45)"
                : isSunlit
                ? "rgba(120, 165, 206, 0.24)"
                : "rgba(95, 138, 178, 0.14)";

              fillPoly(
                panePts,
                glassColor,
                isSunlit ? "rgba(255,255,255,0.2)" : "rgba(255,255,255,0.1)",
                0.7
              );

              // Champagne-gold vertical louver fins on the outer bays (matching the studio 3D render!)
              if (isLouverBay && !isLobby) {
                for (let fin = 1; fin <= 3; fin++) {
                  const uf = u0 + ((u1 - u0) * fin) / 4;
                  drawLine(
                    quadPoint(p00, p10, p11, p01, uf, 0.05),
                    quadPoint(p00, p10, p11, p01, uf, 0.98),
                    isSunlit ? "rgba(209, 173, 95, 0.85)" : "rgba(176, 142, 70, 0.75)",
                    1.25
                  );
                }
              }
            }
          }
        );

        // Precast warm limestone floor slab band (overhangs slightly by 3.5px just like real render!)
        drawSolidBox(
          -halfW - 3.5,
          halfW + 3.5,
          yGlassTop,
          ySlabTop,
          -halfD - 3.5,
          halfD + 3.5,
          rotY,
          pitch,
          w,
          h,
          fov,
          camDist,
          {
            top: isActive ? "#F9EAC7" : "#F3EDE1",
            wallSun: isActive ? "#E6C77A" : "#EBE3D3",
            wallShade: isActive ? "#C9A24B" : "#D4C9B6",
            stroke: "rgba(18, 38, 63, 0.28)",
          },
          0.7
        );
      }

      // 4. Rooftop Parapet Crown + Gravel Roof Deck (Floor 7 base)
      const roofBaseY = baseY + 6 * storyH;
      const roofActive = activeFloorNumber === 7;
      drawSolidBox(
        -halfW - 4,
        halfW + 4,
        roofBaseY,
        roofBaseY + 7,
        -halfD - 4,
        halfD + 4,
        rotY,
        pitch,
        w,
        h,
        fov,
        camDist,
        {
          top: "#7E858E", // Realistic rooftop ballast gravel pad
          wallSun: roofActive ? "#DFBC6A" : "#E6DEC9",
          wallShade: roofActive ? "#B9933B" : "#C9BEA8",
          stroke: roofActive ? "#C9A24B" : "rgba(18, 38, 63, 0.35)",
        },
        1.0
      );

      // 5. Rooftop Mechanical Cooling Penthouse & Acoustic Chiller Enclosures (sorted back-to-front by center depth)
      const chillers = [
        {
          x0: -60,
          x1: -6,
          y0: roofBaseY + 7,
          y1: roofBaseY + 31,
          z0: -46,
          z1: 42,
          isFanBank: false,
        },
        {
          x0: 8,
          x1: 60,
          y0: roofBaseY + 7,
          y1: roofBaseY + 26,
          z0: -44,
          z1: 40,
          isFanBank: true,
        },
      ].map((c) => {
        const mid = project(
          (c.x0 + c.x1) * 0.5,
          c.y0,
          (c.z0 + c.z1) * 0.5,
          rotY,
          pitch,
          w,
          h,
          fov,
          camDist
        );
        return { ...c, depth: mid.depth };
      });
      chillers.sort((a, b) => b.depth - a.depth);

      for (const ch of chillers) {
        drawSolidBox(
          ch.x0,
          ch.x1,
          ch.y0,
          ch.y1,
          ch.z0,
          ch.z1,
          rotY,
          pitch,
          w,
          h,
          fov,
          camDist,
          {
            top: roofActive ? "#F5E2B2" : "#F8F7F4",
            wallSun: roofActive ? "#E6C77A" : "#ECEAE4",
            wallShade: roofActive ? "#C9A24B" : "#D4D0C7",
            stroke: roofActive ? "#B88C2D" : "rgba(18, 38, 63, 0.32)",
          },
          0.9,
          (_fIdx, p00, p10, p11, p01, isSunlit) => {
            // Horizontal acoustic louver slats on rooftop enclosure walls
            for (let s = 1; s <= 4; s++) {
              const vs = s / 5;
              drawLine(
                quadPoint(p00, p10, p11, p01, 0.04, vs),
                quadPoint(p00, p10, p11, p01, 0.96, vs),
                isSunlit ? "rgba(18,38,63,0.18)" : "rgba(18,38,63,0.24)",
                0.75
              );
            }
          }
        );

        // Spinning chiller exhaust fans on top of the right chiller bank
        if (ch.isFanBank) {
          for (const fz of [-24, 0, 24]) {
            const fc = project(34, ch.y1 + 0.6, fz, rotY, pitch, w, h, fov, camDist);
            const r = Math.max(4, fov / (fc.depth * 13.5));
            ctx.beginPath();
            ctx.ellipse(fc.px, fc.py, r * 1.15, r * 0.58, 0, 0, Math.PI * 2);
            ctx.fillStyle = "#1F2E42";
            ctx.fill();
            ctx.strokeStyle = "#B9C2CD";
            ctx.lineWidth = 0.8;
            ctx.stroke();

            // Animated spinning blade cross
            const a = fanSpinRef.current + fz * 0.1;
            const bx = Math.cos(a) * r;
            const by = Math.sin(a) * r * 0.48;
            drawLine(
              { px: fc.px - bx, py: fc.py - by },
              { px: fc.px + bx, py: fc.py + by },
              "#E8DEC9",
              1.1
            );
          }
        }
      }

      // 6. Front-facing courtyard greenery shrubs (sorted in front of building perimeter)
      for (const s of shrubCoords.filter((item) => item.pt.depth < centerDepth)) {
        const rad = Math.max(4.5, fov / (s.pt.depth * 16.5));
        ctx.beginPath();
        ctx.arc(s.pt.px, s.pt.py, rad, 0, Math.PI * 2);
        ctx.fillStyle = "#5B7B49";
        ctx.fill();
        ctx.beginPath();
        ctx.arc(s.pt.px - rad * 0.25, s.pt.py - rad * 0.25, rad * 0.55, 0, Math.PI * 2);
        ctx.fillStyle = "#76985F";
        ctx.fill();
      }

      rafId = window.requestAnimationFrame(render);
    };

    rafId = window.requestAnimationFrame(render);
    return () => window.cancelAnimationFrame(rafId);
  }, [activeFloorNumber, paused]);

  return (
    <canvas
      ref={canvasRef}
      onPointerDown={(e) => {
        draggingRef.current = true;
        lastPtrRef.current = { x: e.clientX, y: e.clientY };
        e.currentTarget.setPointerCapture(e.pointerId);
      }}
      onPointerMove={(e) => {
        if (!draggingRef.current) return;
        const dx = e.clientX - lastPtrRef.current.x;
        const dy = e.clientY - lastPtrRef.current.y;
        lastPtrRef.current = { x: e.clientX, y: e.clientY };
        angleYRef.current += dx * 0.011;
        pitchRef.current = Math.max(0.18, Math.min(0.78, pitchRef.current + dy * 0.006));
      }}
      onPointerUp={(e) => {
        draggingRef.current = false;
        try {
          e.currentTarget.releasePointerCapture(e.pointerId);
        } catch {}
      }}
      aria-label="Interactive 360-degree rotating 3D model of the completed Project Alpha 6-story data center. Drag horizontally to rotate 360 degrees or vertically to tilt."
      className="h-full w-full cursor-grab active:cursor-grabbing select-none touch-none"
    />
  );
}

export function FinishedBuilding3D({
  activeFloorNumber = null,
  activeFloorLabel = null,
  compact = false,
  className,
}: {
  activeFloorNumber?: number | null;
  activeFloorLabel?: string | null;
  compact?: boolean;
  className?: string;
}) {
  const [mode, setMode] = useState<"studio" | "orbit">("studio");
  const [motionPaused, setMotionPaused] = useState(false);
  const [isHovering, setIsHovering] = useState(false);

  const stageRef = useRef<HTMLDivElement | null>(null);
  const mouseX = useMotionValue(0);
  const mouseY = useMotionValue(0);
  const springRotY = useSpring(useTransform(mouseX, [-0.5, 0.5], [-12, 12]), {
    stiffness: 140,
    damping: 18,
  });
  const springRotX = useSpring(useTransform(mouseY, [-0.5, 0.5], [9, -9]), {
    stiffness: 140,
    damping: 18,
  });

  const handleMouseMove = (e: React.MouseEvent<HTMLDivElement>) => {
    const el = stageRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    mouseX.set((e.clientX - rect.left) / rect.width - 0.5);
    mouseY.set((e.clientY - rect.top) / rect.height - 0.5);
  };

  const handleMouseLeave = () => {
    setIsHovering(false);
    mouseX.set(0);
    mouseY.set(0);
  };

  const highlightTopPct =
    activeFloorNumber && FLOOR_Y_PCT[activeFloorNumber]
      ? FLOOR_Y_PCT[activeFloorNumber]
      : null;

  return (
    <div
      className={cn(
        "relative flex h-full flex-col justify-between overflow-hidden rounded-control border border-sand bg-gradient-to-b from-[#FFFFFF] via-[#FEFEFC] to-[#F7F2E7]",
        compact ? "p-3" : "p-4",
        className
      )}
    >
      {/* Top Header Row */}
      <div className="relative z-10 flex items-center justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <span className="inline-block h-2 w-2 rounded-full bg-gold" aria-hidden="true" />
            <p className="font-heading text-xs font-bold tracking-tight text-navy truncate">
              Completed 3D Vision
            </p>
          </div>
          <p className="text-[11px] text-ink-muted truncate">
            {mode === "studio"
              ? "Hover to tilt · 6 floors + rooftop chillers"
              : "Drag to orbit 360° & tilt angle"}
          </p>
        </div>

        {/* Mode & Motion Controls */}
        <div className="flex shrink-0 items-center gap-1">
          <div className="inline-flex rounded-full border border-sand bg-paper p-0.5 text-[10px]">
            <button
              type="button"
              onClick={() => setMode("studio")}
              className={cn(
                "inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-medium transition-colors cursor-pointer",
                mode === "studio" ? "bg-navy text-white" : "text-ink-muted hover:text-navy"
              )}
              title="Photorealistic 3D moving architectural render"
            >
              <Eye className="h-2.5 w-2.5" />
              <span>3D Render</span>
            </button>
            <button
              type="button"
              onClick={() => setMode("orbit")}
              className={cn(
                "inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-medium transition-colors cursor-pointer",
                mode === "orbit" ? "bg-navy text-white" : "text-ink-muted hover:text-navy"
              )}
              title="Interactive 360-degree rotatable 3D model"
            >
              <Rotate3d className="h-2.5 w-2.5" />
              <span>360°</span>
            </button>
          </div>

          <button
            type="button"
            onClick={() => setMotionPaused((p) => !p)}
            aria-label={motionPaused ? "Play 3D motion" : "Pause 3D motion"}
            title={motionPaused ? "Resume 3D movement" : "Pause 3D movement"}
            className="flex h-6 w-6 items-center justify-center rounded-full border border-sand bg-white text-ink-muted hover:border-navy/40 hover:text-navy cursor-pointer"
          >
            {motionPaused ? <Play className="h-2.5 w-2.5" /> : <Pause className="h-2.5 w-2.5" />}
          </button>
        </div>
      </div>

      {/* Main 3D Stage — Filled cleanly edge-to-edge without wasted white space */}
      <div
        ref={stageRef}
        onMouseEnter={() => setIsHovering(true)}
        onMouseMove={handleMouseMove}
        onMouseLeave={handleMouseLeave}
        className={cn(
          "relative flex-1 min-h-[340px] sm:min-h-[370px] flex items-center justify-center overflow-hidden rounded-control",
          compact ? "my-1" : "my-2"
        )}
        style={{ perspective: "1200px" }}
      >
        {mode === "studio" ? (
          <motion.div
            style={
              isHovering
                ? {
                    rotateY: springRotY,
                    rotateX: springRotX,
                    transformStyle: "preserve-3d",
                  }
                : undefined
            }
            className={cn(
              "relative flex h-full w-full items-center justify-center",
              !isHovering && !motionPaused && "building-orbit-3d"
            )}
          >
            <div className="relative flex h-full w-full items-center justify-center">
              <img
                src="/images/building-finished-3d.jpg"
                alt="3D architectural rendering of the completed 6-story Project Alpha 24MW Tier III Data Center with glass facade, gold louver fins, and rooftop chiller plant"
                loading="lazy"
                decoding="async"
                className="h-full w-full max-h-[386px] object-contain select-none pointer-events-none mix-blend-multiply"
              />

              {/* Subtle animated daylight specular glass sheen */}
              {!motionPaused && (
                <div
                  aria-hidden="true"
                  className="pointer-events-none absolute inset-0 overflow-hidden"
                >
                  <div className="architectural-sheen h-full w-1/3 bg-gradient-to-r from-transparent via-white/40 to-transparent" />
                </div>
              )}

              {/* Synchronized Floor Elevation Callout Pin when hovering a floor on the left */}
              {highlightTopPct !== null && activeFloorLabel && (
                <motion.div
                  initial={{ opacity: 0, x: -8 }}
                  animate={{ opacity: 1, x: 0 }}
                  transition={{ duration: 0.18 }}
                  style={{ top: `${highlightTopPct}%` }}
                  className="pointer-events-none absolute left-2 right-2 z-20 flex items-center gap-1.5 -translate-y-1/2"
                >
                  <span className="rounded-full border border-gold bg-navy/95 px-2.5 py-0.5 font-mono text-[10px] font-semibold text-white shadow-soft whitespace-nowrap">
                    {activeFloorLabel}
                  </span>
                  <span className="h-[1.5px] flex-1 bg-gradient-to-r from-gold via-gold/75 to-transparent" />
                  <span className="h-2 w-2 rounded-full bg-gold ring-4 ring-gold/25" />
                </motion.div>
              )}
            </div>
          </motion.div>
        ) : (
          <div className="h-full w-full min-h-[340px] sm:min-h-[370px]">
            <InteractiveOrbit3DCanvas
              activeFloorNumber={activeFloorNumber}
              paused={motionPaused}
            />
          </div>
        )}
      </div>

      {/* Bottom Quiet Caption Strip */}
      <div className="relative z-10 flex flex-wrap items-center justify-between gap-2 border-t border-sand/80 pt-2 text-[11px] text-ink-muted">
        <span className="inline-flex items-center gap-1.5 font-medium text-navy">
          <Box className="h-3.5 w-3.5 text-gold-ink" />
          <span>24MW Tier III Finished Facade</span>
        </span>
        <span className="font-mono text-[10px] text-ink-muted">Target · 2027 Handover</span>
      </div>
    </div>
  );
}
