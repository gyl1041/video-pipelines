#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""样片出图：先用低步数快速出 1~3 张，给用户看风格；跑完自动关 SD。

用法:
  py tools\preview_sample.py --model "黑暗寿司 2.5D 大颗寿司2.5D - v4.0_V4.0.safetensors" \
      --prompt "post apocalyptic ruined street at dusk, cinematic" --count 2
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "_vendor"))
sys.stdout.reconfigure(encoding="utf-8")
import sd_lineart as sl  # noqa: E402

NEG = ("text, words, watermark, signature, extra fingers, deformed hands, bad anatomy, "
       "lowres, jpeg artifacts")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--negative", default=NEG)
    ap.add_argument("--count", type=int, default=2)
    ap.add_argument("--lora", default="", help="name:weight")
    ap.add_argument("--out", default=str(ROOT / "out" / "preview"))
    ap.add_argument("--steps", type=int, default=16)
    ap.add_argument("--seed", type=int, default=-1)
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    prompt = args.prompt
    if args.lora:
        name, _, w = args.lora.partition(":")
        prompt += f" <lora:{name}:{w or 0.7}>"

    pid, started = sl.ensure_sd()
    try:
        sl.set_model(args.model)
        for i in range(args.count):
            res = sl._post(sl.SD_HOST + "/sdapi/v1/txt2img", {
                "prompt": prompt, "negative_prompt": args.negative,
                "steps": args.steps, "cfg_scale": 6.5,
                "sampler_name": "DPM++ 2M Karras",
                "width": 896, "height": 504,
                "seed": args.seed, "batch_size": 1,
            }, timeout=600)
            img = sl.b64_to_img(res["images"][0])
            p = out / f"preview-{i+1:02d}.png"
            img.save(p)
            print(f"[preview] {p}")
    finally:
        if started:
            sl.stop_sd(pid)
    print("[preview] SD 已关闭（释放显存）")


if __name__ == "__main__":
    main()
