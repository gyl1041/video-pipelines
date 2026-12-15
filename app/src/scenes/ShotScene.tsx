import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { flat } from "../flat/theme";
import { OverlayScene } from "./OverlayScene";
import { MotionBg } from "./MotionBg";

/** 推文镜头：插画/动态片段 + 运镜 + 说话人角标 */
export const ShotScene: React.FC<{
  src: string;
  clip?: string;
  clipFrames?: number;
  clipFps?: number;
  speaker?: string;
  camera?: string;
  elements?: any[];
  showSpeaker?: boolean;
}> = ({ src, clip, clipFrames, clipFps, speaker, camera = "zoomIn", elements = [], showSpeaker = true }) => {
  const frame = useCurrentFrame();
  const chipIn = interpolate(frame, [6, 22], [0, 1], { extrapolateRight: "clamp" });
  const isNarrator = !speaker || speaker === "旁白";

  return (
    <AbsoluteFill style={{ background: "#000", overflow: "hidden" }}>
      {elements.length ? (
        <OverlayScene
          src={src}
          clip={clip}
          clipFrames={clipFrames}
          clipFps={clipFps}
          elements={elements}
          darken={false}
          zoom={false}
        />
      ) : (
        <MotionBg src={src} clip={clip} clipFrames={clipFrames} clipFps={clipFps} motion={camera as any} base={1.06} span={0.1} />
      )}
      <AbsoluteFill
        style={{
          background:
            "linear-gradient(180deg, rgba(0,0,0,0.35) 0%, rgba(0,0,0,0.02) 30%, rgba(0,0,0,0.05) 60%, rgba(0,0,0,0.75) 100%)",
        }}
      />
      {!isNarrator && showSpeaker ? (
        <div
          style={{
            position: "absolute",
            left: 68,
            bottom: 210,
            opacity: chipIn,
            transform: `translateY(${(1 - chipIn) * 14}px)`,
            fontFamily: flat.font,
            display: "flex",
            alignItems: "center",
            gap: 12,
          }}
        >
          <div style={{ width: 10, height: 34, borderRadius: 5, background: flat.orange }} />
          <div style={{ fontSize: 34, fontWeight: 800, color: "#fff", textShadow: "0 2px 12px #000" }}>
            {speaker}
          </div>
        </div>
      ) : null}
    </AbsoluteFill>
  );
};
