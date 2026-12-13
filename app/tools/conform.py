# -*- coding: utf-8 -*-
"""把每个镜头的片段长度对齐到台词音频长度（口型以外的镜头也要对齐）。

规则：
  差 <= 0.25s  -> 尾部冻结最后一帧补足（几乎看不出）
  差 >  0.25s  -> 先按 8% 以内慢放（保留运动），剩余再冻结补足
  画面比音频长    -> 直接裁掉尾部

用法: py tools/conform.py <video.json> [--only 1,10,11] [--force]
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = (Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)) / "public"
FP = os.environ.get("FFPROBE") or "ffprobe"
FF = os.environ.get("FFMPEG") or "ffmpeg"
def log(m):
    print(f"[conform] {m}", flush=True)


def dur(p):
    try:
        o = subprocess.check_output([FP, "-v", "error", "-show_entries",
                                     "format=duration", "-of", "default=nw=1:nk=1", str(p)],
                                    text=True)
        return float(o.strip())
    except Exception:
        return -1.0


def conform(clip: Path, target: float):
    d = dur(clip)
    if d <= 0 or target <= 0:
        return False, f"跳过（时长读取失败 {d}/{target}）"
    diff = target - d
    tmp = clip.with_name(clip.stem + ".conf.tmp.mp4")
    if abs(diff) <= 0.04:
        return False, "已对齐"
    if diff < 0:  # 画面长，裁掉
        vf = f"trim=0:{target:.3f},setpts=PTS-STARTPTS"
        cmd = [FF, "-y", "-v", "error", "-i", str(clip), "-vf", vf,
               "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
               "-pix_fmt", "yuv420p", str(tmp)]
    else:
        # 先算慢放比例（最多 8%）
        slow = min(0.08, diff / d) if d > 0 else 0.0
        new_d = d * (1 + slow)
        freeze = max(0.0, target - new_d)
        vf = f"setpts=PTS*{1 + slow:.4f}"
        if freeze > 0.01:
            vf += f",tpad=stop_mode=clone:stop_duration={freeze:.3f}"
        cmd = [FF, "-y", "-v", "error", "-i", str(clip), "-vf", vf,
               "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
               "-pix_fmt", "yuv420p", str(tmp)]
    subprocess.run(cmd, check=True)
    os.replace(tmp, clip)
    nd = dur(clip)
    return True, f"{d:.2f}s -> {nd:.2f}s（目标 {target:.2f}s，慢放 {slow*100:.1f}%）"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--only", default="")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    cfg_path = Path(args.config).resolve()
    ep = cfg_path.parent
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    only = {int(x) for x in args.only.split(",") if x.strip().isdigit()}

    for i, sc in enumerate(cfg.get("scenes", []), 1):
        if only and i not in only:
            continue
        if not sc.get("clip"):
            log(f"{i:02d} 无片段")
            continue
        if sc.get("conformed") and not args.force:
            log(f"{i:02d} 已对齐过，跳过")
            continue
        wav = ep / "out" / "audio" / f"cue-{i:02d}.wav"
        if not wav.exists():
            log(f"{i:02d} 缺音频，跳过")
            continue
        clip = PUBLIC / sc["clip"]
        if not clip.exists():
            log(f"{i:02d} 缺片段文件，跳过")
            continue
        t = dur(wav)
        changed, msg = conform(clip, t)
        log(f"{i:02d} {msg}")
        if changed:
            sc["conformed"] = True
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    log("完成")


if __name__ == "__main__":
    main()
