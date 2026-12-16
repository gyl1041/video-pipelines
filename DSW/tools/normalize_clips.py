#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""normalize_clips.py — 把所有镜头片段统一到项目帧率（默认 30fps）。

短剧流水线里 i2v 是 30fps、LatentSync 是 25fps。直接拼进 Remotion 的 30fps
时间轴会出现重复帧/轻微顿挫，QC 也会报「帧率不统一」。本脚本只重编码
帧率不一致的片段（fps 滤镜，不插帧，避免扩散画面插帧产生鬼影），
并同步回写 video.json 的 clipFps / clipFrames。

用法:
  python tools/normalize_clips.py <video.json> [--fps 30] [--only 1,3]
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
PUBLIC = ROOT / "public"
FFMPEG = os.environ.get("FFMPEG") or "ffmpeg"
FFPROBE = os.environ.get("FFPROBE") or "ffprobe"


def log(m):
    print(f"[norm] {m}", flush=True)


def probe(path):
    out = subprocess.check_output([
        FFPROBE, "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=r_frame_rate,nb_frames,width,height,duration",
        "-of", "json", str(path)], text=True)
    s = json.loads(out)["streams"][0]
    num, den = s.get("r_frame_rate", "30/1").split("/")
    fps = float(num) / float(den or 1)
    dur = float(s.get("duration") or 0)
    if dur <= 0 and s.get("nb_frames"):
        dur = int(s["nb_frames"]) / fps if fps else 0
    return fps, dur, int(s.get("width") or 0), int(s.get("height") or 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--only", default="")
    ap.add_argument("--interp", action="store_true",
                    help="帧率不一致时用光流补帧(minterpolate)而不是重复帧；"
                         "短剧交付默认开启：25fps 口型片段直接重复帧到 30fps 会有 5:6 顿挫"
                    )
    args = ap.parse_args()
    only = {int(x) for x in args.only.split(",") if x.strip().isdigit()}

    vj = Path(args.video).resolve()
    cfg = json.loads(vj.read_text(encoding="utf-8-sig"))
    target = int(args.fps)

    changed = skipped = failed = 0
    for i, sc in enumerate(cfg.get("scenes", []), 1):
        if only and i not in only:
            continue
        rel = sc.get("clip")
        if not rel:
            continue
        clip = PUBLIC / str(rel).replace("\\", "/")
        if not clip.exists():
            log(f"{i:02d} 缺片段 {clip}")
            failed += 1
            continue
        try:
            fps, dur, w, h = probe(clip)
        except Exception as e:
            log(f"{i:02d} 探测失败 {e}")
            failed += 1
            continue
        if not dur or not fps:
            log(f"{i:02d} 时长为 0，跳过")
            failed += 1
            continue

        if abs(fps - target) < 0.05:
            sc["clipFps"] = target
            sc["clipFrames"] = int(round(dur * target))
            skipped += 1
            continue

        tmp = clip.with_name(clip.stem + f".norm{target}.mp4")
        if args.interp and target > fps:
            vf = (f"minterpolate=fps={target}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1,"
                  f"scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1")
        else:
            vf = f"fps={target},scale=trunc(iw/2)*2:trunc(ih/2)*2,setsar=1"
        cmd = [FFMPEG, "-y", "-v", "error", "-i", str(clip), "-vf", vf,
               "-c:v", "libx264", "-preset", "medium", "-crf", "16",
               "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", str(tmp)]
        log(f"{i:02d} {fps:g}fps -> {target}fps  {clip.name}"
            f"{' (光流补帧)' if args.interp and target > fps else ''}")
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0 or not tmp.exists() or tmp.stat().st_size < 10000:
            log(f"{i:02d} 失败: {r.stderr[-400:]}")
            try:
                tmp.unlink()
            except OSError:
                pass
            failed += 1
            continue
        os.replace(tmp, clip)
        nfps, ndur, _, _ = probe(clip)
        sc["clipFps"] = target
        sc["clipFrames"] = int(round(ndur * target))
        changed += 1
        log(f"{i:02d} OK  {ndur:.2f}s @{nfps:g}fps -> {sc['clipFrames']} 帧")

    vj.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"完成：重编码 {changed}，已是 {target}fps {skipped}，失败 {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
