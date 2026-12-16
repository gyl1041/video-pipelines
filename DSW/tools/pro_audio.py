#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""P6 · jimeng_pro 音频先行阶段。

参考方案：**先做声音和节奏，再让分镜、画面和剪辑跟上**。
流程：
  1. 调 drama_tts 逐句合成对白 → audio/sXX.wav + audio/timeline.json；
  2. retime_to_beats：按台词实际时长/停顿/情绪峰值回写镜头时长（0.25s 节拍吸附）
     并输出 audio/beats.json（卡点、停顿、能量峰值）；
  3. 生成古风事件音/BGM/环境床，混出完整音轨 audio/master_preview.wav（-14 LUFS）；
  4. 调 pro_script --from-audio 把节拍写回分镜（audio_sync / 运动节奏）。

用法:
  python tools/pro_audio.py <storyboard.json> [--no-tts] [--no-mix] [--keep-tts]
  python tools/pro_audio.py <storyboard.json> --retime-only
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import asset_bible as ab  # noqa: E402
import drama_comfy as dc  # noqa: E402  (loads .env)
import pro_canvas as pc  # noqa: E402
import sfx_mix  # noqa: E402
import audio_design  # noqa: E402

FFMPEG = os.environ.get("FFMPEG") or shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = os.environ.get("FFPROBE") or shutil.which("ffprobe") or "ffprobe"
PRO_SR = 24000
MIX_SR = 48000
LEAD_IN = 0.30

ENERGY_HIGH = ("冷笑", "嘲讽", "愤怒", "爆发", "震惊", "狠", "厉", "哽咽", "嘶", "怒", "急")
ENERGY_LOW = ("平静", "克制", "低沉", "温和", "压抑", "沉默", "冷淡")


def _log(m):
    print(f"[pro_audio {time.strftime('%H:%M:%S')}] {m}", flush=True)


def _run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("cmd failed: " + " ".join(map(str, cmd))[:400] + "\n" + (r.stderr or "")[-1200:])
    return r


def _snap(d, beat=0.25):
    return round(max(beat, round(float(d) / beat) * beat), 3)


# ---------------------------------------------------------------- 节拍回写

def _emotion_energy(shot, entries):
    emos = [str(e.get("emotion") or "") for e in entries]
    emos += [str((d or {}).get("emotion") or "") for d in (shot.get("dialogue") or []) if isinstance(d, dict)]
    txt = " ".join(emos)
    if any(w in txt for w in ENERGY_HIGH) or any("！" in str(e.get("text") or "") or "?" in str(e.get("text") or "")
                                                 for e in entries):
        return "high"
    if any(w in txt for w in ENERGY_LOW):
        return "low"
    return "medium"


def _rewrite_wav_duration(path: Path, new_dur: float, sr=PRO_SR):
    """把单镜 wav 补齐/裁到 new_dur（保留已有语音；仅动尾部）。"""
    with wave.open(str(path), "rb") as w:
        ch, sw, fr = w.getnchannels(), w.getsampwidth(), w.getframerate()
        pcm = w.readframes(w.getnframes())
    want = int(round(new_dur * fr)) * ch * sw
    if want <= len(pcm):
        pcm = pcm[:want]
    else:
        pcm = pcm + b"\x00" * (want - len(pcm))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(ch)
        w.setsampwidth(sw)
        w.setframerate(fr)
        w.writeframes(pcm)


