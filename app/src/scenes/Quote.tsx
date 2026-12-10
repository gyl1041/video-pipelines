import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { theme } from "../theme";

export const Quote: React.FC<{ text: string; author?: string }> = ({ text, author }) => {
  const frame = useCurrentFrame();
  const p = interpolate(frame, [0, 30], [0, 1], { extrapolateRight: "clamp" });
  return (
    <AbsoluteFill
      style={{
        justifyContent: "center",
        alignItems: "center",
        padding: "0 220px",
        fontFamily: theme.fontFamily,
      }}
    >
      <div
        style={{
          fontSize: 180,
          color: theme.accent,
          opacity: 0.35 * p,
          lineHeight: 0.6,
          alignSelf: "flex-start",
          marginBottom: 10,
        }}
      >
        “
      </div>
      <div
        style={{
          fontSize: 66,
          fontWeight: 700,
          color: theme.fg,
          lineHeight: 1.45,
          textAlign: "center",
          opacity: p,
          transform: `translateY(${(1 - p) * 24}px)`,
        }}
      >
        {text}
      </div>
      {author ? (
        <div
          style={{
            marginTop: 44,
            fontSize: 32,
            color: theme.dim,
            opacity: interpolate(frame, [25, 50], [0, 1], { extrapolateRight: "clamp" }),
          }}
        >
          —— {author}
        </div>
      ) : null}
    </AbsoluteFill>
  );
};
