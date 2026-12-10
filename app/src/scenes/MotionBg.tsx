import React from "react";
import {
  AbsoluteFill,
  Img,
  OffthreadVideo,
  interpolate,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

export type Motion = "zoomIn" | "zoomOut" | "panLeft" | "panRight" | "panUp" | "still";

/**
 * 背景层：优先播放 i2v 真动态片段（clip），没有则用静态图 + Ken Burns 运镜。
 * 片段比镜头短 → 末帧停住补满；片段更长 → 由外层镜头时长自然裁掉。恒定 1.0 倍速。
 */
export const MotionBg: React.FC<{
  src: string;
  clip?: string;
  /** 仅作记录：i2v 源帧数/源帧率。渲染时长以镜头 durationInFrames 为准。 */
  clipFrames?: number;
  clipFps?: number;
  motion?: Motion;
  base?: number;
  span?: number;
  objectFit?: React.CSSProperties["objectFit"];
}> = ({
  src,
  clip,
  motion = "zoomIn",
  base = 1.05,
  span = 0.1,
  objectFit = "cover",
}) => {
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
    // 片段不足镜头时长时，保持 1.0 倍速、让播放器停在末帧（freeze），绝不慢放、绝不循环。
    // 慢放会把 MuseTalk 已经对齐的口型整体拉长 → 声音在跑、嘴越落越远；
    // 旧实现还把源帧数(16fps)当时间轴帧数(30fps)传给 <Loop>，等于每 2.7s 重播一次开头。
    inner = (
      <OffthreadVideo src={staticFile(clip)} playbackRate={1} style={style} />
    );
  } else {
    inner = <Img src={staticFile(src)} style={style} />;
  }

  return (
    <AbsoluteFill style={{ transform, transformOrigin: "50% 50%" }}>{inner}</AbsoluteFill>
  );
};
