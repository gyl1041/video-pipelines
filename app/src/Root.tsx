import React from "react";
import { Composition } from "remotion";
import { MainVideo, MainProps } from "./Main";

const FPS = 30;

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="Main"
      component={MainVideo}
      durationInFrames={90}
      fps={FPS}
      width={1920}
      height={1080}
      defaultProps={
        {
          title: "AutoVideo 冒烟测试",
          subtitle: "Remotion + Edge 无头渲染",
          scenes: [
            {
              type: "title",
              durationInFrames: 90,
              title: "AutoVideo 冒烟测试",
              subtitle: "Remotion + Edge 无头渲染",
            },
          ],
        } as MainProps
      }
      calculateMetadata={({ props }) => {
        const total = (props.scenes || []).reduce(
          (s: number, sc: any) => s + (sc.durationInFrames || 90),
          0
        );
        return { durationInFrames: Math.max(total, 30) };
      }}
    />
  );
};
