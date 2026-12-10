import React from "react";
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { theme } from "../theme";

export const Title: React.FC<{ title?: string; subtitle?: string }> = ({
  title = "",
  subtitle = "",
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const s = spring({ frame, fps, config: { damping: 200 }, durationInFrames: 30 });
  const lineW = interpolate(frame, [20, 55], [0, 480], {
    extrapolateRight: "clamp",
  });
  const sub = interpolate(frame, [40, 65], [0, 1], { extrapolateRight: "clamp" });

  return (
    <AbsoluteFill
      style={{
        justifyContent: "center",
        alignItems: "center",
        padding: 120,
        fontFamily: theme.fontFamily,
      }}
    >
      <div
        style={{
          fontSize: 34,
          letterSpacing: 8,
          color: theme.accent,
          opacity: s,
          marginBottom: 28,
          fontWeight: 600,
        }}
      >
        AUTO VIDEO
      </div>
      <div
        style={{
          fontSize: 96,
          fontWeight: 800,
          color: theme.fg,
          textAlign: "center",
          lineHeight: 1.25,
          opacity: s,
          transform: `translateY(${(1 - s) * 40}px)`,
          maxWidth: 1400,
        }}
      >
        {title}
      </div>
      <div
        style={{
          width: lineW,
          height: 6,
          borderRadius: 3,
          background: "linear-gradient(90deg,#4F8CFF,#22D3A6)",
          margin: "40px 0 32px",
        }}
      />
      <div
        style={{
          fontSize: 40,
          color: theme.dim,
          opacity: sub,
          transform: `translateY(${(1 - sub) * 20}px)`,
          textAlign: "center",
        }}
      >
        {subtitle}
      </div>
    </AbsoluteFill>
  );
};
