#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
小说推文：shots.json + series.json -> 多角色配音 -> video.json（shot 场景）

shots.json:
{
  "series": "长夜将至", "episode": 1,
  "shots": [
    { "speaker": "旁白|林昭|苏晚", "text": "...", "visual": "...",
      "camera": "zoomIn|zoomOut|panLeft|panRight", "elements": [...] }
  ]
}
series.json: characters.<名>.voice 决定音色，缺失则用 narrator_voice。

用法: py tools\tts_multi.py projects\novel\长夜将至\ep01\shots.json
"""
import os
import argparse
import json
import shutil
import sys
import time
import wave
from pathlib import Path

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
# whiteboard 模块在 import 时读取 FFMPEG/FFPROBE（默认是 Windows 路径）；Linux 容器里给系统 ffmpeg 兜底
for _k, _bin in (("FFMPEG", "ffmpeg"), ("FFPROBE", "ffprobe")):
    if not os.environ.get(_k) or not Path(os.environ[_k]).exists():
        _p = shutil.which(_bin)
        if _p:
            os.environ[_k] = _p
sys.path.insert(0, os.environ.get("WHITEBOARD_ROOT", "/opt/whiteboard"))
sys.stdout.reconfigure(encoding="utf-8")
import make_whiteboard as wb  # noqa: E402

GAP_MS = 260
# 镜内节奏：shots.json 的 pace 控制语速，避免所有台词一个调
PACE_SPEED = {"slow": 0.90, "normal": 1.0, "fast": 1.08}

# IndexTTS 情绪向量 8 维顺序（见 indextts/infer_v2_5.py normalize_emo_vec）
EMO_DIMS = ("happy", "angry", "sad", "afraid", "disgusted", "melancholic", "surprised", "calm")
EMO_ALIAS = {
    "高兴": "happy", "开心": "happy", "怒": "angry", "生气": "angry", "愤怒": "angry",
    "悲": "sad", "伤心": "sad", "难过": "sad", "怕": "afraid", "害怕": "afraid",
    "厌恶": "disgusted", "嫌弃": "disgusted", "低落": "melancholic", "压抑": "melancholic",
    "意外": "surprised", "惊讶": "surprised", "平静": "calm", "冷静": "calm",
}


def emo_vector_of(spec):
    """把 shots.json 里的 emo 写法转成 8 维向量：
       "angry" / "愤怒"  -> 单一情绪 0.8
       {"calm":0.3,"angry":0.5} -> 混合
       [0.1,0,0,0,0,0,0,0.3]    -> 直接用
       缺省 -> None（沿用参考音频本身的情绪，这是"全片一个调"的老路）
    """
    if spec is None or spec == "":
        return None
    if isinstance(spec, (list, tuple)):
        v = [float(x) for x in spec]
        return v if len(v) == len(EMO_DIMS) else None
    if isinstance(spec, str):
        spec = {spec: 0.8}
    if not isinstance(spec, dict):
        return None
    vec = [0.0] * len(EMO_DIMS)
    for k, x in spec.items():
        name = EMO_ALIAS.get(k, k)
        if name not in EMO_DIMS:
            print(f"[tts] 未知情绪 {k}，已忽略（可用 {', '.join(EMO_DIMS)}）")
            continue
        vec[EMO_DIMS.index(name)] = float(x)
    return vec if any(vec) else None


def _wav_dur_ms(path):
    with wave.open(str(path)) as w:
        return int(round(w.getnframes() / w.getframerate() * 1000))


def _write_silence(path, dur_ms, rate=24000):
    path.parent.mkdir(parents=True, exist_ok=True)
    n = max(1, int(round(rate * dur_ms / 1000.0)))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * n)


def _pad_wav(path, dur_ms):
    """对白镜若写了 duration_s（表演留白/反应停顿），不足时补静音到该长度。"""
    with wave.open(str(path), "rb") as w:
        params = w.getparams()
        frames = w.readframes(w.getnframes())
    cur = int(round(params.nframes / params.framerate * 1000))
    if cur >= dur_ms:
        return cur
    rate = params.framerate
    add = int(round((dur_ms - cur) / 1000.0 * rate))
    with wave.open(str(path), "wb") as w:
        w.setparams(params)
        w.writeframes(frames + b"\x00" * (add * params.nchannels * params.sampwidth))
    return _wav_dur_ms(path)


def _shot_dur_ms(s):
    """电影化分镜可写 duration_s / duration_ms 作为该镜最短时长（默认为 None）。"""
    if s.get("duration_ms") is not None:
        return int(s["duration_ms"])
    if s.get("duration_s") is not None:
        return int(round(float(s["duration_s"]) * 1000))
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("shots")
    ap.add_argument("--gap", type=int, default=GAP_MS)
    ap.add_argument("--keep-tts", action="store_true")
    args = ap.parse_args()

    ep_dir = Path(args.shots).resolve().parent
    data = json.loads(Path(args.shots).read_text(encoding="utf-8-sig"))
    series_p = ep_dir.parent / "series.json"
    series = json.loads(series_p.read_text(encoding="utf-8-sig")) if series_p.exists() else {}
    narrator = series.get("narrator_voice", "jingjing")
    chars = series.get("characters", {})
    speed = series.get("voice_params", {}).get("speed", 1.0)

    shots = data.get("shots") or data.get("scenes") or []
    is_cinema = str(data.get("format") or "").startswith("cinema")
    # 音色映射（cinema-v2 允许「无台词的动作镜/反应镜」：text 为空，按 duration_s 配静音）
    for s in shots:
        s["text"] = str(s.get("text") or "").strip()
        s["_silent"] = not bool(s["text"]) or str(s.get("speaker") or "") in ("", "无", "-")
        sp = s.get("speaker") or ""
        ch = chars.get(sp, {})
        s["_voice"] = ch.get("voice", narrator)
        s["_speed"] = float(ch.get("speed", speed)) * PACE_SPEED.get(s.get("pace"), 1.0)
        s["_pitch"] = ch.get("pitch", "+0Hz")
        # 角色默认情绪；单镜 emo 可覆盖（不写就一直沿用参考音频情绪 → 全片一个调）
        s["_emo_default"] = ch.get("emo", series.get("voice_params", {}).get("emo"))
        s["_emo_alpha"] = ch.get("emo_alpha", series.get("voice_params", {}).get("emo_alpha"))
        if not s["_silent"] and sp not in ("旁白", "narrator", "narration") and chars and sp not in chars:
            print(f"[tts] 警告：speaker={sp} 不在 series.characters，将用旁白音色")
        if s["_silent"] and _shot_dur_ms(s) is None:
            raise SystemExit(f"[err] 无台词镜头缺 duration_s/duration_ms: {s.get('id') or s.get('text')}")

    out_audio = ep_dir / "out" / "audio"
    out_audio.mkdir(parents=True, exist_ok=True)

    engines = {str(s["_voice"]).split(":")[0] if ":" in str(s["_voice"]) else wb.load_voice(s["_voice"]).get("engine", "gsv") for s in shots if not s["_silent"]}
    pid_i = started_i = None
    pid_g = started_g = None
    if "indextts" in engines:
        pid_i, started_i = wb.ensure_indextts()
    if any(e not in ("edge", "indextts") for e in engines):
        pid_g, started_g = wb.ensure_tts(needs_gsv=True)
    pid, started = pid_g, started_g
    try:
        # 按音色分组，减少换模型
        groups = {}
        for i, s in enumerate(shots):
            if s["_silent"]:
                continue
            groups.setdefault(s["_voice"], []).append(i)
        durs = {}
        for i, s in enumerate(shots):
            if s["_silent"]:
                p0 = out_audio / f"cue-{i+1:02d}.wav"
                d0 = _shot_dur_ms(s) or 1500
                _write_silence(p0, d0)
                durs[i] = d0
                print(f"[tts] {i+1:02d} {d0}ms (无台词静音 {s.get('kind') or 'action'})")
        for voice, idxs in groups.items():
            cfg = wb.load_voice(voice)
            if cfg.get("engine") not in ("edge", "indextts"):
                wb.http_json(wb.TTS_HOST + "/set_model",
                             {"gpt_model_path": cfg["gpt"], "sovits_model_path": cfg["sovits"]})
            print(f"[tts] 音色 {voice} · {len(idxs)} 句")
            for i in idxs:
                txt = shots[i]["text"]
                # 情绪：单镜 emo > 角色 emo > 不控（沿用参考音频）
                lcfg = dict(cfg, pitch=shots[i].get("_pitch", "+0Hz")) if cfg.get("engine") == "edge" else cfg
                vec = emo_vector_of(shots[i].get("emo") or shots[i].get("_emo_default"))
                if vec is not None:
                    lcfg = dict(cfg, emo_vector=vec)
                    if shots[i].get("_emo_alpha") is not None:
                        lcfg["emo_alpha"] = float(shots[i]["_emo_alpha"])
                    if shots[i].get("emo_alpha") is not None:
                        lcfg["emo_alpha"] = float(shots[i]["emo_alpha"])
                    print(f"[tts] {i+1:02d} emo={lcfg['emo_vector']} a={lcfg.get('emo_alpha')}")
                best = None
                for attempt in range(3):
                    data_bytes = wb.tts_line(lcfg, txt, shots[i].get("_speed", speed))
                    p = out_audio / f"cue-{i+1:02d}.wav"
                    p.write_bytes(data_bytes)
                    with wave.open(str(p)) as w:
                        d = int(w.getnframes() / w.getframerate() * 1000)
                    rate = len(txt) / max(0.2, d / 1000)
                    if 1.5 <= rate <= 7.5:
                        best = d
                        break
                    print(f"[tts] {i+1:02d} 语速异常 {rate:.1f} 字/秒，重试 {attempt+1}")
                    if cfg.get("engine") not in ("edge", "indextts"):
                        wb.http_json(wb.TTS_HOST + "/set_model",
                                     {"gpt_model_path": cfg["gpt"], "sovits_model_path": cfg["sovits"]})
                durs[i] = best or d
                want = _shot_dur_ms(shots[i])
                if want and durs[i] < want:
                    durs[i] = _pad_wav(out_audio / f"cue-{i+1:02d}.wav", want)
                print(f"[tts] {i+1:02d} {durs[i]}ms {shots[i]['_voice']} {shots[i]['text'][:16]}")
    finally:
        if started_i and not args.keep_tts and pid_i:
            wb.kill_tree(pid_i)
        if started and not args.keep_tts and pid:
            wb.kill_tree(pid)

    # 时间轴
    cues, scenes = [], []
    t = 0
    proj = ep_dir.parent.name
    for i, s in enumerate(shots):
        cues.append({"i": i + 1, "text": s["text"], "start": t, "end": t + durs[i], "dur": durs[i],
                     "speaker": s.get("speaker", ""), "silent": bool(s["_silent"]),
                     "kind": s.get("kind") or ("dialogue" if s["text"] else "action")})
        t += durs[i] + args.gap
        scene = {k: v for k, v in s.items() if not k.startswith("_")}
        scene.update({
            "type": "shot",
            "narration": s["text"],
            "src": s.get("src") or f"images/{proj}/scene-{i+1:02d}.png",
            "visual": s.get("visual", ""),
            "speaker": s.get("speaker", ""),
            "camera": s.get("camera", "zoomIn"),
            "elements": s.get("elements", []),
            "seed": chars.get(s.get("speaker", ""), {}).get("seed"),
            "lora": chars.get(s.get("speaker", ""), {}).get("lora"),
            "silent": bool(s["_silent"]),
        })
        scenes.append(scene)

    (ep_dir / "out").mkdir(exist_ok=True)
    (ep_dir / "out" / "cues.json").write_text(json.dumps(cues, ensure_ascii=False, indent=1), encoding="utf-8")
    shortdrama = series.get("kind") == "shortdrama"
    sub_cfg = series.get("subtitle") or {}
    sub = {
        "font_size": int(sub_cfg.get("font_size", 40 if shortdrama else 18)),
        "margin_v": int(sub_cfg.get("margin_v", 76 if shortdrama else 42)),
        # 成片字幕：白字黑描边、无底框（红果/抖音短剧样式）
        "box": bool(sub_cfg.get("box", False)),
        "outline": int(sub_cfg.get("outline", 3)),
        "max_chars": int(sub_cfg.get("max_chars", 16)),
    }
    if sub_cfg.get("font"):
        sub["font"] = sub_cfg["font"]
    video = {
        "title": series.get("series", proj),
        "pipeline": "novel",
        "voice": narrator,
        "fps": int(series.get("fps", 30)),
        "gap_ms": int(series.get("gap_ms", args.gap)),
        # 短剧跨切点：音频提前 overlap_ms 进下一镜，句间不留静音空档。
        # 必须写进 video.json，否则 make_video 走旧的 gap_ms 留白模式。
        "overlap_ms": int(series.get("overlap_ms", 150)) if series.get("overlap_ms") is not None
        else (150 if shortdrama else None),
        # 短剧成片不叠镜号/进度条/说话人角标/换景白闪（参考红果漫剧：纯画面 + 硬切 + 字幕）
        "hud": bool(series.get("hud", not shortdrama)),
        "flash": bool(series.get("flash", not shortdrama)),
        "show_speaker": bool(series.get("show_speaker", not shortdrama)),
        "subtitle": sub,
        "scenes": scenes,
    }
    if is_cinema:
        video["format"] = data.get("format")
        for k in ("logline", "screenplay"):
            if data.get(k):
                video[k] = data[k]
    (ep_dir / "video.json").write_text(json.dumps(video, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[ok] {ep_dir/'video.json'}  {len(shots)} 幕  {t/1000:.1f}s")


if __name__ == "__main__":
    main()
