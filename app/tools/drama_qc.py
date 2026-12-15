#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T11 drama_anime 质检 → out/qc-report.md
- 跨镜人脸 embedding 余弦 ≥0.55
- 同场相邻镜关键帧 CLIP ≥0.75
- 相邻镜 YAVG 差 ≤10（ffmpeg signalstats）
- 口型偏移 ≤100ms；旁白占比 ≤20%
- 每镜缩略图 + 时长/分辨率/帧率/文件大小
"""
import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import drama_comfy as dc  # noqa: E402
import asset_bible as ab  # noqa: E402
import drama_metrics as dm  # noqa: E402
import pro_canvas as pc  # noqa: E402

FFMPEG = os.environ.get("FFMPEG") or "ffmpeg"
FFPROBE = os.environ.get("FFPROBE") or "ffprobe"


def _probe(path):
    out = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0",
                          "-show_entries", "stream=width,height,r_frame_rate,codec_name,pix_fmt",
                          "-show_entries", "format=duration,size", "-of", "json", str(path)],
                         capture_output=True, text=True).stdout
    d = json.loads(out or "{}")
    st = (d.get("streams") or [{}])[0]
    fm = d.get("format") or {}
    return {
        "width": st.get("width"), "height": st.get("height"),
        "fps": st.get("r_frame_rate"), "codec": st.get("codec_name"),
        "pix_fmt": st.get("pix_fmt"),
        "duration": round(float(fm.get("duration") or 0), 3),
        "size_mb": round(float(fm.get("size") or 0) / 1e6, 2),
    }


def _thumbs(final, ep_dir, timeline):
    outd = ep_dir / "out" / "qc_thumbs"
    outd.mkdir(parents=True, exist_ok=True)
    paths = []
    for ts in timeline.get("shots") or []:
        sid = str(ts.get("id"))
        mid = float(ts.get("start", 0)) + float(ts.get("duration", 0)) / 2.0
        p = outd / f"{sid}.jpg"
        subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-ss", f"{mid:.2f}", "-i", str(final),
                        "-frames:v", "1", "-q:v", "2", str(p)], check=False)
        if p.is_file():
            paths.append(str(p.relative_to(ep_dir.parent.parent.parent)) if False else str(p))
    return paths


def run(storyboard_path, final=None):
    sb_path = Path(storyboard_path).resolve()
    ep_dir = sb_path.parent
    final = Path(final).resolve() if final else (ep_dir / "out" / "final.mp4")
    sb, shots = ab.load_storyboard(sb_path)
    timeline = json.loads((ep_dir / "audio" / "timeline.json").read_text(encoding="utf-8"))
    shot_by_id = {str(s.get("id")): s for s in shots}
    tl_shots = timeline.get("shots") or []
    out_dir = ep_dir / "out"
    out_dir.mkdir(parents=True, exist_ok=True)

    checks = []  # (item, value, threshold, pass)

    # 1) 跨镜人脸余弦（关键帧 insighface，取同角色跨镜最近正面脸）
    try:
        embs = {}
        for sid in [str(s.get("id")) for s in shots if (s.get("chars") or [])]:
            fp = ep_dir / "shots" / sid / "first.png"
            if fp.is_file():
                fs = dm.face_embeds(str(fp))
                if fs:
                    embs[sid] = fs[0]["emb"]
        pair_vals = []
        ids = sorted(embs)
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                pair_vals.append(float(dm.face_cos(embs[ids[i]], embs[ids[j]])))
        fmin = min(pair_vals) if pair_vals else 0.0
        fmean = sum(pair_vals) / len(pair_vals) if pair_vals else 0.0
        checks.append(("跨镜人脸 embedding 余弦 (min/mean)",
                       f"{fmin:.3f} / {fmean:.3f} (n={len(embs)} 镜, {len(pair_vals)} 对)", "≥0.55", fmin >= 0.55))
    except Exception as e:
        checks.append(("跨镜人脸 embedding 余弦", f"error: {e}", "≥0.55", False))

    # 2) 同场相邻镜 CLIP
    qcp = ep_dir / "shots" / "keyframes_qc.json"
    kq = json.loads(qcp.read_text(encoding="utf-8")) if qcp.is_file() else {}
    adj = kq.get("adjacent") or []
    if adj:
        amin = min(float(x["cosine"]) for x in adj)
        checks.append(("同场相邻镜 CLIP (min)", f"{amin:.3f} (n={len(adj)} 对)", "≥0.75", amin >= 0.75))
    else:
        checks.append(("同场相邻镜 CLIP (min)", "n/a", "≥0.75", False))

    # 3) 相邻镜 YAVG 差
    yvals = {}
    for ts in tl_shots:
        sid = str(ts.get("id"))
        vals = dm.yavg_of_video(final, float(ts.get("start", 0)), float(ts.get("duration", 0)))
        yvals[sid] = round(sum(vals) / len(vals), 2) if vals else None
    ydiffs = []
    for i in range(len(tl_shots) - 1):
        a = str(tl_shots[i].get("id")); b = str(tl_shots[i + 1].get("id"))
        if yvals.get(a) is not None and yvals.get(b) is not None:
            ydiffs.append((a, b, round(abs(yvals[a] - yvals[b]), 2)))
    ymax = max((x[2] for x in ydiffs), default=999.0)
    checks.append(("相邻镜 YAVG 差 (max)", f"{ymax:.2f} " + ", ".join(f"{a}-{b}:{d}" for a, b, d in ydiffs),
                   "≤10", ymax <= 10.0))

    # 4) 口型偏移
    offs = []
    for sid, sh in shot_by_id.items():
        if sh.get("lip_offset_ms") is not None:
            offs.append((sid, float(sh["lip_offset_ms"])))
    dcp = ep_dir / "dc_meta.json"
    if dcp.is_file():
        try:
            for sid, m in json.loads(dcp.read_text(encoding="utf-8")).items():
                o = (m.get("latentsync") or {}).get("offset_ms")
                if o is not None:
                    offs.append((sid, float(o)))
        except Exception:
            pass
    omax = max((abs(v) for _, v in offs), default=0.0)
    checks.append(("口型偏移 (max)", f"{omax:.0f}ms " + (", ".join(f"{s}:{v:.0f}ms" for s, v in offs) or "无口型镜"),
                   "≤100ms", omax <= 100.0))

    # 5) 旁白占比
    nr = float(timeline.get("narration_ratio") or 0.0)
    checks.append(("旁白占比", f"{nr*100:.1f}%", "≤20%", nr <= 0.20))

    # 6) 成片规格（画布跟随 project/storyboard：横屏 1920x1080 / 竖屏 1080x1920，默认 25fps）
    canvas = pc.resolve_canvas(ep_dir, sb)
    exp_w, exp_h, exp_fps = int(canvas["width"]), int(canvas["height"]), int(canvas["fps"])
    info = _probe(final)
    try:
        fr = info["fps"].split("/")
        fpsv = float(fr[0]) / float(fr[1]) if len(fr) == 2 else float(info["fps"])
    except Exception:
        fpsv = 0
    spec_std = f"{exp_w}x{exp_h} {exp_fps}fps h264 yuv420p"
    spec_ok = (info["width"] == exp_w and info["height"] == exp_h and abs(fpsv - exp_fps) < 0.1
               and info["codec"] == "h264" and info["pix_fmt"] == "yuv420p")
    checks.append(("成片规格", f"{info['width']}x{info['height']} {fpsv:.0f}fps {info['codec']} {info['pix_fmt']} "
                              f"{info['duration']:.2f}s {info['size_mb']:.1f}MB", spec_std, spec_ok))
    # 时长（对账 timeline）
    dur_ok = abs(info["duration"] - float(timeline.get("total_duration") or 0)) <= 0.5
    checks.append(("总时长对齐 timeline", f"{info['duration']:.2f}s vs {timeline.get('total_duration')}s",
                   "±0.5s", dur_ok))
    lufs = dm.loudness_lufs(final)
    if lufs is not None:
        checks.append(("成片响度", f"{lufs:.1f} LUFS", "-14±2", abs(lufs + 14) <= 2.0))

    thumbs = _thumbs(final, ep_dir, timeline)
    lines = [f"# QC Report · {sb.get('title') or ep_dir.name}", "",
             f"- 成片: `{final}`",
             f"- 时间: {time.strftime('%Y-%m-%d %H:%M:%S')}", "",
             "## 卡口检查", "",
             "| 检查项 | 实测 | 标准 | 结果 |", "|---|---|---|---|"]
    for name, val, std, ok in checks:
        lines.append(f"| {name} | {val} | {std} | {'PASS' if ok else 'FAIL'} |")
    lines += ["", "## 逐镜 YAVG", ""]
    for ts in tl_shots:
        sid = str(ts.get("id"))
        sh = shot_by_id.get(sid, {})
        lines.append(f"- `{sid}` mode={sh.get('mode')} size={sh.get('shot_size')} dur={ts.get('duration')}s "
                     f"clip={sh.get('clip')} YAVG={yvals.get(sid)}")
    lines += ["", "## 每镜缩略图（人工抽查手部/水印）", ""]
    for p in thumbs:
        lines.append(f"- `{p}`")
    all_ok = all(ok for *_x, ok in checks)
    lines += ["", f"**总体: {'PASS' if all_ok else 'FAIL'}**", ""]
    rp = out_dir / "qc-report.md"
    rp.write_text("\n".join(lines), encoding="utf-8")
    (out_dir / "qc-report.json").write_text(json.dumps(
        {"checks": [{"item": n, "value": v, "standard": s, "pass": bool(o)} for n, v, s, o in checks],
         "thumbs": thumbs, "video": info}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[drama_qc] {rp} -> {'PASS' if all_ok else 'FAIL'}")
    for n, v, s, o in checks:
        print(f"[drama_qc] {'PASS' if o else 'FAIL'} {n}: {v} ({s})")
    return rp


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("storyboard")
    ap.add_argument("--final", default="")
    a = ap.parse_args()
    run(a.storyboard, a.final or None)


if __name__ == "__main__":
    main()
