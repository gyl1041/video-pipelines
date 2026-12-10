import React from "react";
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import { theme } from "../theme";

export const Background: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  // 缓慢旋转的光晕
  const angle = (frame / fps) * 4;
  return (
    <AbsoluteFill style={{ background: theme.bgGrad }}>
      <AbsoluteFill
        style={{
          background: `conic-gradient(from ${angle}deg at 78% 18%, rgba(79,140,255,0.14), rgba(34,211,166,0.10), transparent 60%)`,
        }}
      />
      {/* 细网格 */}
      <AbsoluteFill
        style={{
          backgroundImage:
            "linear-gradient(rgba(255,255,255,0.035) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.035) 1px, transparent 1px)",
          backgroundSize: "64px 64px",
          maskImage:
            "radial-gradient(1200px 700px at 50% 40%, rgba(0,0,0,0.9), transparent 85%)",
          WebkitMaskImage:
            "radial-gradient(1200px 700px at 50% 40%, rgba(0,0,0,0.9), transparent 85%)",
        }}
      />
    </AbsoluteFill>
  );
};
