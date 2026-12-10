import React from "react";
import {
  AbsoluteFill,
  Img,
  Loop,
  OffthreadVideo,
  interpolate,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

export type Motion = "zoomIn" | "zoomOut" | "panLeft" | "panRight" | "panUp" | "still";

/**
 * 背景层：优先播放 i2v 真动态片段（clip），没有则用静态图 + Ken Burns 运镜。
 * 片段比当前镜头短时用 <Loop> 无缝循环；片段更长则由外层镜头时长自然裁掉。
 */
export const MotionBg: React.FC<{
  src: string;
  clip?: string;
  clipFrames?: number;
  motion?: Motion;
  base?: number;
  span?: number;
  objectFit?: React.CSSProperties["objectFit"];
}> = ({ src, clip, clipFrames, motion = "zoomIn", base = 1.05, span = 0.1, objectFit = "cover" }) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const p = Math.min(1, frame / Math.max(1, durationInFrames - 1));

  // 有真动态片段时不再叠大运镜（片段自带运动），否则用 Ken Burns 假运镜
  let transform = "scale(1.01)";
  if (!clip) {
    if (motion === "zoomIn") transform = `scale(${base + span * p})`;
    else if (motion === "zoomOut") transform = `scale(${base + span * (1 - p)})`;
    else if (motion === "panLeft")
      transform = `scale(${base + span}) translateX(${interpolate(p, [0, 1], [2.2, -2.2])}%)`;
    else if (motion === "panRight")
      transform = `scale(${base + span}) translateX(${interpolate(p, [0, 1], [-2.2, 2.2])}%)`;
    else if (motion === "panUp")
      transform = `scale(${base + span}) translateY(${interpolate(p, [0, 1], [1.8, -1.8])}%)`;
  }

  const style: React.CSSProperties = { width: "100%", height: "100%", objectFit };

  let inner: React.ReactNode;
  if (clip) {
    const vid = <OffthreadVideo src={staticFile(clip)} style={style} />;
    inner =
      clipFrames && clipFrames < durationInFrames ? (
        <Loop durationInFrames={clipFrames}>{vid}</Loop>
      ) : (
        vid
      );
  } else {
    inner = <Img src={staticFile(src)} style={style} />;
  }

  return (
    <AbsoluteFill style={{ transform, transformOrigin: "50% 50%" }}>{inner}</AbsoluteFill>
  );
};
