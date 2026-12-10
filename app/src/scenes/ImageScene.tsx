import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { theme } from "../theme";
import { MotionBg, Motion } from "./MotionBg";

export const ImageScene: React.FC<{
  src: string;
  clip?: string;
  clipFrames?: number;
  clipFps?: number;
  motion?: Motion;
  title?: string;
  scrim?: boolean;
}> = ({ src, clip, clipFrames, clipFps, motion = "zoomIn", title, scrim = true }) => {
  const frame = useCurrentFrame();
  const titleIn = interpolate(frame, [4, 22], [0, 1], { extrapolateRight: "clamp" });

  return (
    <AbsoluteFill style={{ background: "#F5EBD7", overflow: "hidden" }}>
      <MotionBg src={src} clip={clip} clipFrames={clipFrames} clipFps={clipFps} motion={motion} base={1.05} span={0.1} />
      {scrim ? (
        <AbsoluteFill
          style={{
            background:
              "linear-gradient(180deg, rgba(0,0,0,0.22) 0%, rgba(0,0,0,0) 18%, rgba(0,0,0,0) 62%, rgba(0,0,0,0.55) 100%)",
          }}
        />
      ) : null}
      {title ? (
        <div
          style={{
            position: "absolute",
            left: 70,
            top: 60,
            fontFamily: theme.fontFamily,
            fontSize: 34,
            fontWeight: 700,
            color: "#2B2B2B",
            background: "rgba(255,255,255,0.72)",
            border: "1px solid rgba(0,0,0,0.12)",
            borderRadius: 10,
            padding: "10px 20px",
            opacity: titleIn,
            transform: `translateY(${(1 - titleIn) * -12}px)`,
          }}
        >
          {title}
        </div>
      ) : null}
    </AbsoluteFill>
  );
};
