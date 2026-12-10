// 扁平风设计系统（浅色底、几何形状、粗描边、亮色点缀）
export const flat = {
  bg: "#F7F8FA",
  bg2: "#EEF1F6",
  ink: "#111827",
  sub: "#6B7280",
  line: "#111827",
  blue: "#2F6BFF",
  orange: "#FF6B35",
  green: "#00C2A8",
  yellow: "#FFC53D",
  purple: "#8B5CF6",
  radius: 18,
  font: '"Microsoft YaHei","PingFang SC","Noto Sans CJK SC",sans-serif',
};

export const easings = {
  out: (p: number) => 1 - Math.pow(1 - p, 3),
  inOut: (p: number) => (p < 0.5 ? 2 * p * p : 1 - Math.pow(-2 * p + 2, 2) / 2),
};

export const clamp01 = (v: number) => Math.max(0, Math.min(1, v));

export const prog = (frame: number, start: number, dur: number) =>
  clamp01((frame - start) / Math.max(1, dur));
