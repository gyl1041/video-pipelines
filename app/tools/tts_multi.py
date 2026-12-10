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
import argparse
import json
import shutil
import sys
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_here = __import__("os").path.dirname(__import__("os").path.abspath(__file__))
sys.path.insert(0, __import__("os").path.join(_here, "_vendor"))
sys.stdout.reconfigure(encoding="utf-8")
import make_whiteboard as wb  # noqa: E402

GAP_MS = 260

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

    shots = data["shots"]
    # 音色映射
    for s in shots:
        sp = s.get("speaker", "旁白")
        ch = chars.get(sp, {})
        s["_voice"] = ch.get("voice", narrator)
        s["_speed"] = ch.get("speed", speed)
        # 角色默认情绪；单镜 emo 可覆盖（不写就一直沿用参考音频情绪 → 全片一个调）
        s["_emo_default"] = ch.get("emo", series.get("voice_params", {}).get("emo"))
        s["_emo_alpha"] = ch.get("emo_alpha", series.get("voice_params", {}).get("emo_alpha"))
        if not s.get("text"):
            raise SystemExit(f"[err] shot 缺 text: {s}")

    out_audio = ep_dir / "out" / "audio"
    out_audio.mkdir(parents=True, exist_ok=True)

    engines = {str(s["_voice"]).split(":")[0] if ":" in str(s["_voice"]) else wb.load_voice(s["_voice"]).get("engine", "gsv") for s in shots}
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
            groups.setdefault(s["_voice"], []).append(i)
        durs = {}
        for voice, idxs in groups.items():
            cfg = wb.load_voice(voice)
            if cfg.get("engine") not in ("edge", "indextts"):
                wb.http_json(wb.TTS_HOST + "/set_model",
                             {"gpt_model_path": cfg["gpt"], "sovits_model_path": cfg["sovits"]})
            print(f"[tts] 音色 {voice} · {len(idxs)} 句")
            for i in idxs:
                txt = shots[i]["text"]
                # 情绪：单镜 emo > 角色 emo > 不控（沿用参考音频）
                lcfg = cfg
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
                     "speaker": s.get("speaker", "旁白")})
        t += durs[i] + args.gap
        scenes.append({
            "type": "shot",
            "narration": s["text"],
            "src": s.get("src") or f"images/{proj}-ep{data.get('episode',1):02d}/shot-{i+1:02d}.png",
            "visual": s.get("visual", ""),
            "speaker": s.get("speaker", "旁白"),
            "camera": s.get("camera", "zoomIn"),
            "elements": s.get("elements", []),
            "seed": chars.get(s.get("speaker", ""), {}).get("seed"),
            "lora": chars.get(s.get("speaker", ""), {}).get("lora"),
        })

    (ep_dir / "out").mkdir(exist_ok=True)
    (ep_dir / "out" / "cues.json").write_text(json.dumps(cues, ensure_ascii=False, indent=1), encoding="utf-8")
    video = {
        "title": series.get("series", proj),
        "pipeline": "novel",
        "voice": narrator,
        "fps": 30,
        "gap_ms": args.gap,
        "subtitle": {"font_size": 18, "margin_v": 42, "box": True},
        "scenes": scenes,
    }
    (ep_dir / "video.json").write_text(json.dumps(video, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[ok] {ep_dir/'video.json'}  {len(shots)} 幕  {t/1000:.1f}s")


if __name__ == "__main__":
    main()
