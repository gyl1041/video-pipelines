import React from "react";
import { AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { theme } from "../theme";
import { SectionTitle } from "./Bullets";

export const Chart: React.FC<{
  title?: string;
  data: { label: string; value: number; color?: string }[];
  unit?: string;
}> = ({ title, data, unit }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const max = Math.max(...data.map((d) => d.value), 1);
  const chartH = 430;

  return (
    <AbsoluteFill
      style={{
        padding: "70px 150px 300px",
        fontFamily: theme.fontFamily,
        justifyContent: "center",
      }}
    >
      {title ? (
        <div style={{ marginBottom: 50 }}>
          <SectionTitle text={title} />
        </div>
      ) : null}
      <div
        style={{
          display: "flex",
          alignItems: "flex-end",
          gap: 70,
          height: chartH,
          borderBottom: "2px solid rgba(255,255,255,0.15)",
          paddingBottom: 0,
        }}
      >
        {data.map((d, i) => {
          const s = spring({
            frame: frame - 15 - i * 8,
            fps,
            config: { damping: 200 },
            durationInFrames: 35,
          });
          const h = Math.max(8, (d.value / max) * (chartH - 90) * s);
          const valOpacity = interpolate(
            frame,
            [25 + i * 8, 45 + i * 8],
            [0, 1],
            { extrapolateRight: "clamp" }
          );
          return (
            <div
              key={i}
              style={{
                flex: 1,
                display: "flex",
                flexDirection: "column",
                alignItems: "center",
                justifyContent: "flex-end",
              }}
            >
              <div
                style={{
                  fontSize: 34,
                  fontWeight: 700,
                  color: d.color || theme.accent2,
                  opacity: valOpacity,
                  marginBottom: 12,
                }}
              >
                {d.value}
                {unit || ""}
              </div>
              <div
                style={{
                  width: "78%",
                  height: h,
                  borderRadius: "10px 10px 0 0",
                  background: `linear-gradient(180deg, ${
                    d.color || theme.accent
                  }, ${d.color || theme.accent}33)`,
                  boxShadow: `0 0 40px ${d.color || theme.accent}33`,
                }}
              />
              <div
                style={{
                  marginTop: 18,
                  fontSize: 30,
                  color: theme.dim,
                  textAlign: "center",
                  lineHeight: 1.3,
                  whiteSpace: "pre-line",
                }}
              >
                {d.label}
              </div>
            </div>
          );
        })}
      </div>
    </AbsoluteFill>
  );
};

