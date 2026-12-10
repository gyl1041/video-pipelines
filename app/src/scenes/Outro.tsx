import React from "react";
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { theme } from "../theme";

export const Outro: React.FC<{ title?: string; cta?: string }> = ({ title, cta }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const s = spring({ frame, fps, config: { damping: 200 }, durationInFrames: 30 });
  const pulse = 0.6 + 0.4 * Math.sin(frame / 12);

  return (
    <AbsoluteFill
      style={{
        justifyContent: "center",
        alignItems: "center",
        fontFamily: theme.fontFamily,
        gap: 44,
      }}
    >
      <div
        style={{
          fontSize: 84,
          fontWeight: 800,
          color: theme.fg,
          opacity: s,
          transform: `scale(${0.94 + 0.06 * s})`,
          textAlign: "center",
          maxWidth: 1400,
        }}
      >
        {title || "感谢观看"}
      </div>
      {cta ? (
        <div
          style={{
            padding: "20px 48px",
            borderRadius: 999,
            border: `2px solid ${theme.accent}`,
            color: theme.accent,
            fontSize: 34,
            opacity: interpolate(frame, [18, 40], [0, 1], { extrapolateRight: "clamp" }) * pulse,
          }}
        >
          {cta}
        </div>
      ) : null}
    </AbsoluteFill>
  );
};
