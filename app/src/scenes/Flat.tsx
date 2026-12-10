import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { flat, prog, easings } from "../flat/theme";
import { FlatBackground, enter } from "../flat/FlatBackground";
import { Hexagram, Hex } from "../flat/Hexagram";

const B: Record<string, Hex> = {
  qian: [1, 1, 1, 1, 1, 1],
  kun: [0, 0, 0, 0, 0, 0],
  zhun: [1, 0, 0, 0, 1, 0],
  meng: [0, 1, 0, 0, 0, 1],
  xu: [1, 1, 1, 0, 1, 0],
  song: [0, 1, 0, 1, 1, 1],
  jiji: [1, 0, 1, 0, 1, 0],
  weiji: [0, 1, 0, 1, 0, 1],
};

/** 灏侀潰 */
export const FlatTitle: React.FC<{ title?: string; subtitle?: string }> = ({
  title = "",
  subtitle = "",
}) => {
  const frame = useCurrentFrame();
  return (
    <AbsoluteFill>
      <FlatBackground />
      <AbsoluteFill style={{ justifyContent: "center", alignItems: "center", fontFamily: flat.font }}>
        <div style={{ display: "flex", alignItems: "center", gap: 70 }}>
          <div style={{ ...enter(frame, 0, 20, 30) }}>
            <Hexagram bits={B.qian} size={260} drawStart={6} drawStep={7} />
          </div>
          <div>
            <div style={{ fontSize: 92, fontWeight: 900, color: flat.ink, letterSpacing: 2, ...enter(frame, 6, 22, 40) }}>
              {title}
            </div>
            <div style={{ marginTop: 18, height: 10, width: 220, borderRadius: 6, background: flat.orange, ...enter(frame, 16, 20, 20) }} />
            <div style={{ marginTop: 26, fontSize: 38, color: flat.sub, ...enter(frame, 22, 22, 26) }}>
              {subtitle}
            </div>
          </div>
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

/** 鍗﹁薄锛氶€愮埢缁樺埗锛屽彲閫夊舰鍙樻垚鍙︿竴鍗?*/
export const HexScene: React.FC<{
  from?: Hex;
  to?: Hex;
  label?: string;
  toLabel?: string;
  desc?: string;
  color?: string;
}> = ({ from = B.qian, to, label, toLabel, desc, color = flat.ink }) => {
  const frame = useCurrentFrame();
  const flipStart = 42;
  const arrowP = easings.out(prog(frame, 38, 14));

  return (
    <AbsoluteFill>
      <FlatBackground tint={color === flat.ink ? flat.blue : color} />
      <AbsoluteFill
        style={{
          flexDirection: "row",
          alignItems: "center",
          justifyContent: "center",
          gap: 90,
          fontFamily: flat.font,
          padding: "0 140px 170px",
        }}
      >
        <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 22 }}>
          <div style={{ ...enter(frame, 0, 18, 30) }}>
            <Hexagram
              bits={from}
              toBits={to}
              flipStart={flipStart}
              size={560}
              color={color}
              drawStart={8}
              drawStep={9}
            />
          </div>
          {label ? (
            <div style={{ fontSize: 46, fontWeight: 800, color, ...enter(frame, 62, 18, 16) }}>
              {label}
              {to && toLabel ? (
                <span style={{ color: flat.orange }}> → {toLabel}</span>
              ) : null}
            </div>
          ) : null}
        </div>
        {desc ? (
          <div style={{ maxWidth: 620, ...enter(frame, 30, 22, 34) }}>
            <div style={{ fontSize: 54, fontWeight: 800, color: flat.ink, lineHeight: 1.45 }}>
              {desc}
            </div>
            <div style={{ marginTop: 26, display: "flex", gap: 14 }}>
              {[flat.blue, flat.green, flat.orange].map((c, i) => (
                <div key={i} style={{ width: 60, height: 12, borderRadius: 6, background: c }} />
              ))}
            </div>
          </div>
        ) : null}
      </AbsoluteFill>
      {/* 缈昏浆绠ご */}
      {to ? (
        <div
          style={{
            position: "absolute",
            left: "50%",
            top: 150,
            transform: `translateX(-50%) scaleX(${arrowP})`,
            transformOrigin: "center",
            opacity: arrowP,
            display: "flex",
            alignItems: "center",
            gap: 10,
          }}
        >
          <div style={{ width: 120, height: 6, background: flat.orange, borderRadius: 3 }} />
          <div
            style={{
              width: 0,
              height: 0,
              borderTop: "14px solid transparent",
              borderBottom: "14px solid transparent",
              borderLeft: `20px solid ${flat.orange}`,
            }}
          />
        </div>
      ) : null}
    </AbsoluteFill>
  );
};

