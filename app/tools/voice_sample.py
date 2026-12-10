#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""音色样片：用指定音色念一句 sample，跑完自动关闭对应 TTS 引擎。

支持三种引擎（由 voice-presets.json 的 engine 字段决定）：
  gsv      GPT-SoVITS（克隆，需 GPU，16860）
  indextts IndexTTS-2.5（克隆+情绪/时长控制，需 GPU，16861）
  edge     Edge-TTS（免费云播音，无需 GPU）

用法:
  py tools\\voice_sample.py --voice jepard --text "这一夜，雨下得很大。"
  py tools\\voice_sample.py --voice edge:zh-CN-YunjianNeural --text "..."   # 也可直接用 edge: 前缀
"""
import argparse
import sys
import wave
from pathlib import Path

sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "_vendor"))
sys.stdout.reconfigure(encoding="utf-8")
import make_whiteboard as wb  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--voice", required=True)
    ap.add_argument("--text", default="灾变过后，大地满目疮痍，文明荡然无存。")
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--out", default=__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))), "out", "voice-samples"))
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cfg = wb.load_voice(args.voice)
    eng = cfg.get("engine", "gsv")

    pid, started = None, False
    try:
        if eng == "indextts":
            pid, started = wb.ensure_indextts()
        elif eng != "edge":
            pid, started = wb.ensure_tts(needs_gsv=True)
            wb.http_json(wb.TTS_HOST + "/set_model",
                         {"gpt_model_path": cfg["gpt"], "sovits_model_path": cfg["sovits"]})
        data = wb.tts_line(cfg, args.text, args.speed)
        p = out / f"{str(args.voice).replace(':', '_')}.wav"
        p.write_bytes(data)
        with wave.open(str(p)) as w:
            dur = w.getnframes() / w.getframerate()
        print(f"[voice] {eng:8s} {dur:5.2f}s  {p}")
    finally:
        if started and pid:
            wb.kill_tree(pid)
            print(f"[voice] {eng} 已关闭（显存已释放）")
        elif eng == "edge":
            print("[voice] Edge-TTS 无需本地进程")


if __name__ == "__main__":
    main()