def retime_to_beats(ep_dir, sb, timeline, beat=0.25) -> dict:
    """音频后置：把每镜时长对齐到节拍，写回 timeline/storyboard/beats.json。"""
    ep_dir = Path(ep_dir)
    tl_shots = list(timeline.get("shots") or [])
    entries_all = list(timeline.get("entries") or [])
    by_shot = {}
    for e in entries_all:
        by_shot.setdefault(str(e.get("shot")), []).append(e)
    mode = str(sb.get("duration_mode") or "audio")
    target = sb.get("target_duration")
    target = float(target) if target else None

    rows = []
    for ts in tl_shots:
        sid = str(ts.get("id"))
        cur = float(ts.get("duration") or 0)
        es = by_shot.get(sid) or []
        speech_end = max((float(e.get("local_end") or 0) for e in es), default=0.0)
        speech_start = min((float(e.get("local_start") or 0) for e in es), default=0.0)
        if es:
            needed = _snap(max(1.5, speech_end + 0.30), beat)
        else:
            needed = _snap(max(1.0, cur), beat)
        if mode == "planned":
            desired = _snap(cur, beat)
        elif mode == "audio":
            desired = needed
        else:  # target：保留计划占比，合计对齐 target_duration
            desired = max(_snap(cur, beat), needed)
        rows.append({
            "id": sid, "cur": cur, "needed": needed, "desired": desired,
            "has_dialogue": bool(es), "speech_start": speech_start, "speech_end": speech_end,
            "entries": es,
        })

    if target:
        total = sum(r["desired"] for r in rows)
        diff = target - total
        if abs(diff) > beat / 2 and rows:
            if diff > 0:
                # 按基础时长比例把余量分给各镜（节拍整数倍）
                weight_sum = sum(max(r["desired"], 1.0) for r in rows) or 1.0
                for r in rows:
                    add = round((diff * max(r["desired"], 1.0) / weight_sum) / beat) * beat
                    r["desired"] = _snap(r["desired"] + add, beat)
            else:
                # 只从有富余（desired-need）的镜头里回收
                deficit = total - target
                for _ in range(200):
                    if deficit <= beat / 2:
                        break
                    cand = [r for r in rows if r["desired"] - beat >= r["needed"]]
                    if not cand:
                        break
                    cand.sort(key=lambda r: r["desired"], reverse=True)
                    r = cand[0]
                    r["desired"] = _snap(r["desired"] - beat, beat)
                    deficit -= beat
            # 用最后一镜微调，使合计精确等于 target（四舍五入到 beat）
            diff2 = target - sum(r["desired"] for r in rows)
            if abs(diff2) >= beat / 2:
                last = rows[-1]
                cand = _snap(last["desired"] + diff2, beat)
                if cand >= last["needed"]:
                    last["desired"] = cand
    elif mode == "audio":
        # 无 target 的纯音频驱动：不保留空镜头
        pass

    # 写回 wav / 时间轴
    cursor = 0.0
    new_entries = []
    beat_shots = []
    emotion_peaks = []
    cut_points = []
    shot_by_id = {str(s.get("id")): s for s in (sb.get("shots") or [])}
    for idx, r in enumerate(rows):
        sid = r["id"]
        dur = _snap(r["desired"], beat)
        if dur < r["needed"]:
            dur = r["needed"]
        wav_p = ep_dir / str((shot_by_id.get(sid) or {}).get("audio") or f"audio/{sid}.wav")
        if wav_p.is_file() and abs(dur - r["cur"]) > 1e-3:
            _rewrite_wav_duration(wav_p, dur)
        sh = shot_by_id.get(sid) or {}
        sh["duration"] = dur
        sh["audio"] = f"audio/{sid}.wav"
        ts = tl_shots[idx]
        ts["start"] = round(cursor, 3)
        ts["end"] = round(cursor + dur, 3)
        ts["duration"] = dur
        ts["audio"] = f"audio/{sid}.wav"
        ts["has_dialogue"] = r["has_dialogue"]

        es_new = []
        speech = []
        for e in r["entries"]:
            e = dict(e)
            ls = float(e.get("local_start") or 0)
            le = float(e.get("local_end") or 0)
            if le > dur - 0.05:
                # 极少见：时长被收窄 -> 保证台词不截断
                le = min(le, dur - 0.05)
            e["start"] = round(cursor + ls, 3)
            e["end"] = round(cursor + le, 3)
            e["duration"] = round(le - ls, 3)
            es_new.append(e)
            speech.append({
                "speaker": e.get("speaker"), "text": e.get("text"),
                "local_start": round(ls, 3), "local_end": round(le, 3),
                "start": e["start"], "end": e["end"], "emotion": e.get("emotion", ""),
            })
        new_entries.extend(es_new)
        # 停顿段（镜头内没有语音的区间）
        pauses = []
        spans = sorted((float(x["local_start"]), float(x["local_end"])) for x in es_new)
        prev = 0.0
        for a, b in spans:
            if a - prev >= 0.20:
                pauses.append({"start": round(cursor + prev, 3), "end": round(cursor + a, 3),
                               "duration": round(a - prev, 3)})
            prev = max(prev, b)
        if dur - prev >= 0.20:
            pauses.append({"start": round(cursor + prev, 3), "end": round(cursor + dur, 3),
                           "duration": round(dur - prev, 3)})
        chars = sum(len(str(x.get("text") or "")) for x in speech)
        speech_dur = sum(float(x["local_end"]) - float(x["local_start"]) for x in speech)
        energy = _emotion_energy(sh, es_new)
        beat_shots.append({
            "id": sid, "start": round(cursor, 3), "end": round(cursor + dur, 3),
            "duration": dur, "has_dialogue": r["has_dialogue"],
            "speech": speech, "pauses": pauses, "energy": energy,
            "rhythm_cps": round(chars / speech_dur, 2) if speech_dur > 0 else None,
            "on_beat": True,
            "transition": str(sh.get("transition") or "cut"),
            "is_inner": any(pc.shot_is_inner(x) for x in es_new),
        })
        tr = str(sh.get("transition") or "cut")
        if idx > 0:
            cut_points.append({"shot": sid, "time": round(cursor, 3), "type": tr, "on_beat": True})
        for x in es_new:
            if any(w in str(x.get("emotion") or "") for w in ENERGY_HIGH) \
                    or any(p in str(x.get("text") or "") for p in ("！", "!", "？！", "?")):
                emotion_peaks.append({"shot": sid, "time": x["start"], "emotion": x.get("emotion", ""),
                                      "text": x.get("text", "")})
        cursor = round(cursor + dur, 3)

    # 重算旁白占比
    total = round(cursor, 3)
    narr_dur = sum(float(e.get("duration") or 0) for e in new_entries if pc.shot_is_inner(e))
    narr_ratio = round(narr_dur / total, 4) if total > 0 else 0.0
    narr_max = float(os.environ.get("NARRATION_MAX", "0.20"))

    timeline = dict(timeline)
    timeline.update({
        "fps": int(sb.get("fps") or timeline.get("fps") or 25),
        "total_duration": total,
        "shots": tl_shots,
        "entries": new_entries,
        "narration_ratio": narr_ratio,
        "narration_seconds": round(narr_dur, 3),
        "narration_max": narr_max,
        "mode": mode,
        "target_duration": target,
    })
    beats = {
        "fps": int(sb.get("fps") or 25),
        "beat_s": beat,
        "total_duration": total,
        "target_duration": target,
        "shots": beat_shots,
        "cut_points": cut_points,
        "emotion_peaks": emotion_peaks,
        "narration_ratio": narr_ratio,
        "narration_max": narr_max,
    }
    (ep_dir / "audio" / "timeline.json").write_text(
        json.dumps(timeline, ensure_ascii=False, indent=2), encoding="utf-8")
    (ep_dir / "audio" / "beats.json").write_text(
        json.dumps(beats, ensure_ascii=False, indent=2), encoding="utf-8")
    sb["shots"] = [shot_by_id.get(str(s.get("id"))) or s for s in (sb.get("shots") or [])]
    sb["total_duration"] = total
    (ep_dir / "storyboard.json").write_text(json.dumps(sb, ensure_ascii=False, indent=2), encoding="utf-8")
    _log(f"节拍回写 {mode}: {len(rows)} 镜 / total={total:.2f}s / 旁白 {narr_ratio*100:.1f}% "
         f"(≤{narr_max*100:.0f}%) / cut_points={len(cut_points)}")
    if narr_ratio > narr_max + 1e-9:
        raise SystemExit(f"[pro_audio] 旁白占比 {narr_ratio:.2%} > {narr_max:.0%}，不通过")
    return beats


# ---------------------------------------------------------------- 古风音效合成

def _norm(x, peak=0.85):
    m = max(1e-9, max(abs(v) for v in x))
    k = peak / m
    return [v * k for v in x]


def _noise(n, seed=0):
    r = random.Random(seed)
    return [r.uniform(-1, 1) for _ in range(n)]


def _lowpass(x, fc, sr=PRO_SR):
    a = 1.0 - math.exp(-2.0 * math.pi * fc / sr)
    y, out = 0.0, []
    for v in x:
        y += a * (v - y)
        out.append(y)
    return out


def _highpass(x, fc, sr=PRO_SR):
    lp = _lowpass(x, fc, sr)
    return [a - b for a, b in zip(x, lp)]


