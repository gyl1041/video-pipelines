#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""视频质检：时长对账 / 抽帧 / 空白检测 / 拼版
用法: py tools\qc.py projects\intro\demo\out\final.mp4
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

FFMPEG = Path(r"E:\ffmpeg-5.1.2-essentials_build\bin\ffmpeg.exe")
FFPROBE = Path(r"E:\ffmpeg-5.1.2-essentials_build\bin\ffprobe.exe")

def probe_dur(p):
    out = subprocess.run([str(FFPROBE), "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=noprint_wrappers=1:nokey=1", str(p)],
                         capture_output=True, text=True).stdout.strip()
    return float(out) if out else 0.0

def main():
    video = Path(sys.argv[1]).resolve()
    out_dir = video.parent
    dur = probe_dur(video)
    report = {"video": str(video), "duration": round(dur, 2), "warnings": []}

    props_p = out_dir / "props.json"
    if props_p.exists():
        try:
            pr = json.loads(props_p.read_text(encoding="utf-8"))
            expect = sum(x["durationInFrames"] for x in pr["scenes"]) / pr.get("fps", 30)
            report["expected"] = round(expect, 2)
            if abs(dur - expect) > 0.6:
                report["warnings"].append(f"时长与 props 不符 {dur-expect:+.2f}s")
            cues_p = None
        except Exception:
            cues_p = out_dir / "cues.json"
    else:
        cues_p = out_dir / "cues.json"
    if cues_p and cues_p.exists():
        cues = json.loads(cues_p.read_text(encoding="utf-8"))
        expect = cues[-1]["end"] / 1000 + 0.3
        report["audio_expected"] = round(expect, 2)
        if abs(dur - expect) > 1.0:
            report["warnings"].append(f"时长偏差 {dur-expect:+.2f}s（视频 {dur:.1f}s / 配音 {expect:.1f}s）")

    # 抽帧
    tmp = video.parent / "_tmp" / "qc"
    tmp.mkdir(parents=True, exist_ok=True)
    shots = []
    fracs = [0.05, 0.25, 0.45, 0.65, 0.85, 0.97]
    for i, f in enumerate(fracs):
        p = tmp / f"f{i}.png"
        subprocess.run([str(FFMPEG), "-y", "-v", "error", "-ss", f"{dur*f:.2f}",
                        "-i", str(video), "-frames:v", "1", str(p)], check=False)
        if p.exists():
            shots.append(p)

    try:
        from PIL import Image, ImageStat
        stats = []
        for p in shots:
            im = Image.open(p).convert("RGB")
            st = ImageStat.Stat(im)
            var = sum(st.stddev) / 3
            stats.append({"frame": p.name, "stddev": round(var, 1)})
            if var < 3:
                report["warnings"].append(f"{p.name} 近乎纯色（stddev={var:.1f}）")
        report["frames"] = stats
        if shots:
            cols = 3
            rows = (len(shots) + cols - 1) // cols
            tw, th = 640, 360
            sheet = Image.new("RGB", (cols * tw, rows * th), "white")
            for i, p in enumerate(shots):
                im = Image.open(p).convert("RGB").resize((tw, th))
                sheet.paste(im, ((i % cols) * tw, (i // cols) * th))
            sheet_p = out_dir / "qc-sheet.png"
            sheet.save(sheet_p)
            report["sheet"] = str(sheet_p)
    except Exception as e:
        report["warnings"].append(f"抽帧检查异常: {e}")

    report["ok"] = not report["warnings"]
    (out_dir / "qc.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[qc] {'PASS' if report['ok'] else 'WARN'} 时长 {dur:.1f}s")
    for w in report["warnings"]:
        print(f"[qc] ! {w}")
    if report.get("sheet"):
        print(f"[qc] 拼版 {report['sheet']}")

if __name__ == "__main__":
    main()
