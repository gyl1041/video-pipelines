#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""P6 · jimeng_pro 专项质检（包装 drama_qc + 竖屏/台词/节奏/转场/调色/字幕/档案/稳定性检查）。

用法:
  python tools/pro_qc.py <storyboard.json> [--final out/final.mp4] [--no-base] [--strict]

输出:
  out/pro_qc_report.md / out/pro_qc_report.json
  （非 --no-base 时同时运行 drama_qc.py 生成 out/qc-report.md）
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
import asset_bible as ab  # noqa: E402
import drama_metrics as dm  # noqa: E402
import pro_canvas as pc  # noqa: E402

FFMPEG = os.environ.get("FFMPEG") or "ffmpeg"
FFPROBE = os.environ.get("FFPROBE") or "ffprobe"
STAB_MEDIAN_MAX = float(os.environ.get("PRO_QC_STAB_MEDIAN_MAX", "26"))
STAB_P95_MAX = float(os.environ.get("PRO_QC_STAB_P95_MAX", "62"))


def _probe(path: Path) -> dict:
    out = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0",
                          "-show_entries", "stream=width,height,r_frame_rate,codec_name,pix_fmt",
                          "-show_entries", "format=duration,size", "-of", "json", str(path)],
                         capture_output=True, text=True).stdout
    d = json.loads(out or "{}")
    st = (d.get("streams") or [{}])[0]
    fm = d.get("format") or {}
    fr = str(st.get("r_frame_rate") or "0/1")
    try:
        a, b = fr.split("/") if "/" in fr else (fr, "1")
        fps = float(a) / float(b or 1)
    except Exception:
        fps = 0.0
    return {
        "width": st.get("width"), "height": st.get("height"), "fps": round(fps, 2),
        "codec": st.get("codec_name"), "pix_fmt": st.get("pix_fmt"),
        "duration": round(float(fm.get("duration") or 0), 3),
        "size_mb": round(float(fm.get("size") or 0) / 1e6, 2),
    }



