// 全局设计系统：暗色科技风（改这里统一改风格）
export const theme = {
  bg: "#0B1020",
  bgGrad: "radial-gradient(1200px 800px at 20% 0%, #16204A 0%, #0B1020 55%, #070A14 100%)",
  fg: "#E8EEFF",
  dim: "#93A3C4",
  accent: "#4F8CFF",
  accent2: "#22D3A6",
  warn: "#FFB020",
  danger: "#FF5C7A",
  fontFamily:
    '"Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", sans-serif',
  mono: '"Cascadia Code", "Consolas", monospace',
};

export const fadeUp = (frame: number, start: number, dur = 20, dy = 30) => {
  const p = Math.min(1, Math.max(0, (frame - start) / dur));
  const e = 1 - Math.pow(1 - p, 3); // easeOutCubic
  return { opacity: e, transform: `translateY(${(1 - e) * dy}px)` };
};
