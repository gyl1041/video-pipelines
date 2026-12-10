import React from "react";
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import { flat, prog, easings } from "../flat/theme";

/** 扁平风背景：浅灰底 + 缓慢移动的几何色块 + 点阵 */
export const FlatBackground: React.FC<{ tint?: string }> = ({ tint = flat.blue }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;

  return (
    <AbsoluteFill style={{ background: flat.bg, overflow: "hidden" }}>
      {/* 大圆 */}
      <div
        style={{
          position: "absolute",
          width: 620,
          height: 620,
          borderRadius: 310,
          background: tint,
          opacity: 0.10,
          left: 1250 + Math.sin(t * 0.35) * 60,
          top: -220 + Math.cos(t * 0.3) * 40,
        }}
      />
      {/* 方块 */}
      <div
        style={{
          position: "absolute",
          width: 260,
          height: 260,
          borderRadius: 44,
          background: flat.orange,
          opacity: 0.08,
          left: -90 + Math.sin(t * 0.25) * 30,
          bottom: -70 + Math.cos(t * 0.28) * 26,
          transform: `rotate(${12 + Math.sin(t * 0.2) * 6}deg)`,
        }}
      />
      {/* 点阵 */}
      <AbsoluteFill
        style={{
          backgroundImage: "radial-gradient(rgba(17,24,39,0.10) 1.6px, transparent 1.6px)",
          backgroundSize: "44px 44px",
          maskImage: "radial-gradient(1200px 700px at 50% 45%, rgba(0,0,0,0.55), transparent 80%)",
          WebkitMaskImage:
            "radial-gradient(1200px 700px at 50% 45%, rgba(0,0,0,0.55), transparent 80%)",
        }}
      />
    </AbsoluteFill>
  );
};

/** 通用入场：从下方滑入 */
export const enter = (frame: number, start: number, dur = 18, dy = 40) => {
  const p = easings.out(prog(frame, start, dur));
  return { opacity: p, transform: `translateY(${(1 - p) * dy}px)` };
};
