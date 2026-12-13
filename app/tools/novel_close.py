#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""每集完成后回写 series.json（episodes + 参数快照）
用法: py tools\novel_close.py projects\novel\changye\ep01
"""
import os
import hashlib
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
FFPROBE = Path((os.environ.get("FFPROBE") or "ffprobe"))
sys.stdout.reconfigure(encoding="utf-8")


def dur(p: Path) -> float:
    try:
        out = subprocess.run([str(FFPROBE), "-v", "error", "-show_entries", "format=duration",
                              "-of", "default=noprint_wrappers=1:nokey=1", str(p)],
                             capture_output=True, text=True).stdout.strip()
        return round(float(out), 1)
    except Exception:
        return 0.0


def main():
    ep_dir = Path(sys.argv[1]).resolve()
    series_p = ep_dir.parent / "series.json"
    series = json.loads(series_p.read_text(encoding="utf-8-sig"))
    video = json.loads((ep_dir / "video.json").read_text(encoding="utf-8-sig"))
    final = ep_dir / "out" / "final.mp4"
    ep_no = 1
    shots_p = ep_dir / "shots.json"
    if shots_p.exists():
        ep_no = json.loads(shots_p.read_text(encoding="utf-8-sig")).get("episode", 1)

    h = hashlib.sha1()
    for f in sorted((ep_dir / "out" / "audio").glob("*.wav")):
        h.update(f.read_bytes())
    rec = {
        "ep": ep_no,
        "title": series.get("series", ep_dir.parent.name),
        "duration": dur(final),
        "shots": len(video["scenes"]),
        "final": str(final.relative_to(ROOT)).replace("\\", "/"),
        "audio_hash": "sha1:" + h.hexdigest()[:12],
        "style_snapshot": series.get("style", {}),
        "characters_used": sorted({s.get("speaker") for s in video["scenes"] if s.get("speaker")} - {None}),
        "created": str(date.today()),
    }
    eps = [e for e in series.get("episodes", []) if e.get("ep") != ep_no]
    eps.append(rec)
    series["episodes"] = sorted(eps, key=lambda e: e["ep"])
    series_p.write_text(json.dumps(series, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[close] ep{ep_no} 写入 {series_p.name}：{rec['duration']}s / {rec['shots']} 镜")


if __name__ == "__main__":
    main()
