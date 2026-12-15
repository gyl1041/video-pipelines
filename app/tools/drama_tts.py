#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T8 对白驱动 TTS（drama_anime）：逐句合成 → audio/sXX.wav + audio/timeline.json，
并把每镜时长写回 storyboard.json 的 duration。旁白单轨，占比卡口 ≤ NARRATION_MAX。"""
import argparse
import json
import math
import os
import shutil
import sys
import time
import wave
from pathlib import Path

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
for _k, _bin in (("FFMPEG", "ffmpeg"), ("FFPROBE", "ffprobe")):
    if not os.environ.get(_k) or not Path(os.environ[_k]).exists():
        _p = shutil.which(_bin)
        if _p:
            os.environ[_k] = _p
sys.path.insert(0, os.environ.get("WHITEBOARD_ROOT", "/opt/whiteboard"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_whiteboard as wb  # noqa: E402
import asset_bible as ab  # noqa: E402

SR = 24000
NARR_SPEAKERS = ("旁白", "narrator", "narration", "Narrator", "画外音", "")
DEFAULT_NARRATOR_VOICE = os.environ.get("DRAMA_NARRATOR_VOICE", "edge:zh-CN-YunjianNeural")
LEAD_IN = 0.30
TAIL_PAD = 0.35
LINE_GAP = 0.18


def _log(m):
    print(f"[tts {time.strftime('%H:%M:%S')}] {m}", flush=True)


def _resolve_voice(spec, fallback=None):
    """bible voice -> (whiteboard cfg, label). 支持 edge:xxx；缺失时用 fallback（旁白/默认）。"""
    if not spec:
        spec = fallback
    if not spec:
        spec = DEFAULT_NARRATOR_VOICE
    spec = str(spec).strip()
    if spec.startswith("edge:"):
        return {"engine": "edge", "voice": spec[5:]}, spec
    # 兼容 voice-presets.json（如果存在）
    try:
        cfg = wb.load_voice(spec)
        return cfg, spec
    except Exception:
        if fallback and fallback != spec:
            return _resolve_voice(fallback, None)
        raise SystemExit(f"[tts] 音色无法解析: {spec!r}（Linux 请使用 edge:zh-CN-... 形式）")


def _wav_info(path):
    with wave.open(str(path), "rb") as w:
        return w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()


def _read_pcm(path):
    with wave.open(str(path), "rb") as w:
        sr, ch, sw, n = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()
        return w.readframes(n), sr, ch, sw


def _write_wav(path, pcm, sr=SR, ch=1, sw=2):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(sw)
        w.setframerate(sr)
        w.writeframes(pcm)


def _silence(dur_s, sr=SR, ch=1, sw=2):
    n = max(0, int(round(dur_s * sr)))
    return b"\x00" * (n * ch * sw)


def _concat_resample(parts, out_sr=SR):
    """parts: [(pcm_bytes, sr, ch, sw)]，统一到 mono/16bit/24k 后拼接（必须有 ffmpeg 才转采样率）。"""
    import subprocess
    pcm_out = b""
    for pcm, sr, ch, sw in parts:
        if sr == out_sr and ch == 1 and sw == 2:
            pcm_out += pcm
            continue
        # 用 ffmpeg 重采样
        tmp_in = Path("/tmp") / f"_dtts_{os.getpid()}_{time.time_ns()}.wav"
        tmp_out = tmp_in.with_name(tmp_in.stem + "_out.wav")
        _write_wav(tmp_in, pcm, sr, ch, sw)
        subprocess.run([os.environ.get("FFMPEG", "ffmpeg"), "-y", "-i", str(tmp_in),
                        "-ar", str(out_sr), "-ac", "1", "-c:a", "pcm_s16le", str(tmp_out)],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with wave.open(str(tmp_out), "rb") as w:
            pcm_out += w.readframes(w.getnframes())
        tmp_in.unlink(missing_ok=True)
        tmp_out.unlink(missing_ok=True)
    return pcm_out


def _synth_line(cfg, text, speed=1.0):
    last = None
    for attempt in range(4):
        try:
            data = wb.tts_line(cfg, text, speed)
            tmp = Path("/tmp") / f"_dtts_line_{os.getpid()}_{time.time_ns()}.wav"
            tmp.write_bytes(data)
            pcm, sr, ch, sw = _read_pcm(tmp)
            tmp.unlink(missing_ok=True)
            if len(pcm) < 1000:
                raise RuntimeError("empty audio")
            return pcm, sr, ch, sw
        except Exception as e:
            last = e
            _log(f"合成失败重试 {attempt+1}: {e}")
            time.sleep(1.5 + attempt)
    raise RuntimeError(f"TTS 失败: {last}")


def run(storyboard_path, only="", no_gate=False, keep_tts=False):
    sb_path = Path(storyboard_path).resolve()
    ep_dir = sb_path.parent
    sb, shots = ab.load_storyboard(sb_path)
    bible = ab.load_bible(ep_dir)
    errs = ab.validate_bible(bible) + ab.validate_storyboard(sb, bible)
    if errs:
        raise SystemExit("[tts] bible/storyboard 校验失败:\n  - " + "\n  - ".join(errs))
    chars = bible["characters"]
    style = bible["style"]
    narr_voice = sb.get("narrator_voice") or style.get("narrator_voice") or DEFAULT_NARRATOR_VOICE
    narr_cfg, narr_label = _resolve_voice(narr_voice, DEFAULT_NARRATOR_VOICE)
    base_speed = float(sb.get("voice_speed", 1.0))

    audio_dir = ep_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    only_set = {x.strip() for x in (only or "").split(",") if x.strip()}

    shot_entries = []
    entries = []
    shot_audio_meta = {}
    cursor = 0.0

    for idx, sh in enumerate(shots):
        sid = str(sh.get("id") or f"s{idx+1:02d}")
        if only_set and sid not in only_set:
            # 保留已有 timeline 条目累加（简化：--only 时只重做选中镜，不推荐）
            pass
        dialogues = sh.get("dialogue") or []
        planned = float(sh.get("duration") or 0.0)
        if planned <= 0:
            planned = 3.0

        # 逐句合成
        line_parts = []
        line_infos = []
        for j, dl in enumerate(dialogues):
            text = str(dl.get("text") or "").strip()
            if not text:
                continue
            spk = str(dl.get("speaker") or "").strip()
            is_narr = spk in NARR_SPEAKERS
            if is_narr:
                cfg, vlabel = narr_cfg, narr_label
                speed = base_speed * float(dl.get("speed", 1.0))
            else:
                ch = chars.get(spk)
                if ch is None:
                    raise SystemExit(f"[tts] {sid} 台词说话人 {spk!r} 不在 characters.json（角色: {sorted(chars)}）")
                cfg, vlabel = _resolve_voice(ch.get("voice"), DEFAULT_NARRATOR_VOICE)
                if cfg.get("engine") == "edge":
                    cfg = dict(cfg)
                    if ch.get("pitch"):
                        cfg["pitch"] = str(ch["pitch"])
                speed = base_speed * float(ch.get("speed", 1.0)) * float(dl.get("speed", 1.0))
            pcm, sr, cch, csw = _synth_line(cfg, text, speed)
            dur = len(pcm) / max(1, (sr * cch * csw))
            line_infos.append({
                "shot": sid, "index": j, "speaker": spk if spk else "旁白",
                "text": text, "chars": len(text), "dur": round(dur, 3),
                "is_narration": bool(is_narr), "voice": vlabel,
                "emotion": dl.get("emotion", ""),
                "pcm": pcm, "sr": sr, "ch": cch, "sw": csw, "pcm_dur": dur,
            })

        # 镜头时长：计划时长与台词实际时长取大（留出起止表演停顿）
        speak_total = sum(x["dur"] for x in line_infos)
        needed = (LEAD_IN + speak_total + LINE_GAP * max(0, len(line_infos) - 1) + TAIL_PAD) if line_infos else planned
        shot_dur = max(planned, needed) if line_infos else planned
        shot_dur = round(shot_dur, 3)

        # 合成单镜音频（固定长度 shot_dur）
        if not line_infos:
            pcm_all = _silence(shot_dur)
            timeline_lines = []
        else:
            chunks = [_silence(LEAD_IN)]
            t_rel = LEAD_IN
            timeline_lines = []
            for k, li in enumerate(line_infos):
                li_pcm = _concat_resample([(li["pcm"], li["sr"], li["ch"], li["sw"])])
                chunks.append(li_pcm)
                line_start = cursor + t_rel
                line_end = line_start + li["dur"]
                timeline_lines.append((t_rel, t_rel + li["dur"], line_start, line_end, li))
                t_rel += li["dur"]
                if k < len(line_infos) - 1:
                    chunks.append(_silence(LINE_GAP))
                    t_rel += LINE_GAP
            # 补到 shot_dur
            cur = sum(len(c) for c in chunks) / (SR * 2)
            if shot_dur > cur:
                chunks.append(_silence(shot_dur - cur))
            pcm_all = b"".join(chunks)

        out_wav = audio_dir / f"{sid}.wav"
        _write_wav(out_wav, pcm_all)
        shot_audio_meta[sid] = {"file": f"audio/{sid}.wav", "duration": shot_dur}
        shot_entries.append({
            "id": sid, "start": round(cursor, 3), "end": round(cursor + shot_dur, 3),
            "duration": shot_dur, "audio": f"audio/{sid}.wav",
            "has_dialogue": bool(line_infos),
        })
        for t0, t1, g0, g1, li in timeline_lines:
            entries.append({
                "shot": sid, "speaker": li["speaker"], "text": li["text"],
                "start": round(g0, 3), "end": round(g1, 3),
                "local_start": round(t0, 3), "local_end": round(t1, 3),
                "duration": round(li["dur"], 3), "chars": li["chars"],
                "is_narration": li["is_narration"], "voice": li["voice"],
                "emotion": li["emotion"], "audio": f"audio/{sid}.wav",
            })
        _log(f"{sid}: {shot_dur:.2f}s ({len(line_infos)} 句, 人声 {speak_total:.2f}s)")
        cursor += shot_dur

    # 连续性校验：无重叠、无空洞、shots 首尾相接
    entries_sorted = sorted(entries, key=lambda e: e["start"])
    for a, b in zip(entries_sorted, entries_sorted[1:]):
        if b["start"] < a["end"] - 1e-6:
            raise SystemExit(f"[tts] timeline 重叠: {a['shot']} {a['end']} > {b['shot']} {b['start']}")
    for a, b in zip(shot_entries, shot_entries[1:]):
        if abs(b["start"] - a["end"]) > 1e-3:
            raise SystemExit(f"[tts] shots 时间轴不连续: {a['id']} end={a['end']} vs {b['id']} start={b['start']}")
    total = round(cursor, 3)
    narr_dur = sum(e["duration"] for e in entries if e["is_narration"])
    narr_ratio = narr_dur / total if total > 0 else 0.0
    narr_max = float(os.environ.get("NARRATION_MAX", "0.20"))

    # 写回 storyboard 的 duration / audio
    for idx, sh in enumerate(shots):
        sid = str(sh.get("id") or f"s{idx+1:02d}")
        meta = shot_audio_meta.get(sid)
        if meta:
            sh["duration"] = meta["duration"]
            sh["audio"] = meta["file"]
    sb["shots"] = shots
    sb["total_duration"] = total
    sb_path.write_text(json.dumps(sb, ensure_ascii=False, indent=2), encoding="utf-8")

    timeline = {
        "fps": int(sb.get("fps") or 25),
        "total_duration": total,
        "narration_ratio": round(narr_ratio, 4),
        "narration_max": narr_max,
        "narration_seconds": round(narr_dur, 3),
        "shots": shot_entries,
        "entries": entries,
    }
    tl_path = audio_dir / "timeline.json"
    tl_path.write_text(json.dumps(timeline, ensure_ascii=False, indent=2), encoding="utf-8")
    _log(f"total={total:.2f}s entries={len(entries)} narration={narr_dur:.2f}s "
         f"ratio={narr_ratio*100:.1f}% (max {narr_max*100:.0f}%)")
    if narr_ratio > narr_max + 1e-9 and not no_gate:
        raise SystemExit(f"[tts] 旁白占比 {narr_ratio:.2%} > {narr_max:.0%}，不通过")
    return timeline


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("storyboard", help="<ep>/storyboard.json")
    ap.add_argument("--only", default="")
    ap.add_argument("--no-gate", action="store_true")
    a = ap.parse_args()
    run(a.storyboard, only=a.only, no_gate=a.no_gate)


if __name__ == "__main__":
    main()