def _dup_frames(path: Path, w=32, h=18) -> dict:
    """成片重复帧检测（拼接卡顿/冻结末帧）：小图灰度逐帧平均绝对差，<0.5 视为重复帧。"""
    try:
        p = subprocess.run([FFMPEG, "-v", "error", "-i", str(path),
                            "-vf", f"scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                           capture_output=True)
        raw = p.stdout
        fs = w * h
        n = len(raw) // fs
        if n < 2:
            return {"frames": n, "dup": 0}
        dup = 0
        prev = raw[:fs]
        for i in range(1, n):
            cur = raw[i * fs:(i + 1) * fs]
            tot = 0
            cnt = 0
            for j in range(0, fs, 4):
                tot += abs(cur[j] - prev[j])
                cnt += 1
            if tot / max(cnt, 1) < 0.5:
                dup += 1
            prev = cur
        return {"frames": n, "dup": dup}
    except Exception as e:
        return {"frames": 0, "dup": 0, "error": str(e)}


def _shot_stability(path: Path, w=64, h=36, fps=2.0) -> dict:
    """抽 2fps 灰度小图，逐帧平均绝对差：中位数衡量运动强度，p95 衡量闪烁尖峰。"""
    try:
        r = subprocess.run(
            [FFMPEG, "-v", "error", "-i", str(path),
             "-vf", f"fps={fps},scale={w}:{h},format=gray",
             "-f", "rawvideo", "pipe:1"],
            capture_output=True, timeout=120)
        raw = r.stdout
    except Exception as e:
        return {"error": str(e)}
    fsz = w * h
    n = len(raw) // fsz
    if n < 2:
        return {"frames": n, "median": 0.0, "p95": 0.0, "mean": 0.0}
    frames = [raw[i * fsz:(i + 1) * fsz] for i in range(n)]

    def mad(a, b):
        return sum(abs(x - y) for x, y in zip(a, b)) / float(fsz)

    diffs = [mad(frames[i], frames[i + 1]) for i in range(n - 1)]
    # 去掉首尾各 1 个采样（转场 fade/flash 造成的人为跳变）
    core = diffs[1:-1] if len(diffs) > 4 else diffs
    core_sorted = sorted(core)
    med = core_sorted[len(core_sorted) // 2] if core_sorted else 0.0
    p95 = core_sorted[min(len(core_sorted) - 1, int(round(0.95 * (len(core_sorted) - 1))))] if core_sorted else 0.0
    return {
        "frames": n,
        "mean": round(sum(core) / max(1, len(core)), 2),
        "median": round(med, 2),
        "p95": round(p95, 2),
        "max": round(max(core), 2) if core else 0.0,
    }


def _parse_ass(ass_path: Path) -> dict:
    txt = ass_path.read_text(encoding="utf-8")
    info = {}
    m = re.search(r"PlayResX:\s*(\d+)", txt)
    if m:
        info["play_w"] = int(m.group(1))
    m = re.search(r"PlayResY:\s*(\d+)", txt)
    if m:
        info["play_h"] = int(m.group(1))
    styles = {}
    for line in txt.splitlines():
        if line.startswith("Style: "):
            body = line[len("Style: "):].split(",")
            if len(body) >= 22:
                styles[body[0].strip()] = {
                    "font": body[1].strip(), "size": int(float(body[2])),
                    "border_style": int(float(body[15])), "outline": int(float(body[16])),
                    "alignment": int(float(body[18])), "margin_v": int(float(body[21])),
                    "outline_colour": body[5],
                }
    info["styles"] = styles
    ev = [l for l in txt.splitlines() if l.startswith("Dialogue: ")]
    info["events"] = ev
    info["inner_events"] = sum(1 for l in ev if l.split(",")[3].strip() == "Inner")
    info["default_events"] = sum(1 for l in ev if l.split(",")[3].strip() == "Default")
    info["texts"] = [l.split(",", 9)[9] if len(l.split(",", 9)) > 9 else "" for l in ev]
    return info


def run(storyboard_path, final=None, no_base=False):
    sb_path = Path(storyboard_path).resolve()
    ep_dir = sb_path.parent
    final = Path(final).resolve() if final else (ep_dir / "out" / "final.mp4")
    sb, shots = ab.load_storyboard(sb_path)
    timeline = json.loads((ep_dir / "audio" / "timeline.json").read_text(encoding="utf-8"))
    proj = pc.load_project(ep_dir)
    canvas = pc.resolve_canvas(ep_dir, sb)
    qc_cfg = proj.get("qc") if isinstance(proj.get("qc"), dict) else {}
    out_dir = ep_dir / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    shot_by_id = {str(s.get("id")): s for s in shots}
    tl_shots = timeline.get("shots") or []

    checks = []  # (item, value, standard, pass)

    def add(item, value, standard, ok):
        checks.append((item, f"{value}", str(standard), bool(ok)))

    # ---------- 0) 基础 QC（可选） ----------
    base_checks = []
    if not no_base:
        try:
            import drama_qc
            drama_qc.run(str(sb_path), str(final) if final.is_file() else None)
            qj = out_dir / "qc-report.json"
            if qj.is_file():
                d = json.loads(qj.read_text(encoding="utf-8"))
                for c in d.get("checks") or []:
                    base_checks.append(("基础·" + str(c["item"]), c.get("value"), c.get("standard"),
                                        bool(c.get("pass"))))
        except Exception as e:
            base_checks.append(("基础·drama_qc", f"error: {e}", "可运行", False))

    # ---------- 1) 画布 / 成片规格 ----------
    info = _probe(final) if final.is_file() else {}
    if not info:
        add("成片存在", str(final), "存在", False)
    exp_aspect = "9:16" if canvas["vertical"] else "16:9"
    canvas_ok = (bool(canvas["vertical"]) and canvas["aspect"] == "9:16"
                 and int(canvas["width"]) == 1080 and int(canvas["height"]) == 1920)
    if qc_cfg.get("allow_horizontal") and not canvas["vertical"]:
        canvas_ok = True
    add("竖屏画布 9:16", f"{canvas['aspect']} {canvas['width']}x{canvas['height']}@{canvas['fps']}fps",
        "9:16 1080x1920@25fps", canvas_ok)
    if info:
        spec_ok = (info.get("width") == canvas["width"] and info.get("height") == canvas["height"]
                   and abs(info.get("fps", 0) - canvas["fps"]) < 0.1
                   and info.get("codec") == "h264" and info.get("pix_fmt") == "yuv420p")
        add("成片规格", f"{info['width']}x{info['height']} {info['fps']}fps {info['codec']} {info['pix_fmt']} "
                        f"{info['duration']:.2f}s", f"{canvas['width']}x{canvas['height']} {canvas['fps']}fps h264 yuv420p",
            spec_ok)
        dur_ok = abs(float(info.get("duration", 0)) - float(timeline.get("total_duration") or 0)) <= 0.5
        add("时长对齐 timeline", f"{info.get('duration')}s vs {timeline.get('total_duration')}s", "±0.5s", dur_ok)
    else:
        add("成片规格", "missing", "h264 yuv420p", False)

    # ---------- 2) 台词单句字数 + 台词完整性 ----------
    max_chars = int(sb.get("max_line_chars") or proj.get("max_line_chars") or pc.DEFAULT_MAX_LINE_CHARS)
    bad_lines = []
    max_len = 0
    for e in timeline.get("entries") or []:
        t = str(e.get("text") or "").strip()
        max_len = max(max_len, len(t))
        if len(t) > max_chars:
            bad_lines.append(f"{e.get('shot')}:{len(t)}字:{t}")
    add("台词单句字数", f"max={max_len} 字; 超限 {len(bad_lines)} 句" + (" (" + "; ".join(bad_lines[:3]) + ")" if bad_lines else ""),
        f"≤{max_chars} 字/句", not bad_lines)
    miss_prompt = [str(s.get("id")) for s in shots
                   if not str(s.get("first_prompt") or "").strip()
                   or not str(s.get("i2v_prompt") or "").strip()
                   or not str(s.get("negative") or "").strip()]
    add("提示词完整性(first/i2v/negative)", f"缺失 {len(miss_prompt)} 镜" + (f" {miss_prompt}" if miss_prompt else ""),
        "每镜齐备", not miss_prompt)

    # ---------- 3) 镜头数 / 目标时长 ----------
    n_shots = len(tl_shots)
    min_shots = int(qc_cfg.get("min_shots", 6))
    max_shots = int(qc_cfg.get("max_shots", 12))
    add("镜头数", f"{n_shots}", f"{min_shots}~{max_shots}", min_shots <= n_shots <= max_shots)
    target = sb.get("target_duration") or proj.get("target_duration")
    total = float(timeline.get("total_duration") or 0)
    if target:
        tol = max(3.0, float(target) * 0.08)
        add("目标时长", f"{total:.2f}s (target={float(target):.1f}s)", f"±{tol:.1f}s",
            abs(total - float(target)) <= tol)
    else:
        add("目标时长", f"{total:.2f}s", "45~120s", 45 <= total <= 120)

    # ---------- 4) 转场 / 色板 / 调色 ----------
    trs = [str(s.get("transition") or "cut") for s in shots]
    invalid_tr = [f"{s.get('id')}:{s.get('transition')}" for s in shots
                  if str(s.get("transition") or "cut") not in pc.VALID_TRANSITIONS]
    min_kinds = int(qc_cfg.get("min_transition_kinds", 3))
    kinds = sorted(set(trs))
    add("转场", f"kinds={kinds} invalid={invalid_tr}", f"合法且 ≥{min_kinds} 种",
        not invalid_tr and len(kinds) >= min_kinds)
    bible = ab.load_bible(ep_dir)
    pal = (bible.get("style") or {}).get("palette") or []
    grade_cfg = pc.get_grade_cfg(ep_dir, sb)
    grade_str = pc.grade_filters(grade_cfg) if grade_cfg else ""
    edit_report_p = out_dir / "edit_report.json"
    edit_report = {}
    if edit_report_p.is_file():
        try:
            edit_report = json.loads(edit_report_p.read_text(encoding="utf-8"))
        except Exception:
            edit_report = {}
    grade_ok = bool(pal) and bool(grade_str) and (not edit_report or bool(edit_report.get("grade_applied")))
    add("色板/调色", f"palette={len(pal)} key grade={grade_cfg} applied={edit_report.get('grade_applied')}",
        "palette 非空 + 调色生效", grade_ok)

    # ---------- 5) 音频 / 节奏 ----------
    nr = float(timeline.get("narration_ratio") or 0.0)
    narr_max = float(timeline.get("narration_max") or os.environ.get("NARRATION_MAX", "0.20"))
    add("旁白占比", f"{nr*100:.1f}%", f"≤{narr_max*100:.0f}%", nr <= narr_max + 1e-9)
    beats_p = ep_dir / "audio" / "beats.json"
    beats = json.loads(beats_p.read_text(encoding="utf-8")) if beats_p.is_file() else {}
    cuts = beats.get("cut_points") or []
    on_beat = bool(cuts) and all(bool(c.get("on_beat", True)) for c in cuts)
    add("卡点剪辑", f"beat={beats.get('beat_s')}s cut_points={len(cuts)} on_beat={on_beat}",
        "cut_points>0 且全部在拍点", on_beat)
    lufs = dm.loudness_lufs(str(final)) if final.is_file() else None
    if lufs is not None:
        add("成片响度", f"{lufs:.1f} LUFS", "-14±2", abs(lufs + 14) <= 2.0)
    audio_mode = edit_report.get("audio_mode") if edit_report else None
    if audio_mode is None:
        audio_mode = "pro_audio" if (ep_dir / "audio" / "master_preview.wav").is_file() else "missing"
    plan_p = ep_dir / "audio" / "sfx_plan.json"
    ev_n = 0
    if plan_p.is_file():
        try:
            ev_n = len((json.loads(plan_p.read_text(encoding="utf-8")) or {}).get("events") or [])
        except Exception:
            ev_n = 0
    add("音频混音", f"mode={audio_mode} events={ev_n} plan={'yes' if plan_p.is_file() else 'no'}",
        "pro_audio 混音 + 事件音计划", audio_mode == "pro_audio" and plan_p.is_file() and ev_n >= 1)

    # ---------- 5b) 声音设计（P0/P1/P2）----------
    _shots_all = sb.get("shots") or []
    if any((x.get("sfx_plan") or x.get("beats")) for x in _shots_all):
        n_shots = len(_shots_all)
        with_plan = sum(1 for x in _shots_all if x.get("sfx_plan") or x.get("sfx"))
        ok_files = 0
        kinds = []
        if plan_p.is_file():
            try:
                _pl = json.loads(plan_p.read_text(encoding="utf-8"))
                _evs = _pl.get("events") or []
                ok_files = sum(1 for e in _evs if e.get("file") and Path(str(e["file"])).is_file())
                kinds = sorted({str(e.get("type") or e.get("kind")) for e in _evs})
            except Exception:
                pass
        broken = max(0, ev_n - ok_files)
        add("声音设计", f"带音效镜头 {with_plan}/{n_shots} · 事件 {ev_n} · 文件缺失 {broken} · kinds={','.join(kinds[:8])}",
            "每个镜头有音效计划 · 事件文件存在 · 事件≥1",
            with_plan >= max(1, n_shots - 1) and broken == 0 and ev_n >= 1)
        srp = ep_dir / "out" / "sfx_snap_report.json"
        if srp.is_file():
            try:
                _sr = json.loads(srp.read_text(encoding="utf-8"))
                add("动作吸附(sync_to_motion)", f"吸附 {_sr.get('moved')}/{_sr.get('total')}", "报告存在（无强制）", True)
            except Exception:
                pass

    # ---------- 6) 字幕 ASS ----------
    ass_p = out_dir / "subtitle.ass"
    sub_cfg = pc.get_subtitle_cfg(ep_dir, sb)
    ass_ok = False
    ass_info = {}
    if ass_p.is_file():
        try:
            ass_info = _parse_ass(ass_p)
            st = ass_info.get("styles") or {}
            d_st = st.get("Default") or {}
            pr_ok = (ass_info.get("play_w") == canvas["width"] and ass_info.get("play_h") == canvas["height"])
            d_ok = bool(d_st) and d_st.get("border_style") == 1 and d_st.get("size", 0) >= 38 \
                and d_st.get("alignment") == 2
            inner_entries = any(pc.shot_is_inner(e) for e in timeline.get("entries") or [])
            inner_ok = (not inner_entries) or ("Inner" in st and st["Inner"].get("size", 99) < d_st.get("size", 0))
            chunk_max = max((len(t) for t in ass_info.get("texts") or []), default=0)
            ass_ok = pr_ok and d_ok and inner_ok and chunk_max <= int(sub_cfg.get("max_chars", 16))
            add("字幕样式/PlayRes",
                f"PlayRes={ass_info.get('play_w')}x{ass_info.get('play_h')} styles={list(st)} "
                f"Default={d_st.get('font')}/{d_st.get('size')} BorderStyle={d_st.get('border_style')} "
                f"InnerEvents={ass_info.get('inner_events')} max_chunk={chunk_max}",
                f"PlayRes {canvas['width']}x{canvas['height']}; 无底框; 台词底部; 内心小字; 单行≤{sub_cfg.get('max_chars', 16)}字",
                ass_ok)
        except Exception as e:
            add("字幕样式/PlayRes", f"error: {e}", "合法 ASS", False)
    else:
        add("字幕样式/PlayRes", "缺 out/subtitle.ass", "存在", False)

    # ---------- 7) 分镜档案 ----------
    arch_dir = out_dir / "archive"
    arch_idx_p = arch_dir / "index.json"
    archive_index = []
    arch_errs = []
    if arch_idx_p.is_file():
        try:
            archive_index = json.loads(arch_idx_p.read_text(encoding="utf-8"))
            if len(archive_index) != len(shots):
                arch_errs.append(f"条数 {len(archive_index)}≠镜头 {len(shots)}")
            for it in archive_index:
                fp = out_dir / str(it.get("file") or "")
                if not fp.is_file():
                    arch_errs.append(f"缺 {it.get('file')}")
                    continue
                if not re.match(r"^\d{2}_", str(it.get("archive_name") or "")):
                    arch_errs.append(f"命名不规范 {it.get('archive_name')}")
                ai = _probe(fp)
                if (ai.get("width"), ai.get("height")) != (canvas["width"], canvas["height"]):
                    arch_errs.append(f"{it.get('shot_id')} 分辨率 {ai.get('width')}x{ai.get('height')}")
                if abs(float(ai.get("duration") or 0) - float(it.get("duration") or 0)) > 0.35:
                    arch_errs.append(f"{it.get('shot_id')} 时长偏差 {ai.get('duration')} vs {it.get('duration')}")
        except Exception as e:
            arch_errs.append(str(e))
    else:
        arch_errs.append("缺 out/archive/index.json")
    add("分镜档案", f"index={len(archive_index)} 条 errors={len(arch_errs)}"
                 + (" (" + "; ".join(arch_errs[:4]) + ")" if arch_errs else ""),
        "每镜归档 NN_<档案名>.mp4 + index.json 完整", not arch_errs)

    # ---------- 8) 逐镜闪烁 / 稳定性 ----------
    stab_rows = []
    stab_fail = []
    for i, ts in enumerate(tl_shots):
        sid = str(ts.get("id"))
        fp = None
        for it in archive_index:
            if str(it.get("shot_id")) == sid:
                fp = out_dir / str(it.get("file"))
                break
        if not fp or not fp.is_file():
            rel = (shot_by_id.get(sid) or {}).get("clip") or f"shots/{sid}/clip_c1.mp4"
            fp = ep_dir / rel
        if not fp.is_file():
            stab_rows.append({"shot": sid, "missing": True})
            continue
        st = _shot_stability(fp)
        st["shot"] = sid
        st["file"] = str(fp.relative_to(ep_dir)) if str(fp).startswith(str(ep_dir)) else str(fp)
        stab_rows.append(st)
        if st.get("error"):
            stab_fail.append(f"{sid}:{st['error']}")
        elif st.get("frames", 0) >= 4 and (st["median"] > STAB_MEDIAN_MAX or st["p95"] > STAB_P95_MAX):
            stab_fail.append(f"{sid}:median={st['median']},p95={st['p95']}")
    add("逐镜闪烁/稳定性",
        f"checked={sum(1 for r in stab_rows if not r.get('missing'))}/{len(tl_shots)} fail={len(stab_fail)}"
        + (" (" + "; ".join(stab_fail[:4]) + ")" if stab_fail else ""),
        f"median≤{STAB_MEDIAN_MAX:.0f} 且 p95≤{STAB_P95_MAX:.0f}", not stab_fail)

    all_pro_ok = all(ok for *_x, ok in checks)
    all_base_ok = all(ok for *_x, ok in base_checks) if base_checks else True
    all_ok = all_pro_ok and all_base_ok

    # ---------- 输出报告 ----------
    lines = [f"# P6 jimeng_pro QC Report · {sb.get('title') or ep_dir.name}", "",
             f"- 成片: `{final}`",
             f"- 画布: {canvas['aspect']} {canvas['width']}x{canvas['height']} @ {canvas['fps']}fps",
             f"- 时间: {time.strftime('%Y-%m-%d %H:%M:%S')}", "",
             "## 专项卡口检查", "",
             "| 检查项 | 实测 | 标准 | 结果 |", "|---|---|---|---|"]
    for n, v, s, ok in checks:
        lines.append(f"| {n} | {v} | {s} | {'PASS' if ok else 'FAIL'} |")
    if base_checks:
        lines += ["", "## 基础卡口（drama_qc）", "",
                  "| 检查项 | 实测 | 标准 | 结果 |", "|---|---|---|---|"]
        for n, v, s, ok in base_checks:
            lines.append(f"| {n} | {v} | {s} | {'PASS' if ok else 'FAIL'} |")
    lines += ["", "## 逐镜稳定性", "",
              "| 镜头 | 文件 | 采样帧 | median | p95 | max | 结果 |", "|---|---|---|---|---|---|---|"]
    for r in stab_rows:
        if r.get("missing"):
            lines.append(f"| {r.get('shot')} | - | - | - | - | - | FAIL(缺片段) |")
            continue
        ok_r = not r.get("error") and r.get("median", 0) <= STAB_MEDIAN_MAX and r.get("p95", 0) <= STAB_P95_MAX
        lines.append(f"| {r.get('shot')} | `{r.get('file')}` | {r.get('frames')} | {r.get('median')} | "
                     f"{r.get('p95')} | {r.get('max')} | {'PASS' if ok_r else 'FAIL'} |")
    lines += ["", "## 分镜档案", ""]
    for it in archive_index:
        lines.append(f"- `{it.get('archive_name')}` → `{it.get('file')}` | {it.get('duration')}s | "
                     f"转场={it.get('transition')} | mode={it.get('mode')} | sfx={len(it.get('sfx') or [])}")
    lines += ["", "## 验收清单（人工）", "",
              "- [ ] 台词是否口语化、情绪准确、单句 ≤15 字",
              "- [ ] 人物一致性（脸/发型/服装）与场景一致",
              "- [ ] 转场是否服务情绪（烛火闪/黑屏/风声/硬切）",
              "- [ ] 动作/口型无扭曲、无多手多指、无水印",
              "- [ ] 字幕无遮挡脸部、内心独白侧边小字可读",
              "- [ ] 音效不抢台词：耳光/碎瓷/鼓点/弦乐位置准确",
              "- [ ] 成片第一秒与最后一秒节奏完整（无黑屏拖尾）",
              "", f"**专项: {'PASS' if all_pro_ok else 'FAIL'} · 基础: {'PASS' if all_base_ok else 'FAIL'} · "
              f"总体: {'PASS' if all_ok else 'FAIL'}**", ""]
    rp = out_dir / "pro_qc_report.md"
    rp.write_text("\n".join(lines), encoding="utf-8")
    (out_dir / "pro_qc_report.json").write_text(json.dumps({
        "title": sb.get("title") or ep_dir.name,
        "final": str(final),
        "canvas": canvas,
        "checks": [{"item": n, "value": v, "standard": s, "pass": ok} for n, v, s, ok in checks],
        "base_checks": [{"item": n, "value": v, "standard": s, "pass": ok} for n, v, s, ok in base_checks],
        "stability": stab_rows,
        "archive": archive_index,
        "pro_pass": all_pro_ok, "base_pass": all_base_ok, "pass": all_ok,
        "video": info,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[pro_qc] {rp} -> {'PASS' if all_ok else 'FAIL'}")
    for n, v, s, ok in checks:
        print(f"[pro_qc] {'PASS' if ok else 'FAIL'} {n}: {v} ({s})")
    for n, v, s, ok in base_checks:
        print(f"[pro_qc] {'PASS' if ok else 'FAIL'} {n}: {v} ({s})")
    return rp, all_ok


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("storyboard")
    ap.add_argument("--final", default="")
    ap.add_argument("--no-base", action="store_true", help="只跑 P6 专项检查（不调用 drama_qc）")
    ap.add_argument("--strict", action="store_true", help="FAIL 时退出码 1")
    a = ap.parse_args()
    _rp, ok = run(a.storyboard, a.final or None, no_base=a.no_base)
    if a.strict and not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