/** 鎴愬椋炲叆 */
export const PairsScene: React.FC<{
  title?: string;
  pairs?: { a: string; b: string; aLabel: string; bLabel: string }[];
}> = ({ title, pairs = [] }) => {
  const frame = useCurrentFrame();
  return (
    <AbsoluteFill>
      <FlatBackground tint={flat.purple} />
      <AbsoluteFill style={{ padding: "60px 120px 210px", fontFamily: flat.font }}>
        {title ? (
          <div style={{ fontSize: 58, fontWeight: 900, color: flat.ink, marginBottom: 34, ...enter(frame, 0, 18, 24) }}>
            {title}
          </div>
        ) : null}
        <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
          {pairs.map((p, i) => {
            const st = 10 + i * 12;
            const a = enter(frame, st, 16, 26);
            const b = enter(frame, st + 7, 16, 26);
            const lineP = easings.out(prog(frame, st + 4, 12));
            const hexA = B[p.a] || B.qian;
            const hexB = B[p.b] || B.kun;
            return (
              <div
                key={i}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: 26,
                  background: "#FFFFFF",
                  border: `3px solid ${flat.ink}`,
                  borderRadius: 20,
                  padding: "10px 26px",
                  boxShadow: `6px 6px 0 ${flat.ink}22`,
                  ...a,
                }}
              >
                <div style={{ width: 92, display: "flex", justifyContent: "center" }}>
                  <Hexagram bits={hexA} size={152} drawStart={st} drawStep={3} />
                </div>
                <div style={{ fontSize: 30, fontWeight: 800, color: flat.blue, width: 100 }}>{p.aLabel}</div>
                <div style={{ flex: 1, display: "flex", alignItems: "center", gap: 12, opacity: lineP }}>
                  <div style={{ flex: 1, height: 4, background: flat.ink, borderRadius: 2, transform: `scaleX(${lineP})`, transformOrigin: "left" }} />
                  <div style={{ fontSize: 26, color: flat.orange, fontWeight: 900 }}>⇄</div>
                  <div style={{ flex: 1, height: 4, background: flat.ink, borderRadius: 2, transform: `scaleX(${lineP})`, transformOrigin: "right" }} />
                </div>
                <div style={{ width: 92, display: "flex", justifyContent: "center", ...b }}>
                  <Hexagram bits={hexB} size={152} drawStart={st + 7} drawStep={3} />
                </div>
                <div style={{ fontSize: 30, fontWeight: 800, color: flat.green, width: 100, textAlign: "right" }}>
                  {p.bLabel}
                </div>
              </div>
            );
          })}
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

