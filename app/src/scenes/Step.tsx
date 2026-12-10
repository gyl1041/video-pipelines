import React from "react";
import { AbsoluteFill, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { theme, fadeUp } from "../theme";
import { SectionTitle } from "./Bullets";

export const Step: React.FC<{
  title?: string;
  steps: { title: string; desc?: string }[];
}> = ({ title, steps }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  return (
    <AbsoluteFill
      style={{
        padding: "90px 130px 200px",
        fontFamily: theme.fontFamily,
        justifyContent: "center",
      }}
    >
      {title ? (
        <div style={{ marginBottom: 70 }}>
          <SectionTitle text={title} />
        </div>
      ) : null}
      <div style={{ display: "flex", alignItems: "stretch", gap: 0 }}>
        {steps.map((st, i) => {
          const enter = spring({
            frame: frame - 12 - i * 12,
            fps,
            config: { damping: 200 },
            durationInFrames: 28,
          });
          return (
            <React.Fragment key={i}>
              <div
                style={{
                  flex: 1,
                  background: "rgba(255,255,255,0.035)",
                  border: "1px solid rgba(255,255,255,0.10)",
                  borderRadius: 20,
                  padding: "34px 30px",
                  opacity: enter,
                  transform: `translateY(${(1 - enter) * 30}px)`,
                }}
              >
                <div
                  style={{
                    width: 54,
                    height: 54,
                    borderRadius: 27,
                    background: "linear-gradient(135deg,#4F8CFF,#22D3A6)",
                    color: "#06101F",
                    fontWeight: 800,
                    fontSize: 28,
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    marginBottom: 22,
                  }}
                >
                  {i + 1}
                </div>
                <div style={{ fontSize: 36, fontWeight: 700, color: theme.fg, lineHeight: 1.3 }}>
                  {st.title}
                </div>
                {st.desc ? (
                  <div style={{ fontSize: 26, color: theme.dim, marginTop: 14, lineHeight: 1.5 }}>
                    {st.desc}
                  </div>
                ) : null}
              </div>
              {i < steps.length - 1 ? (
                <div
                  style={{
                    width: 56,
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    color: theme.accent,
                    fontSize: 40,
                    opacity: enter,
                  }}
                >
                  →
                </div>
              ) : null}
            </React.Fragment>
          );
        })}
      </div>
    </AbsoluteFill>
  );
};
