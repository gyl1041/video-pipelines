import React from "react";
import { AbsoluteFill, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { theme } from "../theme";
import { SectionTitle } from "./Bullets";

export const Compare: React.FC<{
  title?: string;
  columns: { title: string; items: string[]; color?: string }[];
}> = ({ title, columns }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  return (
    <AbsoluteFill
      style={{ padding: "80px 120px 190px", fontFamily: theme.fontFamily, justifyContent: "center" }}
    >
      {title ? (
        <div style={{ marginBottom: 50 }}>
          <SectionTitle text={title} />
        </div>
      ) : null}
      <div style={{ display: "flex", gap: 40 }}>
        {columns.map((col, c) => {
          const enter = spring({
            frame: frame - 10 - c * 10,
            fps,
            config: { damping: 200 },
            durationInFrames: 28,
          });
          const color = col.color || (c === 0 ? theme.accent : theme.accent2);
          return (
            <div
              key={c}
              style={{
                flex: 1,
                background: "rgba(255,255,255,0.035)",
                border: `1px solid ${color}55`,
                borderRadius: 22,
                padding: "36px 34px",
                opacity: enter,
                transform: `translateY(${(1 - enter) * 26}px)`,
              }}
            >
              <div style={{ fontSize: 42, fontWeight: 800, color, marginBottom: 26 }}>
                {col.title}
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
                {col.items.map((it, i) => (
                  <div
                    key={i}
                    style={{
                      fontSize: 30,
                      color: theme.fg,
                      lineHeight: 1.45,
                      display: "flex",
                      gap: 14,
                    }}
                  >
                    <span style={{ color }}>▸</span>
                    <span>{it}</span>
                  </div>
                ))}
              </div>
            </div>
          );
        })}
      </div>
    </AbsoluteFill>
  );
};
