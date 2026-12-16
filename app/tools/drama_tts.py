#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
P5 动漫短剧 · 对白配音 + 时间轴

为什么先跑 TTS：镜头时长/口型/剪辑点都要以台词时长为准（先音频后画面）。
产物：
  out/audio/cue-XX.wav      每镜一条（无台词镜头 = 等长静音；lipsync/edit 都按这个文件名找）
  out/audio/lines/...       每句单独 wav（便于重配/替换）
  out/cues.json             与 tts_multi 兼容的 cues（i/text/start/end/dur/speaker）
  out/timeline.json         逐镜时长 + 逐句相对时间
  storyboard.json           回写 duration（镜头时长以音频为准）

用法:
  py tools\\drama_tts.py <项目目录> [--keep-tts] [--speed 1.0]
"""
import argparse
import json
import sys
import time
import wave
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"E:\whiteboard")
sys.path.insert(0, str(Path(__file__).resolve().parent))

from asset_bible import load_bible, load_storyboard  # noqa: E402

LINE_GAP_MS = 140


def log(m):
    print(f"[drama_tts {time.strftime('%H:%M:%S')}] {m}", flush=True)


def wav_params(path):
    with wave.open(str(path)) as w:
        return w.getframerate(), w.getsampwidth(), w.getnchannels()


def wav_dur_ms(path):
    with wave.open(str(path)) as w:
        return int(round(w.getnframes() / w.getframerate() * 1000))


def read_frames(path):
    with wave.open(str(path)) as w:
        return w.readframes(w.getnframes())


def write_silence(path, ms, params=(32000, 2, 1)):
    fr, sw, ch = params
    n = int(fr * ms / 1000)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(ch); w.setsampwidth(sw); w.setframerate(fr)
        w.writeframes(b"\x00" * (n * sw * ch))


def concat_wavs(parts, out_path, gap_ms=LINE_GAP_MS, params=None):
    """parts: [(wav_path, gap_before_ms)]，按顺序拼成一条。"""
    if not parts:
        write_silence(out_path, 500, params or (32000, 2, 1))
        return wav_dur_ms(out_path)
    fr, sw, ch = params or wav_params(parts[0][0])
    with wave.open(str(out_path), "wb") as w:
        w.setnchannels(ch); w.setsampwidth(sw); w.setframerate(fr)
        for p, gap in parts:
            if gap > 0:
                w.writeframes(b"\x00" * (int(fr * gap / 1000) * sw * ch))
            w.writeframes(read_frames(p))
    return wav_dur_ms(out_path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("proj")
    ap.add_argument("--keep-tts", action="store_true")
    ap.add_argument("--speed", type=float, default=0.0)
    ap.add_argument("--force", action="store_true", help="已有单句 wav 也重配")
    args = ap.parse_args()
    proj = Path(args.proj).resolve()
    bible = load_bible(proj)
    sb = load_storyboard(proj)
    style = bible["style"]
    chars = bible["characters"]
    speed = args.speed or float(style.get("tts_speed", 1.0))
    narrator_voice = style.get("narrator_voice", "jingjing")

    # 收集所有要念的句子
    jobs = []  # (shot_idx, line_idx, voice, text)
    for i, shot in enumerate(sb["shots"], 1):
        lines = []
        for d in shot.get("dialogue", []) or []:
            sp = d.get("speaker", "旁白")
            if sp in ("旁白", "narrator", "narration"):
                voice = narrator_voice
            else:
                voice = (chars.get(sp) or {}).get("voice") or narrator_voice
            lines.append((i, len(lines), voice, d.get("text", ""), sp, d.get("emotion", "")))
        if not lines and shot.get("narration"):
            lines.append((i, 0, narrator_voice, shot["narration"], "旁白", ""))
        for ln in lines:
            if ln[3].strip():
                jobs.append(ln)

    out_dir = proj / "out" / "audio"
    lines_dir = out_dir / "lines"
    lines_dir.mkdir(parents=True, exist_ok=True)

    if jobs:
        import make_whiteboard as wb
        voices = sorted({j[2] for j in jobs})
        need_gsv = False
        for v in voices:
            cfg = wb.load_voice(v)
            if cfg.get("engine") not in ("edge", "indextts"):
                need_gsv = True
        pid_g, started_g = wb.ensure_tts(needs_gsv=need_gsv)
        try:
            for v in voices:
                cfg = wb.load_voice(v)
                if cfg.get("engine") not in ("edge", "indextts"):
                    wb.http_json(wb.TTS_HOST + "/set_model",
                                 {"gpt_model_path": cfg["gpt"], "sovits_model_path": cfg["sovits"]})
                sub = [(j) for j in jobs if j[2] == v]
                log(f"音色 {v} · {len(sub)} 句")
                for (i, li, _v, text, sp, emo) in sub:
                    p = lines_dir / f"s{i:02d}_l{li+1}.wav"
                    if p.exists() and not args.force:
                        log(f"  s{i:02d} l{li+1} 已有，跳过")
                        continue
                    data = wb.tts_line(cfg, text, speed)
                    p.write_bytes(data)
                    log(f"  s{i:02d} l{li+1} {sp}: {text[:18]} ({wav_dur_ms(p)}ms)")
        finally:
            if started_g and pid_g and not args.keep_tts:
                wb.kill_tree(pid_g)

    # 组装每镜 cue + 全局时间轴
    timeline = []
    cues = []
    t_ms = 0
    first_params = None
    for i, shot in enumerate(sb["shots"], 1):
        planned_ms = int(round(float(shot.get("duration", 4)) * 1000))
        dlines = []
        line_jobs = [j for j in jobs if j[0] == i]
        for d in (shot.get("dialogue", []) or []):
            sp = d.get("speaker", "旁白")
            dlines.append({"speaker": sp, "text": d.get("text", ""), "emotion": d.get("emotion", "")})
        if not dlines and shot.get("narration"):
            dlines.append({"speaker": "旁白", "text": shot["narration"], "emotion": ""})

        parts = []
        cur = 0
        line_times = []
        for k, d in enumerate(dlines):
            lp = lines_dir / f"s{i:02d}_l{k+1}.wav"
            if lp.exists():
                if first_params is None:
                    first_params = wav_params(lp)
                ld = wav_dur_ms(lp)
                line_times.append({"speaker": d["speaker"], "text": d["text"],
                                   "start_ms": cur, "end_ms": cur + ld})
                cur += ld + (LINE_GAP_MS if k < len(dlines) - 1 else 0)
                parts.append((lp, LINE_GAP_MS if k > 0 else 0))
        cue_path = out_dir / f"cue-{i:02d}.wav"
        if parts:
            adur = concat_wavs(parts, cue_path, gap_ms=LINE_GAP_MS, params=first_params)
            # 对白驱动的镜头：时长紧跟台词（+0.26s 呼吸），不再按分镜里写的 duration 硬拉长 → 消灭大量空白
            dur = max(1100, adur + 260)
        else:
            dur = planned_ms
            write_silence(cue_path, dur, first_params or (32000, 2, 1))
            adur = 0
        shot_dur_ms = dur

        # 更新分镜时长
        shot["duration"] = round(dur / 1000.0, 2)

        cues.append({
            "i": i, "text": " ".join(d["text"] for d in dlines if d.get("text")) or "",
            "start": t_ms, "end": t_ms + shot_dur_ms, "dur": shot_dur_ms,
            "speaker": dlines[0]["speaker"] if dlines else "旁白",
        })
        timeline.append({"i": i, "id": shot.get("id") or f"s{i:02d}",
                         "dur_ms": shot_dur_ms, "audio_ms": adur,
                         "start_ms": t_ms, "end_ms": t_ms + shot_dur_ms,
                         "lines": line_times,
                         "speaker": dlines[0]["speaker"] if dlines else None})
        t_ms += shot_dur_ms
        log(f"{i:02d} dur={shot_dur_ms}ms audio={adur}ms lines={len(line_times)}")

    (proj / "out" / "cues.json").write_text(json.dumps(cues, ensure_ascii=False, indent=1), encoding="utf-8")
    (proj / "out" / "timeline.json").write_text(json.dumps(
        {"total_ms": t_ms, "shots": timeline}, ensure_ascii=False, indent=1), encoding="utf-8")
    (proj / "storyboard.json").write_text(json.dumps(sb, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"[ok] 总时长 {t_ms/1000:.2f}s  产物 {out_dir}")


if __name__ == "__main__":
    main()
