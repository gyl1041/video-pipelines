import React from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import { flat, prog, easings } from "../flat/theme";
import { MotionBg } from "./MotionBg";

type El =
  | { kind: "label"; text: string; x: number; y: number; color?: string }
  | { kind: "num"; text: string; x: number; y: number; color?: string; unit?: string }
  | { kind: "arrow"; x1: number; y1: number; x2: number; y2: number; color?: string }
  | { kind: "bar"; label: string; value: number; max?: number; x: number; y: number; w?: number; color?: string }
  | { kind: "rays"; x: number; y: number; n: number; a0: number; a1: number; len: number; color?: string }
  | { kind: "particles"; x: number; y: number; count: number; spread: number; color?: string };

/** SD 背景图 + Remotion 叠加层（标注/数字/箭头/小条形图） */
export const OverlayScene: React.FC<{
  src: string;
  clip?: string;
  clipFrames?: number;
  clipFps?: number;
  elements?: El[];
  darken?: boolean;
  zoom?: boolean;
}> = ({ src, clip, clipFrames, clipFps, elements = [], darken = true, zoom = true }) => {
  const frame = useCurrentFrame();

  return (
    <AbsoluteFill style={{ background: "#000", overflow: "hidden" }}>
      <MotionBg
        src={src}
        clip={clip}
        clipFrames={clipFrames}
        clipFps={clipFps}
        motion={zoom ? "zoomIn" : "still"}
        base={1.05}
        span={0.07}
      />
      {darken ? (
        <AbsoluteFill
          style={{
            background:
              "linear-gradient(180deg, rgba(0,0,0,0.30) 0%, rgba(0,0,0,0.08) 25%, rgba(0,0,0,0.05) 55%, rgba(0,0,0,0.68) 100%)",
          }}
        />
      ) : null}
      {elements.map((el, i) => {
        const st = 10 + i * 14;
        const ap = easings.out(prog(frame, st, 16));
        if (el.kind === "label") {
          const c = el.color || flat.yellow;
          return (
            <div
              key={i}
              style={{
                position: "absolute",
                left: `${el.x * 100}%`,
                top: `${el.y * 100}%`,
                transform: `translate(-50%,-50%) scale(${0.9 + 0.1 * ap})`,
                opacity: ap,
                display: "flex",
                alignItems: "center",
                gap: 12,
                fontFamily: flat.font,
                whiteSpace: "nowrap",
              }}
            >
              <div style={{ width: 14, height: 14, borderRadius: 7, background: c, boxShadow: `0 0 0 6px ${c}33` }} />
              <div
                style={{
                  fontSize: 34,
                  fontWeight: 800,
                  color: "#fff",
                  background: "rgba(0,0,0,0.55)",
                  border: `2px solid ${c}`,
                  borderRadius: 10,
                  padding: "6px 16px",
                }}
              >
                {el.text}
              </div>
            </div>
          );
        }
        if (el.kind === "num") {
          const c = el.color || flat.green;
          return (
            <div
              key={i}
              style={{
                position: "absolute",
                left: `${el.x * 100}%`,
                top: `${el.y * 100}%`,
                transform: `translate(-50%,-50%)`,
                opacity: ap,
                fontFamily: flat.font,
                textAlign: "center",
              }}
            >
              <div style={{ fontSize: 88, fontWeight: 900, color: c, textShadow: "0 4px 24px rgba(0,0,0,0.6)" }}>
                {el.text}
                {el.unit ? <span style={{ fontSize: 40, marginLeft: 8 }}>{el.unit}</span> : null}
              </div>
            </div>
          );
        }
        if (el.kind === "arrow") {
          const x1 = el.x1 * 1920;
          const y1 = el.y1 * 1080;
          const x2 = el.x2 * 1920;
          const y2 = el.y2 * 1080;
          return (
            <svg key={i} width={1920} height={1080} style={{ position: "absolute", inset: 0 }} opacity={ap}>
              <defs>
                <marker id={`ah${i}`} markerWidth="12" markerHeight="12" refX="8" refY="6" orient="auto">
                  <path d="M0,0 L12,6 L0,12 z" fill={el.color || flat.orange} />
                </marker>
              </defs>
              <line
                x1={x1}
                y1={y1}
                x2={x1 + (x2 - x1) * ap}
                y2={y1 + (y2 - y1) * ap}
                stroke={el.color || flat.orange}
                strokeWidth={8}
                strokeLinecap="round"
                markerEnd={`url(#ah${i})`}
              />
            </svg>
          );
        }
        if (el.kind === "rays") {
          const cx = el.x * 1920;
          const cy = el.y * 1080;
          const c = el.color || flat.blue;
          const lines = Array.from({ length: el.n || 6 }).map((_, k) => {
            const ang = el.a0 + ((el.a1 - el.a0) * k) / Math.max(1, el.n - 1);
            const rad = (ang * Math.PI) / 180;
            const grow = Math.min(1, ap * (0.6 + 0.4 * (k / Math.max(1, el.n))));
            const L = el.len * 1080 * grow;
            return { x2: cx + Math.cos(rad) * L, y2: cy + Math.sin(rad) * L };
          });
          return (
            <svg key={i} width={1920} height={1080} style={{ position: "absolute", inset: 0 }} opacity={ap}>
              {lines.map((l, k) => (
                <line
                  key={k}
                  x1={cx}
                  y1={cy}
                  x2={l.x2}
                  y2={l.y2}
                  stroke={c}
                  strokeWidth={k === 0 ? 10 : 6}
                  strokeLinecap="round"
                  opacity={0.35 + 0.65 * (k / Math.max(1, el.n))}
                />
              ))}
              <circle cx={cx} cy={cy} r={16} fill={c} />
            </svg>
          );
        }
        if (el.kind === "particles") {
          const cx = el.x * 1920;
          const cy = el.y * 1080;
          const c = el.color || "#FFFFFF";
          const dots = Array.from({ length: el.count || 12 }).map((_, k) => {
            const r = Math.random() * (el.spread || 180);
            const a = Math.random() * Math.PI * 2;
            return { x: cx + Math.cos(a) * r, y: cy + Math.sin(a) * r, rr: 3 + Math.random() * 4 };
          });
          return (
            <svg key={i} width={1920} height={1080} style={{ position: "absolute", inset: 0 }} opacity={ap}>
              {dots.map((d, k) => (
                <circle key={k} cx={d.x} cy={d.y} r={d.rr} fill={c} opacity={0.5 + Math.random() * 0.5} />
              ))}
            </svg>
          );
        }
        // bar
        if (el.kind !== "bar") return null;
        const c = el.color || flat.blue;
        const w = el.w || 520;
        const v = Math.min(1, el.value / (el.max || 100)) * ap;
        return (
          <div
            key={i}
            style={{
              position: "absolute",
              left: `${el.x * 100}%`,
              top: `${el.y * 100}%`,
              width: w,
              opacity: ap,
              fontFamily: flat.font,
            }}
          >
            <div style={{ fontSize: 28, fontWeight: 800, color: "#fff", marginBottom: 8, textShadow: "0 2px 10px #000" }}>
              {el.label}
            </div>
            <div style={{ height: 34, background: "rgba(0,0,0,0.45)", border: "2px solid rgba(255,255,255,0.5)", borderRadius: 8, overflow: "hidden" }}>
              <div style={{ width: `${v * 100}%`, height: "100%", background: c }} />
            </div>
          </div>
        );
      })}
    </AbsoluteFill>
  );
};

