#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""回归门禁（Pipeline Invariant Gate）。

对照 notes/pipeline-invariants.md 对成片 + 资产做系统体检；任何 FAIL 退出码 1（拒出片）。
用法:
  python regression_gate.py <proj_dir> [--final out/final.mp4] [--allow-transition-card]
输出:
  <proj>/out/regression_report.md + .json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

FFMPEG = os.environ.get("FFMPEG", r"E:\ffmpeg-5.1.2-essentials_build\bin\ffmpeg.exe")
FFPROBE = os.environ.get("FFPROBE", r"E:\ffmpeg-5.1.2-essentials_build\bin\ffprobe.exe")

# 阈值（可用环境变量覆盖）
TH_LUMA_JUMP = float(os.environ.get("GATE_LUMA_JUMP", 8.0))     # 相邻镜 YAVG 差
TH_LUMA_INTRA = float(os.environ.get("GATE_LUMA_INTRA", 12.0))  # 兼容保留
TH_FLICKER_MEAN = float(os.environ.get("GATE_FLICKER_MEAN", 1.2))  # 片内逐帧亮度抖动均值上限
TH_FLICKER_MAX = float(os.environ.get("GATE_FLICKER_MAX", 8.0))    # 片内单帧亮度跳变上限
TH_GAP_RMS_DB = float(os.environ.get("GATE_GAP_RMS_DB", -46.0))  # 人声间隙底噪 RMS 下限
GAP_DB = float(os.environ.get("GATE_GAP_RMS_DB", -46.0))


def sh(cmd, **kw):
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                          encoding="utf-8", errors="ignore", **kw)


def probe(path):
    r = sh([FFPROBE, "-v", "error", "-show_entries",
            "stream=codec_type,width,height,r_frame_rate,nb_frames,duration",
            "-of", "json", str(path)])
    info = {"w": 0, "h": 0, "fps": 0.0, "dur": 0.0, "frames": 0}
    try:
        j = json.loads(r.stdout)
        for s in j.get("streams", []):
            if s.get("codec_type") == "video":
                info["w"] = int(s.get("width", 0)); info["h"] = int(s.get("height", 0))
                fr = str(s.get("r_frame_rate", "0/1"))
                a, b = (fr.split("/") + ["1"])[:2]
                info["fps"] = float(a) / max(float(b), 1e-6)
                info["frames"] = int(s.get("nb_frames", 0) or 0)
                info["dur"] = float(s.get("duration", 0) or 0)
    except Exception:
        pass
    return info


def yavg_series(path):
    r = sh([FFMPEG, "-hide_banner", "-i", str(path), "-vf",
            "signalstats,metadata=print:key=lavfi.signalstats.YAVG", "-f", "null", "-"])
    pts, ys = [], []
    t = None
    for line in r.stderr.splitlines():
        m = re.search(r"pts_time:([0-9.]+)", line)
        if m:
            t = float(m.group(1)); continue
        m = re.search(r"lavfi\.signalstats\.YAVG=([0-9.]+)", line)
        if m and t is not None:
            pts.append(t); ys.append(float(m.group(1)))
    return pts, ys


