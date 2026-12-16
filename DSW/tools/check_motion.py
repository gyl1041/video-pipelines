#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""动态完整性质检：拦截「静帧冒充镜头」。

背景（2026-12-14 第九特区 ep01 踩坑）：
i2v_gen 旧逻辑把所有无 cast 的道具/空镜自动降级成「静帧 + 缓慢推近」（zoompan）。
ep01 19 镜里有 6 镜是静帧，占全片约 38%，且正好是「人群一拥而上」「孩子跌出栏杆」
这类最需要动感的镜头，拼起来割裂感非常明显。用户明确要求：以后从流程上避免。

规则：每个 scene 的 clip 必须有真实的帧间运动；静帧总时长占比超过阈值即判失败。

用法:
  python tools/check_motion.py <ep01>/video.json
  python tools/check_motion.py <video.json> --max-static-share 0.10 --min-diff 0.8
  python tools/check_motion.py <video.json> --warn-only      # 只报告不失败

判定：320x176 灰度相邻帧平均绝对差的中位数 < --min-diff 视为静帧。
实测参考：真 i2v 镜头中位差 3.8~14；静帧+压缩噪声 0.01~0.2。
"""
import argparse
import json
import os
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
PUBLIC = ROOT / "public"


def clip_motion(path):
    """返回 (median, p99) 相邻帧灰度平均绝对差。
    固定机位对白镜（FLF 锁死背景，只有嘴/眼/手指在动）中位数会很低，
    但 p99 仍明显高于纯静帧压缩噪声（<0.3）；两者都低于阈值才算静帧。"""
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return None
    prev = None
    diffs = []
    while True:
        ok, img = cap.read()
        if not ok:
            break
        g = cv2.cvtColor(cv2.resize(img, (320, 176)), cv2.COLOR_BGR2GRAY).astype(np.float32)
        if prev is not None:
            diffs.append(float(np.abs(g - prev).mean()))
        prev = g
    cap.release()
    if not diffs:
        return None
    return float(np.median(diffs)), float(np.percentile(diffs, 99))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config", help="video.json")
    ap.add_argument("--max-static-share", type=float, default=0.10,
                    help="静帧时长占比上限（默认 0.10）")
    ap.add_argument("--min-diff", type=float, default=0.8,
                    help="帧间中位差低于此值判为静帧（默认 0.8）")
    ap.add_argument("--warn-only", action="store_true", help="只报告，不返回失败码")
    a = ap.parse_args()

    cfg_path = Path(a.config).resolve()
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    scenes = cfg.get("scenes") or cfg.get("shots") or []
    total = 0.0
    static = []
    rows = []
    for i, sc in enumerate(scenes, 1):
        clip = sc.get("clip")
        if not clip:
            continue
        p = PUBLIC / str(clip).replace("\\", "/")
        dur = float(sc.get("clipFrames") or 0) / float(sc.get("clipFps") or 30)
        if dur <= 0:
            dur = 1.0
        total += dur
        if not p.exists():
            rows.append((i, dur, None, "缺文件", None))
            continue
        mo = clip_motion(p)
        if mo is None:
            rows.append((i, dur, None, "读不出帧", None))
            continue
        med, p99 = mo
        is_static = med < a.min_diff and p99 < a.min_diff
        if is_static:
            static.append((i, dur, med))
        rows.append((i, dur, med, "静帧" if is_static else "动态", p99))

    print("[motion] 镜头运动检查")
    for i, dur, med, tag, p99 in rows:
        val = f"{med:6.2f}" if med is not None else "  --  "
        val2 = f"{p99:6.2f}" if p99 is not None else "  --  "
        print(f"  {i:02d}  {dur:5.2f}s  med_diff={val}  p99={val2}  {tag}")

    static_dur = sum(d for _, d, _ in static)
    share = (static_dur / total) if total > 0 else 0.0
    print(f"[motion] 静帧 {len(static)} 镜 / {static_dur:.2f}s，占比 {share * 100:.1f}% "
          f"（上限 {a.max_static_share * 100:.0f}%）")
    if static:
        print("[motion] 静帧镜头: " + ", ".join(f"{i:02d}" for i, _, _ in static))
    bad = share > a.max_static_share + 1e-9
    if bad:
        print("[motion] FAIL：静帧占比超限。请对这些镜头跑 i2v_gen（去掉 still 标记 / 不要用 --still-props），"
              "再走 lipsync/face/upscale/render。")
        if not a.warn_only:
            sys.exit(1)
    else:
        print("[motion] OK")


if __name__ == "__main__":
    main()
