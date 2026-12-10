import React from "react";
import { useCurrentFrame } from "remotion";
import { flat, prog, easings, clamp01 } from "../flat/theme";

export type Hex = number[]; // 6 位，自下而上，1=阳 0=阴

/** 单个卦画（SVG），支持逐爻绘制与 阳<->阴 形变 */
export const Hexagram: React.FC<{
  bits: Hex;
  toBits?: Hex; // 若有，则在 flipStart 之后逐爻形变
  flipStart?: number;
  size?: number; // 单元宽
  color?: string;
  drawStart?: number; // 逐爻绘制起点（帧）
  drawStep?: number;
  showIndex?: boolean;
}> = ({
  bits,
  toBits,
  flipStart = 99999,
  size = 420,
  color = flat.ink,
  drawStart = 0,
  drawStep = 9,
  showIndex = false,
}) => {
  const frame = useCurrentFrame();
  const unit = size / 6;
  const lineH = Math.max(8, unit * 0.42);
  const gapY = unit * 0.55;

  return (
    <svg
      width={size * 0.58}
      height={unit * 6 + gapY}
      viewBox={`0 0 ${size * 0.58} ${unit * 6 + gapY}`}
      style={{ overflow: "visible" }}
    >
      {Array.from({ length: 6 }).map((_, i) => {
        // i=0 为最下爻
        const from = bits[i] ? 0 : 0.22; // 阴: 中间缺口比例
        const to = toBits ? (toBits[i] ? 0 : 0.22) : from;
        const fp = toBits ? easings.inOut(prog(frame, flipStart + i * 6, 16)) : 0;
        const gapRatio = from + (to - from) * fp;
        const draw = clamp01(prog(frame, drawStart + i * drawStep, 12));
        const w = size * 0.58 * draw;
        const y = unit * (5 - i) + gapY / 2;
        const cx = (size * 0.58) / 2;
        const gapW = w * gapRatio;
        const half = (w - gapW) / 2;
        return (
          <g key={i}>
            {gapW < 1 ? (
              <rect
                x={cx - w / 2}
                y={y}
                width={Math.max(0.01, w)}
                height={lineH}
                rx={lineH / 2}
                fill={color}
              />
            ) : (
              <>
                <rect
                  x={cx - gapW / 2 - half}
                  y={y}
                  width={Math.max(0.01, half)}
                  height={lineH}
                  rx={lineH / 2}
                  fill={color}
                />
                <rect
                  x={cx + gapW / 2}
                  y={y}
                  width={Math.max(0.01, half)}
                  height={lineH}
                  rx={lineH / 2}
                  fill={color}
                />
              </>
            )}
          </g>
        );
      })}
      {showIndex ? null : null}
    </svg>
  );
};
