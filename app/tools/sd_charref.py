#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""为 series.json 的每个角色生成参考图（正面像 + 全身三视图），写入 ref/ 并回写 ref_images
用法: py tools\sd_charref.py projects\novel\qinzongzui [--only 秦禹]
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(r"E:\AutoVideo")
sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__import__("os").path.abspath(__file__)), "_vendor"))
sys.stdout.reconfigure(encoding="utf-8")
import sd_lineart as sl  # noqa: E402

NEG = ("text, words, watermark, extra fingers, deformed hands, bad anatomy, lowres, "
       "multiple people, cropped head, blurry")

PORTRAIT = ("front facing portrait, head and shoulders, neutral expression, looking at viewer, "
            "plain dark grey background, cinematic lighting, highly detailed face")
SHEET = ("character reference sheet, full body, front view, side view, standing, "
         "plain grey background, consistent design, cinematic")


def gen(prompt, seed, lora, steps=28):
    if lora:
        prompt += f" <lora:{lora['name']}:{lora.get('weight', 0.75)}>"
    res = sl._post(sl.SD_HOST + "/sdapi/v1/txt2img", {
        "prompt": prompt, "negative_prompt": NEG, "steps": steps, "cfg_scale": 6.5,
        "sampler_name": "DPM++ 2M Karras", "width": 768, "height": 768,
        "seed": seed, "batch_size": 1,
    }, timeout=900)
    return sl.b64_to_img(res["images"][0])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("series_dir")
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    sd = Path(args.series_dir).resolve()
    sp = sd / "series.json"
    series = json.loads(sp.read_text(encoding="utf-8-sig"))
    ref_dir = sd / "ref"
    ref_dir.mkdir(exist_ok=True)

    pid, started = sl.ensure_sd()
    try:
        sl.set_model(series["style"]["base_model"])
        for name, ch in series["characters"].items():
            if args.only and args.only != name:
                continue
            seed = ch.get("seed", 12345)
            lora = ch.get("lora")
            app = ch.get("appearance", "")
            p1 = ref_dir / f"{name}-face.png"
            img = gen(f"{app}, {PORTRAIT}", seed, lora)
            img.save(p1)
            p2 = ref_dir / f"{name}-sheet.png"
            img2 = gen(f"{app}, {SHEET}", seed + 1, lora)
            img2.save(p2)
            ch["ref_images"] = [str(p1.relative_to(sd)).replace("\\", "/"),
                                str(p2.relative_to(sd)).replace("\\", "/")]
            print(f"[ref] {name} -> {p1.name}, {p2.name}")
    finally:
        if started:
            sl.stop_sd(pid)

    sp.write_text(json.dumps(series, ensure_ascii=False, indent=2), encoding="utf-8")
    print("[ref] 已回写 series.json")


if __name__ == "__main__":
    main()
