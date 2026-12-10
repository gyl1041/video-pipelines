import React from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import { theme, fadeUp } from "../theme";

export const SectionTitle: React.FC<{ text: string }> = ({ text }) => {
  const frame = useCurrentFrame();
  return (
    <div
      style={{
        fontSize: 60,
        fontWeight: 800,
        color: theme.fg,
        ...fadeUp(frame, 0, 22, 26),
      }}
    >
      {text}
    </div>
  );
};

export const Bullets: React.FC<{
  title?: string;
  items: { text: string; hint?: string }[];
}> = ({ title, items }) => {
  const frame = useCurrentFrame();
  return (
    <AbsoluteFill
      style={{
        padding: "90px 140px 200px",
        fontFamily: theme.fontFamily,
        justifyContent: "center",
      }}
    >
      {title ? (
        <div style={{ marginBottom: 60 }}>
          <SectionTitle text={title} />
          <div
            style={{
              width: 140,
              height: 5,
              marginTop: 22,
              borderRadius: 3,
              background: theme.accent,
              opacity: Math.min(1, frame / 25),
            }}
          />
        </div>
      ) : null}
      <div style={{ display: "flex", flexDirection: "column", gap: 34 }}>
        {items.map((it, i) => {
          const start = 18 + i * 14;
          const st = fadeUp(frame, start, 18, 26);
          return (
            <div
              key={i}
              style={{
                display: "flex",
                alignItems: "flex-start",
                gap: 28,
                ...st,
              }}
            >
              <div
                style={{
                  minWidth: 56,
                  height: 56,
                  borderRadius: 14,
                  background: "rgba(79,140,255,0.16)",
                  border: "1px solid rgba(79,140,255,0.45)",
                  color: theme.accent,
                  fontSize: 28,
                  fontWeight: 700,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  marginTop: 4,
                }}
              >
                {i + 1}
              </div>
              <div>
                <div style={{ fontSize: 46, color: theme.fg, lineHeight: 1.35 }}>
                  {it.text}
                </div>
                {it.hint ? (
                  <div style={{ fontSize: 28, color: theme.dim, marginTop: 8 }}>
                    {it.hint}
                  </div>
                ) : null}
              </div>
            </div>
          );
        })}
      </div>
    </AbsoluteFill>
  );
};
