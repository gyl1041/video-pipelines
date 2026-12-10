#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""同一句话、多音色各出一版，供用户按引擎分组挑选。

三个引擎分组输出：
  edge     免费云播音（无需 GPU，秒级）      —— 旁白/工具人/快出片首选
  indextts 本地克隆（GPU，情绪+时长可控）    —— 主角/需要情绪与统一音色
  gsv      GPT-SoVITS（GPU，系列已定音色）    —— 沿用 series.json 的角色音色

用法:
  py tools\\voice_compare.py --text "这一夜，雨下得很大。"
  py tools\\voice_compare.py --text "..." --engine edge          # 只比 Edge
  py tools\\voice_compare.py --text "..." --engine edge,indextts # 只比两类
  py tools\\voice_compare.py --text "..." --voices jepard,it_zhongli
输出: out\\voice-samples\\<voice>.wav + 控制台时长表
"""
import argparse
import sys
import wave
from pathlib import Path

sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "_vendor"))
sys.stdout.reconfigure(encoding="utf-8")
import make_whiteboard as wb  # noqa: E402

ORDER = ("edge", "indextts", "gsv")
TITLES = {"edge": "Edge-TTS（免费·无需显卡）", "indextts": "IndexTTS（本地克隆·情绪可控）",
          "gsv": "GPT-SoVITS（系列已定音色）"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--text", default="灾变过后，大地满目疮痍，文明荡然无存。")
    ap.add_argument("--voices", default="")
    ap.add_argument("--engine", default="", help="按引擎过滤: edge,indextts,gsv")
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--out", default=__import__("os").path.join(__import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))), "out", "voice-samples"))
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    presets = wb.load_voices()
    names = [v.strip() for v in args.voices.split(",") if v.strip()] or list(presets.keys())
    engines = {e.strip() for e in args.engine.split(",") if e.strip()}

    groups = {}
    for v in names:
        if v in presets:
            cfg = presets[v]
        elif v.startswith("edge:"):
            cfg = wb.load_voice(v)   # 允许直接写 edge:zh-CN-XXX
        else:
            print(f"[voice] 跳过未知音色 {v}")
            continue
        eng = cfg.get("engine", "gsv")
        if engines and eng not in engines:
            continue
        groups.setdefault(eng, []).append(v)

    pid_i = pid_g = None
    started_i = started_g = False
    rows = []
    try:
        for eng in [e for e in ORDER if e in groups]:
            print(f"\n=== {TITLES.get(eng, eng)} ===")
            if eng == "indextts":
                pid_i, started_i = wb.ensure_indextts()
            elif eng == "gsv":
                pid_g, started_g = wb.ensure_tts(needs_gsv=True)
            for v in groups[eng]:
                cfg = presets.get(v) or wb.load_voice(v)
                if eng == "gsv":
                    wb.http_json(wb.TTS_HOST + "/set_model",
                                 {"gpt_model_path": cfg["gpt"], "sovits_model_path": cfg["sovits"]})
                try:
                    data = wb.tts_line(cfg, args.text, args.speed)
                except Exception as e:
                    print(f"[voice] {v} 失败: {e}")
                    continue
                p = out / f"{v}.wav"
                p.write_bytes(data)
                with wave.open(str(p)) as w:
                    d = w.getnframes() / w.getframerate()
                rows.append((eng, v, cfg.get("label", ""), d, p))
                print(f"[voice] {v:14s} {d:5.2f}s  {cfg.get('label', '')}")
    finally:
        if started_i and pid_i:
            wb.kill_tree(pid_i)
        if started_g and pid_g:
            wb.kill_tree(pid_g)
        if started_i or started_g:
            print("[voice] 本地 TTS 已关闭（显存已释放）")

    print("\n=== 试听顺序表（按引擎分组）===")
    for eng in [e for e in ORDER if any(r[0] == e for r in rows)]:
        print(f"[{eng}] {TITLES.get(eng, eng)}")
        for e, v, label, d, p in rows:
            if e == eng:
                print(f"  {v:14s} {d:5.2f}s  {label}  ->  {p}")
    print("\n建议：旁白/快出片优先 Edge；主角情绪与克隆音色用 IndexTTS；系列既有角色沿用 GPT-SoVITS。")


if __name__ == "__main__":
    main()
