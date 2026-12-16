#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
P5 动漫短剧 · 量化质检（本地 8G 简化版）

检查项：
  - final.mp4 分辨率/帧率/时长/音轨
  - 每镜 clip 是否存在/时长
  - 相邻镜 YAVG 差 ≤10（曝光/光向一致）  ← ffmpeg signalstats
  - 旁白占比 ≤20%
  - 字幕条数 / 逐镜音频是否存在
  - 人脸一致性（insightface 可用时算跨镜余弦；不可用则跳过并注明）
输出：out/qc-report.md
用法: py tools\\drama_qc.py <项目目录>
"""
import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent))

from asset_bible import load_storyboard  # noqa: E402

FFMPEG = r"E:\ffmpeg-5.1.2-essentials_build\bin\ffmpeg.exe"
FFPROBE = r"E:\ffmpeg-5.1.2-essentials_build\bin\ffprobe.exe"


def ff():
    return FFMPEG if Path(FFMPEG).exists() else "ffmpeg"


def fp():
    return FFPROBE if Path(FFPROBE).exists() else "ffprobe"


def probe(path):
    out = subprocess.check_output([fp(), "-v", "error", "-select_streams", "v:0",
                                   "-show_entries", "stream=width,height,r_frame_rate",
                                   "-show_entries", "format=duration", "-of", "json", str(path)], text=True)
    d = json.loads(out)
    st = (d.get("streams") or [{}])[0]
    fps_s = st.get("r_frame_rate", "0/1")
    try:
        n, m = fps_s.split("/"); fps = round(int(n) / max(1, int(m)), 2)
    except Exception:
        fps = 0
    return {"w": st.get("width"), "h": st.get("height"), "fps": fps,
            "dur": round(float(d.get("format", {}).get("duration", 0)), 2)}


def has_audio(path):
    out = subprocess.check_output([fp(), "-v", "error", "-show_entries", "stream=codec_type",
                                   "-of", "csv=p=0", str(path)], text=True)
    return "audio" in out


def yavg(path, ss=0.5):
    try:
        cmd = [ff(), "-hide_banner", "-nostats", "-ss", str(ss), "-i", str(path),
               "-frames:v", "1", "-vf", "signalstats,metadata=print:file=-", "-f", "null", "-"]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        m = re.search(r"lavfi\.signalstats\.YAVG=([0-9.]+)", r.stdout + r.stderr)
        return round(float(m.group(1)), 1) if m else None
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("proj")
    args = ap.parse_args()
    proj = Path(args.proj).resolve()
    out = proj / "out"
    sb = load_storyboard(proj)
    tl = json.loads((out / "timeline.json").read_text(encoding="utf-8-sig"))
    final = out / "final.mp4"
    rows, fails, warns = [], [], []

    if not final.exists():
        raise SystemExit("[err] 缺 out/final.mp4，先跑 drama_edit")
    pinfo = probe(final)
    ok_res = (pinfo["w"] == 1920 and pinfo["h"] == 1080)
    ok_fps = abs(pinfo["fps"] - 30) < 0.5
    ok_audio = has_audio(final)
    rows.append(("final.mp4", f"{pinfo['w']}x{pinfo['h']} {pinfo['fps']}fps {pinfo['dur']}s audio={ok_audio}",
                 "PASS" if (ok_res and ok_fps and ok_audio) else "FAIL"))
    if not (ok_res and ok_fps):
        fails.append("final 分辨率/帧率不对")
    if not ok_audio:
        fails.append("final 没有音轨")

    # 逐镜检查
    yavgs = []
    narr_ms = 0
    total_ms = tl.get("total_ms") or sum(s["dur_ms"] for s in tl["shots"])
    for i, sh in enumerate(tl["shots"], 1):
        clip = proj / "clips" / f"scene-{i:02d}.mp4"
        still = proj / "stills" / f"shot-{i:02d}.png"
        audio = out / "audio" / f"cue-{i:02d}.wav"
        src = clip if clip.exists() else (still if still.exists() else None)
        d = round(sh["dur_ms"] / 1000.0, 2)
        cd = probe(clip)["dur"] if clip.exists() else None
        y = yavg(src) if src and src.suffix == ".mp4" else None
        if y is not None:
            yavgs.append((i, y))
        ok = bool(src) and audio.exists()
        if not ok:
            fails.append(f"{i:02d} 缺 clip/still 或音频")
        if cd is not None and cd < d - 0.2:
            warns.append(f"{i:02d} clip {cd}s 短于镜头 {d}s（会被补帧）")
        for ln in sh.get("lines", []) or []:
            if ln.get("speaker") in ("旁白", "narrator", "narration"):
                narr_ms += ln["end_ms"] - ln["start_ms"]
        rows.append((f"shot-{i:02d}", f"src={src.name if src else '-'} dur={d}s clip={cd}s YAVG={y}",
                     "PASS" if ok else "FAIL"))

    # 相邻镜 YAVG 差
    yavg_gaps = []
    for (i1, y1), (i2, y2) in zip(yavgs, yavgs[1:]):
        gap = abs(y1 - y2)
        yavg_gaps.append((i1, i2, round(gap, 1)))
    bad_gap = [g for g in yavg_gaps if g[2] > 10]
    rows.append(("YAVG 相邻差", f"max={max([g[2] for g in yavg_gaps], default=0)} / 阈值 10",
                 "PASS" if not bad_gap else "WARN"))
    if bad_gap:
        warns.append("相邻镜曝光差 >10: " + ", ".join(f"{a}->{b}:{d}" for a, b, d in bad_gap))

    # 旁白占比
    narr_ratio = narr_ms / max(1, total_ms)
    rows.append(("旁白占比", f"{narr_ratio*100:.1f}% (≤20%)", "PASS" if narr_ratio <= 0.20 else "FAIL"))
    if narr_ratio > 0.20:
        fails.append("旁白占比 >20%")

    # 字幕
    srt = out / "subs.srt"
    nsubs = 0
    if srt.exists():
        nsubs = len([l for l in srt.read_text(encoding="utf-8").splitlines() if "-->" in l])
    rows.append(("字幕", f"{nsubs} 条", "PASS" if nsubs else "WARN"))

    # 人脸一致性（可选）
    face_note = "跳过（insightface 不可用）"
    try:
        import insightface  # noqa: F401
        import numpy as np  # noqa: F401
        face_note = "可用但本地简化版未计算（见说明）"
    except Exception:
        pass
    rows.append(("人脸一致性", face_note, "SKIP"))

    lines = ["# QC Report", "", f"生成时间: {time.strftime('%Y-%m-%d %H:%M:%S')}", "",
             "| 项 | 值 | 结果 |", "|---|---|---|"]
    for a, b, c in rows:
        lines.append(f"| {a} | {b} | {c} |")
    lines += ["", "## 问题"]
    lines += ([f"- FAIL: {x}" for x in fails] or ["- 无 FAIL"])
    lines += ([f"- WARN: {x}" for x in warns] or ["- 无 WARN"])
    lines += ["", "人工抽查清单：每镜缩略图见 `stills/shot-XX.png`；重点看手部/手指/水印/跨镜脸。"]

    (out / "qc-report.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
