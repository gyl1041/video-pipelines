import React from "react";
import { AbsoluteFill, Audio, Series, staticFile } from "remotion";
import { Background } from "./components/Background";
import { Title } from "./scenes/Title";
import { Bullets } from "./scenes/Bullets";
import { Chart } from "./scenes/Chart";
import { CodeBlock } from "./scenes/CodeBlock";
import { Quote } from "./scenes/Quote";
import { Outro } from "./scenes/Outro";
import { Step } from "./scenes/Step";
import { Compare } from "./scenes/Compare";
import { ImageScene } from "./scenes/ImageScene";
import { FlatTitle, HexScene, PairsScene, FBars, FlowScene, FlatOutro } from "./scenes/Flat";
import { Timeline, Quad } from "./scenes/FlatExtra";
import { OverlayScene } from "./scenes/OverlayScene";
import { ShotScene } from "./scenes/ShotScene";

export type Scene = {
  type: "title" | "bullets" | "chart" | "code" | "quote" | "outro" | "step" | "compare" | "image" | "ftitle" | "hex" | "pairs" | "fbars" | "flow" | "foutro" | "timeline" | "quad" | "imgOverlay" | "shot";
  durationInFrames: number;
  audio?: string; // 相对 public/ 的路径，如 audio/scene-01.wav
  title?: string;
  subtitle?: string;
  items?: { text: string; hint?: string }[];
  data?: { label: string; value: number; color?: string }[];
  code?: string;
  lang?: string;
  text?: string;
  author?: string;
  cta?: string;
  steps?: { title: string; desc?: string }[];
  columns?: { title: string; items: string[]; color?: string }[];
  unit?: string;
  total?: number;
  src?: string;
  clip?: string;
  clipFrames?: number;
  motion?: "zoomIn" | "zoomOut" | "panLeft" | "panRight" | "panUp" | "still";
  scrim?: boolean;
  from?: number[];
  to?: number[];
  toLabel?: string;
  color?: string;
  pairs?: { a: string; b: string; aLabel: string; bLabel: string }[];
  visual?: string;
  elements?: any[];
  darken?: boolean;
  speaker?: string;
  camera?: string;
  steps?: { title: string; desc?: string; color?: string }[];
};

export type MainProps = {
  title?: string;
  subtitle?: string;
  scenes: Scene[];
  showProgress?: boolean;
};

const RenderScene: React.FC<{ scene: Scene; index: number; total: number }> = ({
  scene,
}) => {
  switch (scene.type) {
    case "title":
      return <Title title={scene.title} subtitle={scene.subtitle} />;
    case "bullets":
      return <Bullets title={scene.title} items={scene.items || []} />;
    case "chart":
      return <Chart title={scene.title} data={scene.data || []} unit={scene.unit} />;
    case "code":
      return <CodeBlock title={scene.title} code={scene.code || ""} lang={scene.lang} />;
    case "quote":
      return <Quote text={scene.text || ""} author={scene.author} />;
    case "outro":
      return <Outro title={scene.title} cta={scene.cta} />;
    case "step":
      return <Step title={scene.title} steps={scene.steps || []} />;
    case "compare":
      return <Compare title={scene.title} columns={scene.columns || []} />;
    case "image":
      return (
        <ImageScene
          src={scene.src || ""}
          clip={scene.clip}
          clipFrames={scene.clipFrames}
          motion={scene.motion as any}
          title={scene.title}
          scrim={scene.scrim !== false}
        />
      );
    case "ftitle":
      return <FlatTitle title={scene.title} subtitle={scene.subtitle} />;
    case "hex":
      return (
        <HexScene
          from={scene.from as any}
          to={scene.to as any}
          label={scene.title}
          toLabel={scene.toLabel}
          desc={scene.text as any}
          color={scene.color || "#111827"}
        />
      );
    case "pairs":
      return <PairsScene title={scene.title} pairs={scene.pairs || []} />;
    case "fbars":
      return <FBars title={scene.title} data={scene.data ? scene.data.map((d:any)=>({label:d.label,value:d.value,color:d.color,hint:d.hint})) : []} unit={scene.unit} total={scene.total} />;
    case "flow":
      return <FlowScene title={scene.title} steps={scene.steps || []} />;
    case "foutro":
      return <FlatOutro title={scene.title} cta={scene.cta} />;
    case "timeline":
      return <Timeline title={scene.title} items={scene.items || []} />;
    case "imgOverlay":
      return (
        <OverlayScene
          src={scene.src || ""}
          clip={scene.clip}
          clipFrames={scene.clipFrames}
          elements={scene.elements || []}
          darken={scene.darken !== false}
        />
      );
    case "shot":
      return (
        <ShotScene
          src={scene.src || ""}
          clip={scene.clip}
          clipFrames={scene.clipFrames}
          speaker={scene.speaker}
          camera={scene.camera}
          elements={scene.elements || []}
        />
      );
    case "quad":
      return <Quad title={scene.title} items={(scene as any).items || (scene as any).columns || []} />;
    default:
      return <Title title={scene.title} subtitle={scene.subtitle} />;
  }
};

export const MainVideo: React.FC<MainProps> = ({ scenes }) => {
  let frameCursor = 0;
  return (
    <AbsoluteFill>
      <Background />
      <Series>
        {scenes.map((scene, i) => {
          const from = frameCursor;
          frameCursor += scene.durationInFrames;
          return (
            <Series.Sequence
              key={i}
              durationInFrames={scene.durationInFrames}
              offset={0}
            >
              <AbsoluteFill>
                <RenderScene scene={scene} index={i} total={scenes.length} />
                {scene.audio ? (
                  <Audio src={staticFile(scene.audio)} startFrom={0} />
                ) : null}
              </AbsoluteFill>
              {/* 右下角进度提示 */}
              <div
                style={{
                  position: "absolute",
                  right: 60,
                  bottom: 40,
                  color: "#5B6B8C",
                  fontFamily: "'Cascadia Code', monospace",
                  fontSize: 20,
                  letterSpacing: 2,
                }}
              >
                {String(i + 1).padStart(2, "0")} / {String(scenes.length).padStart(2, "0")}
              </div>
              {/* 底部细进度条 */}
              <div
                style={{
                  position: "absolute",
                  left: 60,
                  right: 60,
                  bottom: 66,
                  height: 3,
                  background: "rgba(255,255,255,0.08)",
                  borderRadius: 2,
                }}
              >
                <div
                  style={{
                    width: `${((i + 1) / scenes.length) * 100}%`,
                    height: "100%",
                    background: "linear-gradient(90deg,#4F8CFF,#22D3A6)",
                    borderRadius: 2,
                  }}
                />
              </div>
            </Series.Sequence>
          );
        })}
      </Series>
    </AbsoluteFill>
  );
};
