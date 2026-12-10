import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { flat, prog, easings } from "../flat/theme";
import { FlatBackground, enter } from "../flat/FlatBackground";

/** 时间轴：横向里程碑，逐个点亮 */
export const Timeline: React.FC<{
  title?: string;
  items?: { label: string; desc?: string }[];
}> = ({ title, items = [] }) => {
  const frame = useCurrentFrame();
  const n = items.length || 1;
  const lineP = easings.out(prog(frame, 8, 40));
  return (
    <AbsoluteFill>
      <FlatBackground tint={flat.blue} />
      <AbsoluteFill style={{ padding: "100px 130px 200px", justifyContent: "center", fontFamily: flat.font }}>
        {title ? (
          <div style={{ fontSize: 58, fontWeight: 900, color: flat.ink, marginBottom: 90, ...enter(frame, 0, 18, 24) }}>
            {title}
          </div>
        ) : null}
        <div style={{ position: "relative", paddingTop: 10 }}>
          <div style={{ position: "absolute", left: 0, right: 0, top: 34, height: 6, background: "#11182722", borderRadius: 3 }} />
          <div
            style={{
              position: "absolute",
              left: 0,
              top: 34,
              height: 6,
              width: `${lineP * 100}%`,
              background: `linear-gradient(90deg,${flat.blue},${flat.green})`,
              borderRadius: 3,
            }}
          />
          <div style={{ display: "flex", justifyContent: "space-between" }}>
            {items.map((it, i) => {
              const st = 12 + i * 16;
              const p = easings.out(prog(frame, st, 16));
              const c = [flat.blue, flat.green, flat.orange, flat.purple][i % 4];
              return (
                <div key={i} style={{ flex: 1, position: "relative", ...enter(frame, st, 16, 24) }}>
                  <div
                    style={{
                      width: 68,
                      height: 68,
                      borderRadius: 34,
                      background: p > 0.5 ? c : "#fff",
                      border: `5px solid ${c}`,
                      transform: `scale(${0.7 + 0.3 * p})`,
                      boxShadow: `0 0 0 ${8 * p}px ${c}22`,
                    }}
                  />
                  <div style={{ marginTop: 26, fontSize: 34, fontWeight: 800, color: flat.ink }}>{it.label}</div>
                  {it.desc ? <div style={{ marginTop: 8, fontSize: 24, color: flat.sub, maxWidth: 260 }}>{it.desc}</div> : null}
                </div>
              );
            })}
          </div>
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

/** 四宫格：四个卡片依次弹入 */
export const Quad: React.FC<{
  title?: string;
  items?: { title: string; desc?: string; color?: string }[];
}> = ({ title, items = [] }) => {
  const frame = useCurrentFrame();
  const colors = [flat.blue, flat.orange, flat.green, flat.purple];
  return (
    <AbsoluteFill>
      <FlatBackground tint={flat.purple} />
      <AbsoluteFill style={{ padding: "64px 130px 240px", fontFamily: flat.font, justifyContent: "flex-start" }}>
        {title ? (
          <div style={{ fontSize: 56, fontWeight: 900, color: flat.ink, marginBottom: 46, ...enter(frame, 0, 18, 24) }}>
            {title}
          </div>
        ) : null}
        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 24 }}>
          {items.map((it, i) => {
            const st = 10 + i * 10;
            const p = easings.out(prog(frame, st, 18));
            const c = it.color || colors[i % 4];
            return (
              <div
                key={i}
                style={{
                  background: "#fff",
                  border: `4px solid ${flat.ink}`,
                  borderRadius: 20,
                  padding: "22px 28px",
                  boxShadow: `6px 6px 0 ${c}`,
                  transform: `translateY(${(1 - p) * 30}px) scale(${0.96 + 0.04 * p})`,
                  opacity: p,
                }}
              >
                <div style={{ width: 44, height: 8, borderRadius: 4, background: c, marginBottom: 16 }} />
                <div style={{ fontSize: 33, fontWeight: 800, color: flat.ink }}>{it.title}</div>
                {it.desc ? <div style={{ marginTop: 10, fontSize: 22, color: flat.sub, lineHeight: 1.4 }}>{it.desc}</div> : null}
              </div>
            );
          })}
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
