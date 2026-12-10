import React from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import { theme } from "../theme";
import { SectionTitle } from "./Bullets";

export const CodeBlock: React.FC<{
  title?: string;
  code: string;
  lang?: string;
}> = ({ title, code, lang }) => {
  const frame = useCurrentFrame();
  const lines = code.replace(/\r/g, "").split("\n");
  const shown = Math.min(lines.length, Math.floor(frame / 6) + 1);

  return (
    <AbsoluteFill
      style={{
        padding: "80px 130px 190px",
        fontFamily: theme.fontFamily,
        justifyContent: "center",
      }}
    >
      {title ? (
        <div style={{ marginBottom: 40 }}>
          <SectionTitle text={title} />
        </div>
      ) : null}
      <div
        style={{
          background: "#0E1428",
          border: "1px solid rgba(255,255,255,0.10)",
          borderRadius: 18,
          overflow: "hidden",
          boxShadow: "0 30px 80px rgba(0,0,0,0.5)",
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 10,
            padding: "16px 22px",
            background: "rgba(255,255,255,0.04)",
            borderBottom: "1px solid rgba(255,255,255,0.07)",
          }}
        >
          <div style={{ width: 14, height: 14, borderRadius: 7, background: "#FF5F57" }} />
          <div style={{ width: 14, height: 14, borderRadius: 7, background: "#FEBC2E" }} />
          <div style={{ width: 14, height: 14, borderRadius: 7, background: "#28C840" }} />
          <div style={{ marginLeft: 14, color: theme.dim, fontSize: 20, fontFamily: theme.mono }}>
            {lang || "code"}
          </div>
        </div>
        <div style={{ padding: "28px 34px", fontFamily: theme.mono, fontSize: 27, lineHeight: 1.7 }}>
          {lines.slice(0, shown).map((ln, i) => (
            <div key={i} style={{ display: "flex", gap: 24 }}>
              <span style={{ color: "#3C4A6B", minWidth: 34, textAlign: "right" }}>
                {i + 1}
              </span>
              <span style={{ color: "#B9C9E8", whiteSpace: "pre" }}>{ln || " "}</span>
            </div>
          ))}
        </div>
      </div>
    </AbsoluteFill>
  );
};