/** 鏉″舰鍥撅細閫愪釜鐢熼暱 + 鏁板瓧婊氬姩 */
export const FBars: React.FC<{
  title?: string;
  data?: { label: string; value: number; color?: string; hint?: string }[];
  unit?: string;
  total?: number;
}> = ({ title, data = [], unit = "", total }) => {
  const frame = useCurrentFrame();
  const max = total || Math.max(...data.map((d) => d.value), 1);
  return (
    <AbsoluteFill>
      <FlatBackground tint={flat.green} />
      <AbsoluteFill style={{ padding: "90px 150px 190px", justifyContent: "center", fontFamily: flat.font }}>
        {title ? (
          <div style={{ fontSize: 58, fontWeight: 900, color: flat.ink, marginBottom: 60, ...enter(frame, 0, 18, 24) }}>
            {title}
          </div>
        ) : null}
        <div style={{ display: "flex", flexDirection: "column", gap: 46 }}>
          {data.map((d, i) => {
            const st = 12 + i * 12;
            const p = easings.out(prog(frame, st, 26));
            const num = Math.round(d.value * p);
            return (
              <div key={i} style={{ ...enter(frame, st, 16, 20) }}>
                <div style={{ display: "flex", alignItems: "flex-end", gap: 18, marginBottom: 12 }}>
                  <div style={{ fontSize: 40, fontWeight: 800, color: flat.ink }}>{d.label}</div>
                  {d.hint ? <div style={{ fontSize: 26, color: flat.sub }}>{d.hint}</div> : null}
                  <div style={{ marginLeft: "auto", fontSize: 56, fontWeight: 900, color: d.color || flat.blue }}>
                    {num}
                    <span style={{ fontSize: 30, color: flat.sub, marginLeft: 6 }}>{unit}</span>
                  </div>
                </div>
                <div style={{ height: 46, background: "#FFFFFF", border: `3px solid ${flat.ink}`, borderRadius: 14, overflow: "hidden" }}>
                  <div
                    style={{
                      width: `${(d.value / max) * 100 * p}%`,
                      height: "100%",
                      background: d.color || flat.blue,
                    }}
                  />
                </div>
              </div>
            );
          })}
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

/** 娴佺▼锛氶噾鍙?+ 娴佸姩鐐?*/
export const FlowScene: React.FC<{
  title?: string;
  steps?: { title: string; desc?: string; color?: string }[];
}> = ({ title, steps = [] }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  return (
    <AbsoluteFill>
      <FlatBackground tint={flat.orange} />
      <AbsoluteFill style={{ padding: "110px 130px 190px", justifyContent: "center", fontFamily: flat.font }}>
        {title ? (
          <div style={{ fontSize: 58, fontWeight: 900, color: flat.ink, marginBottom: 70, ...enter(frame, 0, 18, 24) }}>
            {title}
          </div>
        ) : null}
        <div style={{ position: "relative", display: "flex", gap: 34 }}>
          {/* 杩炵嚎 */}
          <div style={{ position: "absolute", left: 40, right: 40, top: 90, height: 6, background: "#11182722", borderRadius: 3 }} />
          <div
            style={{
              position: "absolute",
              left: 40,
              top: 90,
              height: 6,
              width: `calc((100% - 80px) * ${prog(frame, 8, 60)})`,
              background: flat.orange,
              borderRadius: 3,
            }}
          />
          {steps.map((s, i) => {
            const st = 10 + i * 12;
            const c = s.color || [flat.blue, flat.orange, flat.green, flat.purple][i % 4];
            const bob = Math.sin(frame / 14 + i) * 4;
            return (
              <div key={i} style={{ flex: 1, ...enter(frame, st, 16, 30) }}>
                <div
                  style={{
                    width: 84,
                    height: 84,
                    borderRadius: 24,
                    background: c,
                    border: `4px solid ${flat.ink}`,
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    fontSize: 40,
                    fontWeight: 900,
                    color: "#fff",
                    transform: `translateY(${bob}px)`,
                  }}
                >
                  {i + 1}
                </div>
                <div style={{ marginTop: 34, fontSize: 36, fontWeight: 800, color: flat.ink }}>{s.title}</div>
                {s.desc ? <div style={{ marginTop: 10, fontSize: 26, color: flat.sub }}>{s.desc}</div> : null}
              </div>
            );
          })}
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

/** 缁撳熬 */
export const FlatOutro: React.FC<{ title?: string; cta?: string }> = ({ title = "", cta }) => {
  const frame = useCurrentFrame();
  const pulse = 0.75 + 0.25 * Math.sin(frame / 10);
  return (
    <AbsoluteFill>
      <FlatBackground tint={flat.blue} />
      <AbsoluteFill style={{ justifyContent: "center", alignItems: "center", fontFamily: flat.font, gap: 46 }}>
        <div style={{ fontSize: 96, fontWeight: 900, color: flat.ink, ...enter(frame, 0, 20, 40) }}>{title}</div>
        {cta ? (
          <div
            style={{
              padding: "22px 54px",
              borderRadius: 999,
              background: flat.ink,
              color: "#fff",
              fontSize: 34,
              fontWeight: 700,
              opacity: pulse,
              transform: `scale(${0.98 + 0.02 * pulse})`,
            }}
          >
            {cta}
          </div>
        ) : null}
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

export { B as HEX_BITS };

