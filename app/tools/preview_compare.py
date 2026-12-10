#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""同一提示词、多个模型出样片，横向对比后由用户挑选。
用法:
  py tools\preview_compare.py --prompt "..." --models "模型A;模型B;模型C" [--count 1]
输出: out\preview\cmp-<i>-<序号>.png + out\preview\compare-sheet.png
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

DEFAULT = [
    "黑暗寿司 2.5D 大颗寿司2.5D - v4.0_V4.0.safetensors",
    "niji-v5-古风_v1.safetensors",
    "majicMIX realistic 麦橘写实_v7.safetensors",
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--models", default="")
    ap.add_argument("--negative", default=NEG)
    ap.add_argument("--steps", type=int, default=14)
    ap.add_argument("--out", default=str(ROOT / "out" / "preview"))
    args = ap.parse_args()

    models = [m.strip() for m in args.models.split(";") if m.strip()] or DEFAULT
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    pid, started = sl.ensure_sd()
    saved = []
    try:
        for i, model in enumerate(models, 1):
            try:
                sl.set_model(model)
                res = sl._post(sl.SD_HOST + "/sdapi/v1/txt2img", {
                    "prompt": args.prompt, "negative_prompt": args.negative,
                    "steps": args.steps, "cfg_scale": 6.5,
                    "sampler_name": "DPM++ 2M Karras",
                    "width": 896, "height": 504,
                    "seed": 20261208, "batch_size": 1,
                }, timeout=900)
                img = sl.b64_to_img(res["images"][0])
                p = out / f"cmp-{i}-{Path(model).stem[:24]}.png"
                img.save(p)
                saved.append((p, model))
                print(f"[cmp] {i}. {model} -> {p}")
            except Exception as e:
                print(f"[cmp] {i}. {model} 失败: {e}")
    finally:
        if started:
            sl.stop_sd(pid)

    # 拼一张对比图
    if saved:
        try:
            from PIL import Image
            ims = [Image.open(p).convert("RGB").resize((640, 360)) for p, _ in saved]
            sheet = Image.new("RGB", (640 * len(ims), 360), "white")
            for k, im in enumerate(ims):
                sheet.paste(im, (640 * k, 0))
            sp = out / "compare-sheet.png"
            sheet.save(sp)
            print(f"[cmp] 对比图 {sp}")
        except Exception as e:
            print(f"[cmp] 拼图失败: {e}")
    print("[cmp] SD 已关闭（显存已释放）")


if __name__ == "__main__":
    main()