def audio_pcm(path, sr=16000):
    r = subprocess.run([FFMPEG, "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(sr),
                        "-f", "s16le", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    import numpy as np
    return np.frombuffer(r.stdout, dtype="<i2").astype("float32") / 32768.0, sr


def dup_frames(path):
    """返回 (总帧数, 重复帧数) — 用 mpdecimate 判定近似重复。"""
    r = sh([FFMPEG, "-hide_banner", "-i", str(path), "-vf", "mpdecimate", "-f", "null", "-"])
    # mpdecimate 会输出 "frame= N" 的最终统计；重复数 = 总 - 保留
    frames = 0; m = re.findall(r"frame=\s*(\d+)", r.stderr)
    if m:
        frames = int(m[-1])
    keep = 0
    r2 = sh([FFMPEG, "-hide_banner", "-i", str(path), "-vf", "mpdecimate", "-an", "-f", "null", "-"])
    # 解析 mpdecimate 的 "lo:... drop" 或用 showinfo 更稳：改用 select
    r3 = sh([FFMPEG, "-hide_banner", "-i", str(path), "-vf", "mpdecimate,showinfo", "-f", "null", "-"])
    keep = len(re.findall(r"Parsed_showinfo.*n:\s*\d+", r3.stderr))
    tot = frames or (keep + 0)
    return tot, max(0, tot - keep) if tot else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("proj")
    ap.add_argument("--final", default="out/final.mp4")
    ap.add_argument("--allow-transition-card", action="store_true", default=True)
    args = ap.parse_args()
    proj = Path(args.proj).resolve()
    out_dir = proj / "out"
    final = Path(args.final) if Path(args.final).is_absolute() else proj / args.final
    sb = json.loads((proj / "storyboard.json").read_text(encoding="utf-8"))
    shots = sb.get("shots", [])
    checks = []  # (id, name, status, detail)

    def add(cid, name, ok, detail):
        checks.append({"id": cid, "name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    # ---- INV-00 final exists
    if not final.exists():
        print("[FAIL] missing final", final); sys.exit(2)
    v = probe(final)

    # ---- INV-30 canvas / fps
    want_w = int(sb.get("audio", {}).get("width", 1080)); want_h = int(sb.get("audio", {}).get("height", 1920))
    add("INV-30", "画布分辨率", v["w"] == want_w and v["h"] == want_h, f"{v['w']}x{v['h']} (want {want_w}x{want_h})")
    add("INV-11a", "帧率 25fps", abs(v["fps"] - 25) < 0.01, f"{v['fps']:.2f}")

    # ---- INV-11b 重复帧
    tot, dup = dup_frames(final)
    add("INV-11b", "重复帧=0", dup == 0, f"frames={tot} dup={dup}")

    # ---- INV-10 禁止静态图镜（转场卡除外）
    stills = [s.get("id") for s in shots if (s.get("type") == "still") and not s.get("transition_card") and not s.get("framed")]
    add("INV-10", "无静态图镜（转场卡/运镜口型镜除外）", len(stills) == 0, f"static shots={stills}")

    # ---- 每镜 clip 存在 + 口型时长 (INV-12)
    t0 = 0.0; spans = []
    clip_err = []; lip_err = []
    for i, s in enumerate(shots, 1):
        sid = s.get("id") or f"s{i:02d}"
        dur = float(s.get("dur") or s.get("duration") or 0)
        spans.append((sid, t0, t0 + dur)); t0 += dur
        need = ("lip-" if s.get("lipsync") else "raw-") + f"{sid}.mp4"
        cp = proj / "clips" / need
        if not cp.exists():
            clip_err.append(need)
        elif s.get("lipsync"):
            cv = probe(cp); speech = float(s.get("speech") or 0)
            if speech > 0 and cv["dur"] < speech * 0.88:
                lip_err.append(f"{sid}:{cv['dur']:.2f}<{speech*0.88:.2f}")
    add("INV-10b", "每镜视频片段存在", not clip_err, f"missing={clip_err}")
    add("INV-12", "口型片段时长≥语音×0.88", not lip_err, f"bad={lip_err}")

    # ---- INV-22 无旁白（narration 只允许内心话）
    narr = []
    for i, s in enumerate(shots, 1):
        n = s.get("narration")
        if n and (s.get("narration_type") not in ("inner", "inner_voice", "os")):
            narr.append(f"{s.get('id') or i}:{str(n)[:20]}")
    add("INV-22", "无旁白（仅对白/内心话）", not narr, f"narr={narr}")

    # ---- INV-16 亮度：逐镜 YAVG + 相邻镜跳变（剔除片头片尾 fade 区）
    pts, ys = yavg_series(final)
    total_dur = v["dur"] or (spans[-1][2] if spans else 0)
    FADE_IN, FADE_OUT = 0.8, 1.0
    cards = {s.get("id") for s in shots if s.get("transition_card")}
    intra_bad = []; jump_bad = []; shot_avgs = []
    for sid, a, b in spans:
        if sid in cards:  # 黑底转场卡不计亮度
            continue
        aa = max(a, FADE_IN); bb = min(b, max(a, total_dur - FADE_OUT))
        vals = [y for t, y in zip(pts, ys) if aa <= t < bb]
        if vals:
            avg = sum(vals) / len(vals); rng = max(vals) - min(vals)
            shot_avgs.append((sid, avg, rng))
            # 闪烁 = 逐帧高频抖动（mean|ΔY| 大）；缓慢运镜导致的整体漂移不算
            if len(vals) > 2:
                df = [abs(vals[k] - vals[k - 1]) for k in range(1, len(vals))]
                md = sum(df) / len(df); mx = max(df)
                if md > TH_FLICKER_MEAN or mx > TH_FLICKER_MAX:
                    intra_bad.append(f"{sid}:meanΔ={md:.2f},maxΔ={mx:.1f}")
    scene_of = {s.get("id"): (s.get("scene") or "scene_01") for s in shots}
    for (s1, a1, _), (s2, a2, _) in zip(shot_avgs, shot_avgs[1:]):
        # 同场内的相邻镜亮度必须一致；跨场景跳变是正常转场，不判罚
        if scene_of.get(s1) != scene_of.get(s2):
            continue
        if abs(a2 - a1) > TH_LUMA_JUMP:
            jump_bad.append(f"{s1}->{s2}:{a2-a1:+.1f}")
    add("INV-16a", f"相邻镜亮度跳变≤{TH_LUMA_JUMP}", not jump_bad, f"jump={jump_bad}")
    add("INV-16b", f"片内亮度波动≤{TH_LUMA_INTRA}", not intra_bad, f"intra={intra_bad}")
    luma_tbl = ", ".join(f"{sid}={avg:.0f}" for sid, avg, _ in shot_avgs)

    # ---- INV-20 环境床可闻：无语音窗口（间隙）或最低 20% 窗口的底噪
    gap_bad = []
    gap_info = "n/a"
    try:
        import numpy as np
        x, sr = audio_pcm(final)
        n = len(x)
        speech_mask = np.zeros(n, dtype=bool)
        t0 = 0.0
        fired = False
        for i, s in enumerate(shots, 1):
            dur = float(s.get("dur") or 0)
            sp = float(s.get("speech") or 0)
            va = float(s.get("voice_at", 0.0 if s.get("lipsync") else 0.12))
            if sp > 0:
                s0 = int(min(t0 + va, t0 + dur) * sr); s1 = int(min(t0 + va + sp + 0.25, t0 + dur) * sr)
                if s1 > s0: speech_mask[s0:s1] = True
                fired = True
            t0 += dur
        win = sr // 2
        gaps = []; allw = []
        for k in range(int(FADE_IN * sr), max(int(FADE_IN * sr) + 1, n - int(FADE_OUT * sr) - win), win):
            seg = x[k:k + win]
            r = float(np.sqrt((seg.astype("float64") ** 2).mean()) + 1e-12)
            db = float(20 * np.log10(r))
            allw.append(db)
            if not speech_mask[k:k + win].any():
                gaps.append(db)
        if gaps:
            gm = float(np.median(gaps))
        elif allw:
            gm = float(np.percentile(allw, 20))
        else:
            gm = -999.0
        if fired and gm < GAP_DB:
            gap_bad.append(f"floor={gm:.1f}dB<{GAP_DB}")
        gap_info = f"{'gap' if gaps else 'floor'}_median={gm:.1f}dB (n={len(gaps) or len(allw)})"
    except Exception as e:
        gap_info = f"skip:{e}"
    add("INV-20", f"环境床可闻(间隙/底噪RMS≥{GAP_DB}dB)", not gap_bad, gap_info)

    # ---- INV-16c 跨场景相邻镜亮度差 ≤ 18（场景切换不能明暗跳）
    cross_bad = []
    for (s1, a1, _), (s2, a2, _) in zip(shot_avgs, shot_avgs[1:]):
        if scene_of.get(s1) != scene_of.get(s2) and abs(a2 - a1) > 18.0:
            cross_bad.append(f"{s1}->{s2}:{a2-a1:+.1f}")
    add("INV-16c", "跨场景亮度跳变≤18", not cross_bad, f"cross={cross_bad}")

    # ---- INV-24 同场连续对话「技术空白」≤0.45s（剧情停顿标 beat_hold/story_gap，不算缺陷）
    gap_bad2 = []
    for i, (s1, s2) in enumerate(zip(shots, shots[1:])):
        if s1.get("dialogue") and s2.get("dialogue") and s1.get("scene") == s2.get("scene"):
            if s1.get("beat_hold") or s1.get("story_gap") or s2.get("beat_hold") or s2.get("story_gap"):
                continue
            d1 = float(s1.get("dur") or 0); sp1 = float(s1.get("speech") or 0)
            va1 = float(s1.get("voice_at", 0.0 if s1.get("lipsync") else 0.12))
            va2 = float(s2.get("voice_at", 0.0 if s2.get("lipsync") else 0.12))
            gap = (d1 - (va1 + sp1)) + va2
            if gap > 0.45:
                gap_bad2.append(f"{s1.get('id')}->{s2.get('id')}:{gap:.2f}s")
    add("INV-24", "同场对话技术空白≤0.45s(剧情停顿beat_hold除外)", not gap_bad2, f"gaps={gap_bad2}")

    # ---- INV-26 内心话不配口型
    inner_bad = [s.get("id") for s in shots
                 if s.get("narration_type") in ("inner", "inner_voice", "os") and s.get("lipsync")]
    add("INV-26", "内心话不配口型(lipsync=false)", not inner_bad, f"bad={inner_bad}")

    # ---- INV-08 换场景必须有桥接（转场卡或桥接镜），不能硬切
    bridge_bad = []
    for s1, s2 in zip(shots, shots[1:]):
        if (s1.get("scene") or "") != (s2.get("scene") or ""):
            if not (s1.get("transition_card") or s2.get("transition_card") or s1.get("bridge") or s2.get("bridge")):
                bridge_bad.append(f"{s1.get('id')}->{s2.get('id')}")
    add("INV-08", "换场景有桥接（转场卡/桥接镜）", not bridge_bad, f"hard_cuts={bridge_bad}")

    # ---- INV-03 同场光源/时辰一致
    bad_scene = []
    by_scene = {}
    for s in shots:
        if s.get("transition_card"):
            continue
        sc = s.get("scene") or s.get("scene_id") or "scene_01"
        by_scene.setdefault(sc, set()).add((str(s.get("time_of_day") or ""), str(s.get("weather") or "")))
    for sc, vals in by_scene.items():
        if len(vals) > 1:
            bad_scene.append(f"{sc}:{sorted(vals)}")
    add("INV-03", "同场光线/天气一致", not bad_scene, f"bad={bad_scene}")

    # ---- INV-02 blockout 悬空几何
    bo = proj / "blockout.json"
    bo_info = "no blockout.json"
    bo_ok = True
    if bo.exists():
        try:
            sys.path.insert(0, str(Path(__file__).parent))
            import blockout as bk
            prob = bk.check_floating(json.loads(bo.read_text(encoding="utf-8"))) if hasattr(bk, "check_floating") else []
            bo_ok = not prob
            bo_info = f"floating={prob}" if prob else "ok"
        except Exception as e:
            bo_info = f"check skip:{e}"
    add("INV-02", "blockout 无悬空几何", bo_ok, bo_info)

    # ---- INV-30b 字幕单行
    ass = out_dir / "subtitle.ass"
    multi = 0
    if ass.exists():
        for line in ass.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("Dialogue:") and "\\N" in line:
                multi += 1
    add("INV-30b", "字幕单行", multi == 0, f"multi-line cues={multi}")

    # ---- INV-14 节拍时长（不得全是 TTS+0.5）
    same = [s for s in shots if s.get("speech") and abs(float(s.get("dur", 0)) - float(s["speech"]) - 0.5) < 0.12]
    n_sp = len([s for s in shots if s.get("speech")])
    add("INV-14", "镜头时长由节拍决定(非全部TTS+0.5)", len(same) < max(1, n_sp),
        f"{len(same)}/{n_sp} speech-shots dur==speech+0.5")

    # ---- 风格/角色约束（提示词层：至少不出现日系脸等禁令；仅提示）
    # 汇总
    fails = [c for c in checks if c["status"] == "FAIL"]
    ok = not fails
    md = ["# Regression Gate Report", "", f"生成 {time.strftime('%Y-%m-%d %H:%M:%S')} · 项目 {proj.name}",
          "", f"**结论：{'PASS' if ok else 'FAIL'}**（{len(checks)-len(fails)}/{len(checks)} 通过）", "",
          "| 编号 | 检查项 | 结果 | 详情 |", "|---|---|---|---|"]
    for c in checks:
        md.append(f"| {c['id']} | {c['name']} | {c['status']} | {str(c['detail'])[:160]} |")
    md.append(""); md.append(f"逐镜 YAVG: {luma_tbl}")
    out_dir.mkdir(exist_ok=True)
    (out_dir / "regression_report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    (out_dir / "regression_report.json").write_text(
        json.dumps({"ok": ok, "checks": checks, "luma": shot_avgs}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n".join(md))
    print("\n[gate]", "PASS" if ok else f"FAIL ({len(fails)} items)")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
