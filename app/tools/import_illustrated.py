#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
把一个"每句一图 + 逐句配音"的项目导入 AutoVideo：
  py tools\import_illustrated.py --src E:\whiteboard\projects\yijing3 --dst projects\yijing3v --name yijing3
生成 dst\video.json（image 场景）+ dst\out\audio\cue-XX.wav + dst\out\cues.json，
之后用 --no-tts 直接渲染，无需重新配音。
"""
import os
import argparse
import json
import shutil
import wave
from pathlib import Path

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
GAP_MS = 150
MOTIONS = ["zoomIn", "panRight", "zoomOut", "panLeft", "zoomIn", "panUp"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--dst", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--title", default="")
    args = ap.parse_args()

    src = Path(args.src)
    dst = (ROOT / args.dst).resolve()
    dst.mkdir(parents=True, exist_ok=True)
    (dst / "out" / "audio").mkdir(parents=True, exist_ok=True)
    pub = ROOT / "public" / "images" / args.name
    pub.mkdir(parents=True, exist_ok=True)

    lines = [ln.strip() for ln in (src / "script.txt").read_text(encoding="utf-8").splitlines() if ln.strip()]
    wavs = sorted((src / "audio").glob("cue-*.wav"))
    imgs = sorted((src / "images").glob("scene-*.png"))
    imgs = [p for p in imgs if ".annotation" not in p.name]
    n = min(len(lines), len(wavs), len(imgs))
    print(f"[import] lines={len(lines)} wavs={len(wavs)} images={len(imgs)} -> use {n}")

    cues, scenes = [], []
    t = 0
    for i in range(n):
        wav = wavs[i]
        with wave.open(str(wav)) as w:
            dur = int(w.getnframes() / w.getframerate() * 1000)
        cues.append({"i": i + 1, "text": lines[i], "start": t, "end": t + dur, "dur": dur})
        t += dur + GAP_MS

        img_name = f"scene-{i+1:02d}.png"
        shutil.copyfile(imgs[i], pub / img_name)
        shutil.copyfile(wav, dst / "out" / "audio" / f"cue-{i+1:02d}.wav")
        scenes.append({
            "type": "image",
            "narration": lines[i],
            "src": f"images/{args.name}/{img_name}",
            "motion": MOTIONS[i % len(MOTIONS)],
        })

    (dst / "out" / "cues.json").write_text(
        json.dumps(cues, ensure_ascii=False, indent=1), encoding="utf-8")

    cfg = {
        "title": args.title or args.name,
        "voice": "jingjing",
        "speed": 1.0,
        "fps": 30,
        "gap_ms": GAP_MS,
        "scenes": scenes,
    }
    (dst / "video.json").write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[import] 完成：{dst}\n  总长 {t/1000:.1f}s，{n} 幕")


if __name__ == "__main__":
    main()