def _add_tone(x, start_s, dur_s, freq, amp=1.0, decay=0.4, sr=PRO_SR, harmonics=1.0):
    p = int(start_s * sr)
    n = min(len(x) - p, int(dur_s * sr))
    if p < 0 or n <= 0:
        return
    for j in range(n):
        t = j / sr
        e = math.exp(-t / max(0.01, decay))
        v = math.sin(2 * math.pi * freq * t)
        if harmonics:
            v += harmonics * math.sin(2 * math.pi * freq * 2.01 * t) * 0.4 * math.exp(-t / 0.05)
        x[p + j] += amp * e * v


def _add_noise_burst(x, start_s, dur_s, amp=1.0, decay=0.05, seed=1, lp=None, sr=PRO_SR):
    r = random.Random(seed)
    p = int(start_s * sr)
    n = min(len(x) - p, int(dur_s * sr))
    if p < 0 or n <= 0:
        return
    for j in range(n):
        t = j / sr
        x[p + j] += amp * math.exp(-t / max(0.005, decay)) * r.uniform(-1, 1)


def synth_pro(kind: str, seconds: float | None = None) -> list:
    """程序化古风短剧事件音 / BGM（24k mono）。"""
    if kind in ("room", "wind", "rain", "heartbeat", "door", "whoosh", "footsteps", "pad"):
        # 复用 sfx_mix 的程序化音效（SR=48k -> 降到 24k 由 ffmpeg 统一重采样）
        secs = seconds or (20.0 if kind in ("pad", "wind", "room", "rain") else 2.0)
        return sfx_mix.synth(kind, secs)
    sr = PRO_SR
    if kind == "step":
        n = int(0.28 * sr); x = [0.0] * n
        _add_noise_burst(x, 0.0, 0.10, amp=0.9, decay=0.028, seed=101)
        _add_tone(x, 0.0, 0.16, 72, amp=0.8, decay=0.05, sr=sr, harmonics=0.15)
        return _norm(_lowpass(x, 2600, sr), 0.8)
    if kind == "thud":
        n = int(0.5 * sr); x = [0.0] * n
        _add_tone(x, 0.0, 0.35, 60, amp=1.0, decay=0.07, sr=sr, harmonics=0.15)
        _add_noise_burst(x, 0.0, 0.18, amp=0.5, decay=0.03, seed=102)
        return _norm(_lowpass(x, 1800, sr), 0.9)
    if kind == "breath":
        n = int(1.1 * sr); x = _lowpass(_highpass(_noise(n, 77), 300, sr), 3200, sr)
        for i in range(n):
            t = i / sr
            env = min(1.0, t / 0.30) * math.exp(-max(0.0, t - 0.30) / 0.28)
            x[i] *= env * 0.55
        return _norm(x, 0.5)
    if kind == "cloth":
        n = int(0.55 * sr); raw = _noise(n, 78)
        x = _lowpass(_highpass(raw, 900, sr), 5000, sr)
        for i in range(n):
            t = i / sr
            env = math.sin(math.pi * min(1.0, t / 0.55)) ** 2
            x[i] *= env * 0.5
        return _norm(x, 0.5)
    if kind == "rustle":
        n = int(0.7 * sr); x = _highpass(_noise(n, 79), 1500, sr)
        r = random.Random(80)
        for _ in range(6):
            a = r.randrange(0, max(1, n - 400)); ln = r.randrange(120, 400)
            for j in range(ln):
                if a + j < n:
                    x[a + j] *= 0.6 + 0.4 * r.random()
        for i in range(n):
            t = i / sr
            x[i] *= min(1.0, t / 0.08) * math.exp(-max(0.0, t - 0.08) / 0.25)
        return _norm(x, 0.5)
    if kind == "slap":
        n = int(0.45 * sr)
        x = [0.0] * n
        _add_noise_burst(x, 0.0, 0.18, amp=1.0, decay=0.020, seed=3)
        _add_tone(x, 0.0, 0.25, 95, amp=0.75, decay=0.045, sr=sr, harmonics=0.2)
        _add_noise_burst(x, 0.03, 0.20, amp=0.4, decay=0.05, seed=4)
        return _norm(_lowpass(x, 6000, sr), 0.95)
    if kind == "cup_clink":
        n = int(0.7 * sr); x = [0.0] * n
        for f, a, d in ((1850, 0.7, 0.10), (2730, 0.5, 0.08), (3920, 0.3, 0.05)):
            _add_tone(x, 0.0, 0.5, f, amp=a, decay=d, sr=sr, harmonics=0.0)
        _add_noise_burst(x, 0.0, 0.05, amp=0.3, decay=0.01, seed=7)
        return _norm(x, 0.85)
    if kind == "cup_shatter":
        n = int(1.1 * sr); x = [0.0] * n
        r = random.Random(11)
        for i in range(16):
            t = r.uniform(0.0, 0.55)
            f = r.uniform(1800, 5200)
            _add_tone(x, t, r.uniform(0.12, 0.35), f, amp=r.uniform(0.25, 0.6),
                      decay=r.uniform(0.03, 0.12), sr=sr, harmonics=0.0)
        _add_noise_burst(x, 0.0, 0.35, amp=0.55, decay=0.05, seed=12)
        return _norm(_highpass(x, 900, sr), 0.9)
    if kind == "strings_tension":
        n = int((seconds or 4.0) * sr); x = [0.0] * n
        for i in range(n):
            t = i / sr
            env = min(1.0, t / 0.6) * min(1.0, ((n / sr) - t) / 0.8)
            v = (0.5 * math.sin(2 * math.pi * 110 * t)
                 + 0.4 * math.sin(2 * math.pi * 116.5 * t)
                 + 0.25 * math.sin(2 * math.pi * 220 * t + 0.3 * math.sin(2 * math.pi * 0.7 * t))
                 + 0.12 * math.sin(2 * math.pi * 311 * t))
            trem = 0.75 + 0.25 * math.sin(2 * math.pi * 5.2 * t)
            x[i] = env * trem * v
        return _norm(_lowpass(x, 2200, sr), 0.5)
    if kind == "candle":
        n = int((seconds or 2.5) * sr); x = [0.0] * n
        base = _lowpass(_noise(n, 33), 900, sr)
        r = random.Random(34)
        for i in range(n):
            x[i] = 0.18 * base[i]
        for _ in range(max(2, n // (sr // 5))):
            p = r.randrange(0, max(1, n - 200))
            ln = r.randrange(40, 160)
            amp = r.uniform(0.15, 0.45)
            for j in range(ln):
                if p + j < n:
                    x[p + j] += amp * math.exp(-j / 30.0) * r.uniform(-1, 1)
        return _norm(x, 0.45)
    if kind in ("drum_hit", "drum_roll"):
        if kind == "drum_hit":
            n = int(0.9 * sr); x = [0.0] * n
            for i in range(n):
                t = i / sr
                f = 52 + 50 * math.exp(-t / 0.06)
                x[i] = math.exp(-t / 0.18) * math.sin(2 * math.pi * f * t)
            _add_noise_burst(x, 0.0, 0.12, amp=0.35, decay=0.02, seed=41)
            return _norm(x, 0.95)
        secs = seconds or 3.0
        n = int(secs * sr); x = [0.0] * n
        t = 0.0
        while t < secs - 0.3:
            y = [0.0] * int(0.7 * sr)
            for i in range(len(y)):
                tt = i / sr
                y[i] = math.exp(-tt / 0.16) * math.sin(2 * math.pi * (55 + 45 * math.exp(-tt / 0.05)) * tt)
            p = int(t * sr)
            for i, v in enumerate(y):
                if p + i < n:
                    x[p + i] += v * (0.9 if int(t / 0.5) % 2 == 0 else 0.65)
            t += 0.5
        return _norm(x, 0.85)
    if kind == "pulse":
        n = int((seconds or 3.0) * sr); x = [0.0] * n
        for i in range(n):
            t = i / sr
            e = max(0.0, math.sin(2 * math.pi * 2.2 * t)) ** 4
            x[i] = e * (0.55 * math.sin(2 * math.pi * 70 * t) + 0.2 * math.sin(2 * math.pi * 280 * t))
        return _norm(x, 0.6)
    if kind == "needle":
        n = int(0.55 * sr); x = [0.0] * n
        r = random.Random(51)
        for i in range(n):
            t = i / sr
            env = math.exp(-t / 0.03)
            x[i] = env * r.uniform(-1, 1) * 0.8
        _add_tone(x, 0.02, 0.35, 3600, amp=0.55, decay=0.07, sr=sr, harmonics=0.0)
        return _norm(_highpass(x, 1800, sr), 0.8)
    if kind == "bell":
        n = int(2.6 * sr); x = [0.0] * n
        for f, a, d in ((196, 1.0, 0.9), (392, 0.45, 0.7), (588, 0.25, 0.5), (782, 0.15, 0.35)):
            _add_tone(x, 0.0, 2.4, f, amp=a, decay=d, sr=sr, harmonics=0.0)
        return _norm(x, 0.75)
    if kind == "wood_break":
        n = int(0.9 * sr); x = [0.0] * n
        _add_noise_burst(x, 0.0, 0.25, amp=0.9, decay=0.04, seed=61)
        _add_noise_burst(x, 0.12, 0.35, amp=0.55, decay=0.06, seed=62)
        _add_tone(x, 0.0, 0.35, 120, amp=0.7, decay=0.06, sr=sr, harmonics=0.3)
        return _norm(_lowpass(x, 3500, sr), 0.95)
    if kind == "sword":
        n = int(0.9 * sr); x = [0.0] * n
        for i in range(n):
            t = i / sr
            env = min(1.0, t / 0.04) * math.exp(-t / 0.22)
            x[i] = env * (0.5 * math.sin(2 * math.pi * (900 + 1400 * t) * t)
                          + 0.25 * math.sin(2 * math.pi * 3100 * t))
        _add_noise_burst(x, 0.0, 0.15, amp=0.35, decay=0.03, seed=71)
        return _norm(_highpass(x, 500, sr), 0.85)
    if kind == "paper":
        n = int(1.0 * sr); x = _noise(n, 81)
        r = random.Random(82)
        for i in range(n):
            x[i] = x[i] * (0.3 + 0.7 * (math.sin(2 * math.pi * 3.1 * i / sr) * 0.5 + 0.5))
        x = _highpass(_lowpass(x, 6000, sr), 1200, sr)
        for _ in range(10):
            p = r.randrange(0, max(1, n - 400))
            amp = r.uniform(0.2, 0.5)
            for j in range(300):
                if p + j < n:
                    x[p + j] += amp * math.exp(-j / 60.0) * r.uniform(-1, 1)
        return _norm(x, 0.55)
    if kind == "rain_drop":
        n = int((seconds or 2.0) * sr); x = [0.0] * n
        r = random.Random(91)
        for _ in range(max(4, int((seconds or 2.0) * 14))):
            t = r.uniform(0, (seconds or 2.0) - 0.1)
            f = r.uniform(1500, 3800)
            _add_tone(x, t, 0.08, f, amp=r.uniform(0.25, 0.6), decay=0.02, sr=sr, harmonics=0.0)
        return _norm(_highpass(x, 800, sr), 0.55)
    if kind == "guqin":
        secs = seconds or 6.0
        n = int(secs * sr); x = [0.0] * n
        notes = [146.83, 174.61, 196.0, 220.0, 261.63, 293.66]  # D3 F3 G3 A3 C4 D4 五声音阶
        r = random.Random(101)
        t = 0.0
        while t < secs - 0.8:
            f = r.choice(notes)
            _add_tone(x, t, min(3.0, secs - t), f, amp=0.6, decay=0.9, sr=sr, harmonics=0.35)
            _add_tone(x, t, min(3.0, secs - t), f * 2, amp=0.12, decay=0.4, sr=sr, harmonics=0.0)
            t += r.uniform(0.65, 1.35)
        return _norm(_lowpass(x, 3000, sr), 0.55)
    if kind in ("tense_guqin", "bgm_tense_guqin"):
        secs = seconds or 24.0
        n = int(secs * sr); x = [0.0] * n
        # 低频 drone
        for i in range(n):
            t = i / sr
            env = min(1.0, t / 1.0) * min(1.0, (secs - t) / 1.5)
            x[i] = env * 0.35 * (0.5 * math.sin(2 * math.pi * 73.42 * t)
                                 + 0.35 * math.sin(2 * math.pi * 110 * t)
                                 + 0.15 * math.sin(2 * math.pi * 146.83 * t))
        gq = synth_pro("guqin", secs)
        for i in range(min(n, len(gq))):
            x[i] += 0.5 * gq[i]
        # 远鼓点（每 2s 一记低沉心跳）
        for k in range(0, int(secs), 2):
            _add_tone(x, float(k), 0.7, 58, amp=0.35, decay=0.16, sr=sr, harmonics=0.1)
        return _norm(_lowpass(x, 3200, sr), 0.55)
    if kind in ("dark_drum", "bgm_dark_drum"):
        secs = seconds or 24.0
        n = int(secs * sr); x = [0.0] * n
        for i in range(n):
            t = i / sr
            env = min(1.0, t / 1.2) * min(1.0, (secs - t) / 1.5)
            x[i] = env * 0.28 * (math.sin(2 * math.pi * 55 * t) + 0.4 * math.sin(2 * math.pi * 82.4 * t))
        for k in range(0, int(secs) - 1, 2):
            hit = synth_pro("drum_hit", None)
            p = int(k * sr)
            for j, v in enumerate(hit[: int(0.8 * sr)]):
                if p + j < n:
                    x[p + j] += 0.5 * v
        return _norm(_lowpass(x, 2500, sr), 0.6)
    if kind in ("suspense_pulse", "bgm_suspense_pulse"):
        secs = seconds or 20.0
        n = int(secs * sr); x = [0.0] * n
        for i in range(n):
            t = i / sr
            env = min(1.0, t / 1.0) * min(1.0, (secs - t) / 1.5)
            e = max(0.0, math.sin(2 * math.pi * 1.5 * t)) ** 3
            x[i] = env * (0.45 * e * math.sin(2 * math.pi * 65 * t)
                          + 0.16 * math.sin(2 * math.pi * 220 * t))
            if int(t * 8) % 32 == 0:
                x[i] += 0.12 * math.sin(2 * math.pi * 1200 * t)
        return _norm(_lowpass(x, 2600, sr), 0.5)
    if kind in ("bgm_pad", "pad_dark"):
        secs = seconds or 20.0
        n = int(secs * sr); x = [0.0] * n
        for i in range(n):
            t = i / sr
            env = min(1.0, t / 1.5) * min(1.0, (secs - t) / 1.5)
            x[i] = env * (0.35 * math.sin(2 * math.pi * 110 * t)
                          + 0.24 * math.sin(2 * math.pi * 164.81 * t)
                          + 0.18 * math.sin(2 * math.pi * 220 * t))
        return _norm(_lowpass(x, 900, sr), 0.4)
    raise ValueError(f"未知 pro 音效: {kind}")


SFX_ALIASES = {
    "耳光": "slap", "扇耳光": "slap", "slap": "slap",
    "酒杯碰撞": "cup_clink", "碰杯": "cup_clink", "cup_clink": "cup_clink",
    "酒杯碎裂": "cup_shatter", "碎杯": "cup_shatter", "cup_shatter": "cup_shatter",
    "压抑弦乐": "strings_tension", "悬疑弦乐": "strings_tension",
    "弦乐": "strings_tension", "strings": "strings_tension", "strings_tension": "strings_tension",
    "低频心跳": "heartbeat", "心跳": "heartbeat", "heartbeat": "heartbeat",
    "烛火": "candle", "烛火声": "candle", "candle": "candle",
    "爆发鼓点": "drum_hit", "鼓点": "drum_hit", "大鼓": "drum_hit",
    "沉重鼓点": "drum_hit", "drum": "drum_hit", "drum_hit": "drum_hit",
    "鼓点渐强": "drum_roll", "鼓滚": "drum_roll", "drum_roll": "drum_roll",
    "电子脉冲": "pulse", "脉冲": "pulse", "pulse": "pulse",
    "银针破空": "needle", "银针": "needle", "needle": "needle",
    "沉重钟鸣": "bell", "钟鸣": "bell", "钟声": "bell", "bell": "bell",
    "木门碎裂": "wood_break", "木门": "wood_break", "wood_break": "wood_break",
    "踹门": "door", "撞门": "door", "开门": "door", "关门": "door", "门": "door",
    "利刃出鞘": "sword", "拔剑": "sword", "剑": "sword", "sword": "sword",
    "纸张飘落": "paper", "密信": "paper", "纸张": "paper", "paper": "paper",
    "雨滴": "rain_drop", "雨滴落伞": "rain_drop", "rain_drop": "rain_drop",
    "雨": "rain", "雨声": "rain", "rain": "rain",
    "脚步声": "footsteps", "脚步": "footsteps", "footsteps": "footsteps",
    "风声": "wind", "风": "wind", "wind": "wind",
    "whoosh": "whoosh", "转场风声": "whoosh",
    "古琴": "guqin", "古琴泛音": "guqin", "guqin": "guqin",
}

BGM_ALIASES = {
    "tense_guqin": "tense_guqin", "古琴": "tense_guqin", "压抑": "tense_guqin",
    "dark_drum": "dark_drum", "暗黑鼓": "dark_drum",
    "suspense_pulse": "suspense_pulse", "悬疑脉冲": "suspense_pulse",
    "pad": "bgm_pad", "bgm_pad": "bgm_pad", "pad_dark": "bgm_pad",
}

# 每种音效默认设计时长
SFX_SECONDS = {
    "slap": 0.45, "cup_clink": 0.7, "cup_shatter": 1.1, "strings_tension": 4.0,
    "heartbeat": 2.0, "candle": 2.5, "drum_hit": 0.9, "drum_roll": 3.0,
    "pulse": 3.0, "needle": 0.55, "bell": 2.6, "wood_break": 0.9,
    "sword": 0.9, "paper": 1.0, "rain_drop": 2.0, "guqin": 6.0,
    "room": 20.0, "wind": 20.0, "rain": 20.0, "whoosh": 0.9,
    "footsteps": 10.0, "door": 1.6, "tense_guqin": 24.0,
    "dark_drum": 24.0, "suspense_pulse": 20.0, "bgm_pad": 20.0,
}


def _sfx_root(ep_dir: Path) -> Path:
    root = os.environ.get("SFX_ASSETS") or str(
        Path(os.environ.get("AV_DATA", "/data/projects")) / "assets" / "sfx")
    p = Path(root) / "generated" / "pro"
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / ".write_test"
        probe.write_text("ok")
        probe.unlink()
        return p
    except Exception:
        p2 = Path(ep_dir) / "audio" / "sfx_cache"
        p2.mkdir(parents=True, exist_ok=True)
        return p2


def _ensure_pro_asset(ep_dir: Path, kind: str, variant=None) -> Path:
    kind = SFX_ALIASES.get(kind, kind)
    root = _sfx_root(ep_dir)
    # library 优先（用户可放真实素材）
    lib = root.parent.parent / "library"
    for ext in (".wav", ".mp3", ".flac"):
        for nm in (f"{kind}{ext}", f"pro_{kind}{ext}"):
            if (lib / nm).is_file():
                return lib / nm
    # 变体目录优先: library/<kind>/*.{wav,mp3,flac}（随机选一份，避免重复感）
    vdir = lib / kind
    if vdir.is_dir():
        variants = sorted(x for x in vdir.iterdir() if x.suffix.lower() in (".wav", ".mp3", ".flac"))
        if variants:
            if isinstance(variant, int):
                return variants[variant % len(variants)]
            return random.choice(variants)
    p = root / f"{kind}.wav"
    if p.is_file() and p.stat().st_size > 100:
        return p
    secs = SFX_SECONDS.get(kind, 2.0)
    samples = synth_pro(kind, secs)
    sr = MIX_SR if kind in ("room", "wind", "rain", "heartbeat", "door", "whoosh", "footsteps") else PRO_SR
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(b"".join(
            struct.pack("<h", int(max(-1.0, min(1.0, v)) * 32767)) for v in samples))
    _log(f"生成音效 {kind} ({secs:.1f}s) -> {p.name}")
    return p


def _map_event_kind(name: str) -> str:
    nm = str(name or "").strip()
    if nm in SFX_ALIASES:
        return SFX_ALIASES[nm]
    low = nm.lower()
    for k, v in SFX_ALIASES.items():
        if k.lower() in low:
            return v
    return nm


def build_sfx_plan(sb: dict, timeline: dict, ep_dir: Path, beats: dict | None = None) -> dict:
    """按分镜/音频设计生成完整混音计划（ambience / bgm / events，绝对时间 + 文件）。"""
    proj = pc.load_project(ep_dir)
    design = {}
    for src in (proj.get("audio_design") or {}, sb.get("audio_design") or {}):
        if isinstance(src, dict):
            design.update(src)
    # 默认：室内环境床 + 暗色 pad，避免死寂
    ambience = design.get("ambience")
    if not isinstance(ambience, list):
        ambience = None
    if isinstance(design.get("ambience"), list) and design.get("ambience"):
        ambience = design.get("ambience")
    if not ambience:
        ambience = [{"type": "room", "gain_db": -34, "duck": True}]
    bgm = design.get("bgm")
    if bgm is None:
        bgm = {"preset": "bgm_pad", "gain_db": -30, "duck": True, "loop": True}
    if isinstance(bgm, str):
        bgm = {"preset": bgm, "gain_db": -28, "duck": True, "loop": True}

    tl_shots = {str(x.get("id")): x for x in (timeline.get("shots") or [])}
    beat_shots = {str(x.get("id")): x for x in ((beats or {}).get("shots") or [])}
    entries_by_shot = {}
    for e in timeline.get("entries") or []:
        entries_by_shot.setdefault(str(e.get("shot")), []).append(e)

    events = []
    for sh in sb.get("shots") or []:
        sid = str(sh.get("id"))
        ts = tl_shots.get(sid) or {}
        shot_start = float(ts.get("start") or 0)
        shot_dur = float(ts.get("duration") or sh.get("duration") or 0)
        es = entries_by_shot.get(sid) or []
        first_speech_local = min((float(e.get("local_start") or 0) for e in es), default=0.18)
        for item in (sh.get("sfx") or []):
            if isinstance(item, str):
                item = {"type": item}
            if not isinstance(item, dict):
                continue
            raw = item.get("type") or item.get("kind") or item.get("event") or ""
            kind = _map_event_kind(raw)
            if not kind:
                continue
            at = item.get("at")
            off = item.get("offset")
            if off is None:
                if at in ("speech", "dialogue", "line"):
                    off = first_speech_local + float(item.get("delta", 0.0))
                elif at == "end":
                    off = max(0.0, shot_dur - 0.4)
                elif at == "cut":
                    off = 0.0
                else:
                    off = 0.18
            t = shot_start + float(off)
            events.append({
                "shot": sid, "type": kind, "start": round(t, 3),
                "gain_db": float(item.get("gain_db", -11 if kind in ("slap", "cup_shatter", "drum_hit") else -15)),
                "label": raw,
            })
        # 转场：wind / candle_flash 自动加环境点缀（宁缺勿滥）
        tr = str(sh.get("transition") or "cut")
        if tr == "wind":
            events.append({"shot": sid, "type": "whoosh", "start": max(0.0, shot_start - 0.15),
                           "gain_db": -18, "label": "wind"})
        # 情绪峰值：高能量且没有任何事件时加一记低鼓，避免爆发镜无声
        bs = beat_shots.get(sid) or {}
        energy = str(bs.get("energy") or sh.get("energy") or "")
        has_ev = any(e["shot"] == sid for e in events)
        if energy == "high" and not has_ev and es:
            events.append({"shot": sid, "type": "drum_hit",
                           "start": round(shot_start + first_speech_local, 3),
                           "gain_db": -18, "label": "energy_hit"})

    # 显式 audio_design.events（支持 shot+relative 或绝对 start）
    for item in (design.get("events") or []):
        if not isinstance(item, dict):
            continue
        kind = _map_event_kind(item.get("type") or item.get("kind") or "")
        if not kind:
            continue
        if "start" in item:
            t = float(item["start"])
        else:
            sid = str(item.get("shot") or "")
            ts = tl_shots.get(sid) or {}
            t = float(ts.get("start") or 0) + float(item.get("offset") or 0)
        events.append({"shot": item.get("shot"), "type": kind, "start": round(t, 3),
                       "gain_db": float(item.get("gain_db", -14)),
                       "label": item.get("label") or kind})

    # ---- audio_design：sfx_plan / beats 解析（P0：at_ratio / speech / 脚步序列 / breath）
    try:
        ad_events = audio_design.parse_events(sb, timeline)
    except Exception as exc:
        _log(f"[warn] audio_design 解析失败: {exc}")
        ad_events = []
    if ad_events:
        events = []
        for ae in ad_events:
            events.append({
                "shot": ae.get("shot"), "type": ae.get("kind"), "kind": ae.get("kind"),
                "start": float(ae.get("start", 0.0)), "gain_db": float(ae.get("gain_db", -15)),
                "label": ae.get("label"), "pitch": ae.get("pitch"),
                "variant": ae.get("variant"), "sync_to_motion": ae.get("sync_to_motion"),
                "sync": ae.get("sync_to_motion"), "source": ae.get("source"),
            })
    # 运动吸附（P1，若镜头剪辑已存在）
    if events and os.environ.get("SFX_SNAP", "1") not in ("0", "false", "False"):
        try:
            events, srep = audio_design.snap_events_to_motion(events, ep_dir, timeline)
            if srep.get("total"):
                _log(f"动作吸附 {srep['moved']}/{srep['total']}（窗口 {0.6}s）")
        except Exception as exc:
            _log(f"[warn] 动作吸附跳过: {exc}")
    events.sort(key=lambda e: e["start"])
    amb_resolved = []
    for a in ambience:
        if not isinstance(a, dict):
            a = {"type": str(a)}
        kind = str(a.get("type") or "room")
        amb_resolved.append({
            "type": kind, "file": str(_ensure_pro_asset(ep_dir, kind)),
            "gain_db": float(a.get("gain_db", -34)), "fade_ms": float(a.get("fade_ms", 1500)),
            "duck": bool(a.get("duck", True)),
        })
    bgm_resolved = None
    if bgm:
        if isinstance(bgm, str):
            bgm = {"preset": bgm}
        preset = str(bgm.get("preset") or bgm.get("type") or "bgm_pad")
        preset = BGM_ALIASES.get(preset, preset)
        if bgm.get("file"):
            f = Path(str(bgm["file"]))
            if not f.is_absolute():
                f = ep_dir / f
            if not f.is_file():
                f = Path(_ensure_pro_asset(ep_dir, preset))
        else:
            f = _ensure_pro_asset(ep_dir, preset)
        bgm_resolved = {
            "preset": preset, "file": str(f),
            "gain_db": float(bgm.get("gain_db", -28)),
            "duck": bool(bgm.get("duck", True)),
            "loop": bool(bgm.get("loop", True)),
            "fade_ms": float(bgm.get("fade_ms", 900)),
        }
    # 场景位置 → 混响预设（让动作声"在场景里"而不是贴脸）
    loc_of = {}
    sb_bible = sb.get("scene_bible") or {}
    for sh in sb.get("shots") or []:
        sid = str(sh.get("id") or "")
        loc = str(sh.get("location") or "")
        sc = sb_bible.get(str(sh.get("scene") or "")) or {}
        if not loc:
            loc = str(sc.get("location") or "")
        loc_of[sid] = loc
    for e in events:
        if e.get("kind") and e.get("type") in (None, ""):
            e["type"] = e["kind"]
        e["file"] = str(_ensure_pro_asset(ep_dir, e["type"], variant=e.get("variant")))
        if e.get("reverb_filter") is None:
            kind = e.get("type")
            if kind not in ("breath", "heartbeat", "wind", "rain"):
                rv = audio_design.scene_reverb(loc_of.get(str(e.get("shot") or ""), ""))
                if rv:
                    e["reverb_filter"] = rv
        if not e.get("pitch") and e.get("type") in ("step", "cloth", "rustle", "slap"):
            e["pitch"] = round(random.uniform(0.95, 1.05), 3)
    plan = {"ambience": amb_resolved, "bgm": bgm_resolved, "events": events}
    (ep_dir / "audio" / "sfx_plan.json").write_text(
        json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    return plan


def mix_audio(ep_dir, sb, timeline, out_wav: Path, plan: dict | None = None,
              preview: bool = False) -> Path:
    """对白 + 环境床 + BGM + 事件音混音，-14 LUFS；edit.py 也复用此函数。"""
    ep_dir = Path(ep_dir)
    out_wav = Path(out_wav)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    total_dur = float(timeline.get("total_duration") or 0)
    if total_dur <= 0:
        total_dur = sum(float(x.get("duration") or 0) for x in timeline.get("shots") or [])
    tmp = Path(tempfile.mkdtemp(prefix="_pro_audio_"))
    try:
        # 1) 对白轨拼接 + -12 LUFS
        wav_list = []
        for ts in timeline.get("shots") or []:
            wp = ep_dir / str(ts.get("audio") or f"audio/{ts.get('id')}.wav")
            if not wp.is_file():
                raise SystemExit(f"[pro_audio] 缺镜头音频 {wp}")
            wav_list.append(wp)
        if not wav_list:
            raise SystemExit("[pro_audio] timeline 没有镜头音频")
        ac = tmp / "concat.txt"
        ac.write_text("".join(f"file '{p.as_posix()}'\n" for p in wav_list), encoding="utf-8")
        dialog = tmp / "dialog_raw.wav"
        _run([FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(ac),
              "-ar", str(MIX_SR), "-ac", "2", "-t", f"{total_dur:.3f}", str(dialog)])
        dialog_n = tmp / "dialog_norm.wav"
        _run([FFMPEG, "-y", "-loglevel", "error", "-i", str(dialog),
              "-af", "loudnorm=I=-12:TP=-1.5:LRA=7", "-ar", str(MIX_SR), "-ac", "2", str(dialog_n)])

        if plan is None:
            plan = build_sfx_plan(sb, timeline, ep_dir)
        amb = plan.get("ambience") or []
        evs = plan.get("events") or []
        bgm = plan.get("bgm") or None
        if not amb and not evs and not bgm:
            _run([FFMPEG, "-y", "-loglevel", "error", "-i", str(dialog_n),
                  "-af", "loudnorm=I=-14:TP=-1.5:LRA=9", "-ar", str(MIX_SR), "-ac", "2", str(out_wav)])
            return out_wav

        inputs = ["-i", str(dialog_n)]
        filters = []
        afmt = "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"
        amb_duck = [bool(a.get("duck", True)) for a in amb]
        bgm_duck = bool(bgm and bgm.get("duck", True))
        n_sc = sum(1 for d in amb_duck if d) + (1 if bgm_duck else 0)
        if n_sc:
            filters.append("[0:a]asplit=2[voice0][scraw]")
            filters.append(f"[voice0]{afmt}[voice]")
            if n_sc == 1:
                filters.append(f"[scraw]{afmt}[vsc0]")
            else:
                filters.append(f"[scraw]{afmt},asplit={n_sc}" +
                               "".join(f"[vsc{j}]" for j in range(n_sc)))
            mix_labels = ["[voice]"]
        else:
            filters.append(f"[0:a]{afmt}[voice]")
            mix_labels = ["[voice]"]
        sc_i = 0
        idx = 1
        for i, a in enumerate(amb):
            inputs += ["-stream_loop", "-1", "-i", a["file"]]
            fade = min(float(a.get("fade_ms", 1500)) / 1000.0, max(0.5, total_dur / 4))
            base = (f"[{idx}:a]atrim=0:{total_dur:.3f},asetpts=N/SR/TB,"
                    f"volume={float(a.get('gain_db', -34))}dB,"
                    f"afade=t=in:st=0:d={fade:.2f},"
                    f"afade=t=out:st={max(0.0, total_dur - fade):.2f}:d={fade:.2f},")
            if amb_duck[i]:
                filters.append(base + f"{afmt}[ambraw{i}]")
                filters.append(
                    f"[ambraw{i}][vsc{sc_i}]sidechaincompress=threshold=0.03:ratio=6:"
                    f"attack=30:release=450,{afmt}[amb{i}]")
                sc_i += 1
            else:
                filters.append(base + f"{afmt}[amb{i}]")
            mix_labels.append(f"[amb{i}]")
            idx += 1
        for i, e in enumerate(evs):
            st = float(e.get("start", 0))
            if st >= total_dur - 0.05 or st < -1.0:
                continue
            st = max(0.0, st)
            inputs += ["-i", e["file"]]
            ms = int(st * 1000)
            pref = ""
            _p = e.get("pitch")
            if _p and abs(float(_p) - 1.0) > 1e-3:
                pref += (f"asetrate={MIX_SR}*{float(_p):.3f},aresample={MIX_SR},"
                         f"atempo={1.0/float(_p):.3f},")
            _rv = str(e.get("reverb_filter") or "")
            if _rv:
                pref += _rv + ","
            filters.append(
                f"[{idx}:a]{pref}adelay={ms}|{ms},volume={float(e.get('gain_db', -15))}dB,{afmt}[ev{i}]")
            mix_labels.append(f"[ev{i}]")
            idx += 1
        if bgm:
            if bgm.get("loop", True):
                inputs += ["-stream_loop", "-1"]
            inputs += ["-i", bgm["file"]]
            fade = min(float(bgm.get("fade_ms", 900)) / 1000.0, max(0.4, total_dur / 4))
            filters.append(
                f"[{idx}:a]atrim=0:{total_dur:.3f},asetpts=N/SR/TB,"
                f"volume={float(bgm.get('gain_db', -28))}dB,"
                f"afade=t=in:st=0:d={fade:.2f},"
                f"afade=t=out:st={max(0.0, total_dur - fade):.2f}:d={fade:.2f},{afmt}[bed]")
            if bgm_duck:
                filters.append(
                    f"[bed][vsc{sc_i}]sidechaincompress=threshold=0.02:ratio=8:"
                    f"attack=30:release=400,{afmt}[bgmd]")
                sc_i += 1
                mix_labels.append("[bgmd]")
            else:
                mix_labels.append("[bed]")
            idx += 1
        mix = "".join(mix_labels)
        filters.append(f"{mix}amix=inputs={len(mix_labels)}:duration=first:normalize=0,"
                       f"loudnorm=I=-14:TP=-1.5:LRA=9,alimiter=limit=0.95,{afmt}[aout]")
        cmd = [FFMPEG, "-y", "-loglevel", "error", *inputs,
               "-filter_complex", ";".join(filters),
               "-map", "[aout]", "-ar", str(MIX_SR), "-ac", "2",
               "-c:a", "pcm_s16le", str(out_wav)]
        _run(cmd)
        _log(f"混音完成 {out_wav.name} (events={len(evs)}, amb={len(amb)}, bgm={bool(bgm)}, "
             f"{'preview' if preview else 'final'})")
        return out_wav
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run(storyboard_path, no_tts=False, no_mix=False, keep_tts=False, retime_only=False):
    sb_path = Path(storyboard_path).resolve()
    ep_dir = sb_path.parent
    sb, shots = ab.load_storyboard(sb_path)
    if not no_tts and not retime_only:
        import drama_tts
        _log("步骤 1/3：逐句对白 TTS（drama_tts）")
        drama_tts.run(str(sb_path), keep_tts=keep_tts)
        sb, shots = ab.load_storyboard(sb_path)
    tl_p = ep_dir / "audio" / "timeline.json"
    if not tl_p.is_file():
        raise SystemExit(f"[pro_audio] 缺少 {tl_p}（先跑 TTS 或 --no-tts 前需已有 timeline）")
    timeline = pc.read_json(tl_p)
    _log("步骤 2/3：按台词/停顿/情绪节拍回写时长 + beats.json")
    beats = retime_to_beats(ep_dir, sb, timeline, beat=float(sb.get("beat_s") or 0.25))
    # 分镜反推（写 audio_sync / 节奏提示）
    try:
        import pro_script
        pro_script.reverse_from_audio(ep_dir)
    except Exception as e:
        _log(f"[warn] reverse_from_audio 跳过: {e}")
    if retime_only or no_mix:
        return beats
    _log("步骤 3/3：生成古风音效/BGM/环境床并混出 master_preview.wav")
    sb, shots = ab.load_storyboard(sb_path)
    timeline = pc.read_json(tl_p)
    plan = build_sfx_plan(sb, timeline, ep_dir, beats)
    out = ep_dir / "audio" / "master_preview.wav"
    mix_audio(ep_dir, sb, timeline, out, plan=plan, preview=True)
    # 记录摘要
    report = {
        "total_duration": timeline.get("total_duration"),
        "narration_ratio": timeline.get("narration_ratio"),
        "events": len(plan.get("events") or []),
        "ambience": [a.get("type") for a in plan.get("ambience") or []],
        "bgm": (plan.get("bgm") or {}).get("preset"),
        "energy_peaks": len(beats.get("emotion_peaks") or []),
        "master_preview": "audio/master_preview.wav",
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    (ep_dir / "audio" / "audio_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    _log(f"音频先行完成：{out} · {report['total_duration']}s · events={report['events']} · "
         f"bgm={report['bgm']}")
    return beats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("storyboard", help="<ep>/storyboard.json")
    ap.add_argument("--no-tts", action="store_true", help="复用已有 audio/*.wav + timeline")
    ap.add_argument("--no-mix", action="store_true", help="只回写节拍，不混 master_preview")
    ap.add_argument("--retime-only", action="store_true", help="同 --no-tts --no-mix")
    ap.add_argument("--keep-tts", action="store_true")
    a = ap.parse_args()
    run(a.storyboard, no_tts=a.no_tts, no_mix=a.no_mix, keep_tts=a.keep_tts,
        retime_only=a.retime_only)


if __name__ == "__main__":
    main()
