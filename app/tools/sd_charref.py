#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""为 series.json 的每个角色生成参考图（正面像），写入 ref/ 并回写 ref_images。

默认后端 auto：
  * 底模在 ComfyUI 的 checkpoints 里（如 Juggernaut-XL-v9）→ 走 ComfyUI（P4 短剧/P3 推文默认）
  * 否则回退 SD WebUI(A1111)，同时出「正面像 + 三视图」

用法:
  py tools\\sd_charref.py projects\\shortdrama\\<名> [--only 秦禹] [--backend auto|comfy|a1111]
"""
import os
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, os.environ.get("WHITEBOARD_ROOT", "/opt/whiteboard"))
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "_vendor"))
sys.stdout.reconfigure(encoding="utf-8")
import sd_lineart as sl  # noqa: E402

NEG = ("text, words, watermark, extra fingers, deformed hands, bad anatomy, lowres, "
       "multiple people, cropped head, blurry")

PORTRAIT = ("full front facing portrait, head and chest, neutral expression, looking straight at viewer, "
            "plain dark grey seamless background, hard cold overcast side light, "
            "photorealistic RAW photo, 85mm lens, natural skin texture with visible pores and imperfections, "
            "absorbed light, no beauty retouching, no makeup, documentary casting photo")
SHEET = ("character reference sheet, full body, front view, side view, standing, "
         "plain grey background, consistent design, photorealistic")

# SDXL 出图风格：**必须是摄影写实**。旧版 "semi-realistic 2.5d render / smooth soft shading / polished"
# 会把人往日系 2.5D 偶像脸上带，而这张定妆图又被 FaceID 锁到每一镜，等于全片都是日系脸。
SDXL_STYLE = ("photorealistic cinematic film still, shot on 35mm, muted cold color grade, "
              "subtle film grain, natural imperfect skin, harsh north-asian winter daylight")
SDXL_NEG = ("japanese, jpop, japanese drama, anime, manga, 2.5d, cg render, 3d render, illustration, "
            "painting, digital art, plastic skin, waxy skin, airbrushed, beauty filter, korean idol, "
            "boyband, smooth baby face, makeup, eyeliner, blush, oversized round eyes, cute, "
            "school uniform, kimono, yukata, soft focus, dreamy glow, doll-like, "
            "lineart, line art, cel shading, cartoon, sketch, doodle, flat color, crude, "
            "rough lines, lowres, blurry, text, words, watermark, signature, multiple people, "
            "deformed, bad anatomy, extra fingers, fused fingers, mutated hand")


def _plan_backend(mode, ckpt):
    """auto: 底模在 ComfyUI 里就直接走 ComfyUI（A1111 没装 Juggernaut 时不再白跑一趟）。"""
    if mode in ("comfy", "a1111"):
        return mode
    try:
        c = sl._comfy()
        names = [n for n in c.list_checkpoints() if ckpt.lower() in n.lower()]
        if names:
            return "comfy"
    except Exception:
        pass
    try:
        names = [m.get("model_name", "") for m in sl._get(sl.SD_HOST + "/sdapi/v1/sd-models", timeout=3)]
        if any(ckpt.lower() in n.lower() for n in names):
            return "a1111"
    except Exception:
        pass
    return "comfy"


def gen_a1111(prompt, seed, lora, steps=28):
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
    ap.add_argument("--backend", default="auto", choices=["auto", "comfy", "a1111"])
    args = ap.parse_args()
    sd = Path(args.series_dir).resolve()
    sp = sd / "series.json"
    series = json.loads(sp.read_text(encoding="utf-8-sig"))
    ref_dir = sd / "ref"
    ref_dir.mkdir(exist_ok=True)
    only = {x.strip() for x in args.only.split(",") if x.strip()}

    style = series.get("style") or {}
    if not isinstance(style, dict):
        style = {}
    # 短剧 series.json 的 style 常写成 "realistic" 字符串；定妆图固定走写实 SDXL 底模。
    ckpt = style.get("base_model") or "Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors"
    backend = _plan_backend(args.backend, ckpt)
    print(f"[ref] 底模 {ckpt} -> 后端 {backend}")

    if backend == "comfy":
        import short_drama as sdmod  # 复用 8G 的两套 ComfyUI 启停逻辑（静帧关 aimdo）
        sdmod.kill_comfy()
        sdmod.start_comfy(disable_dynamic_vram=True)
        try:
            cc = sl._comfy()
            names = [n for n in cc.list_checkpoints() if ckpt.lower() in n.lower()]
            use_ckpt = names[0] if names else None
            if not use_ckpt:
                raise SystemExit(f"[err] ComfyUI 里找不到底模 {ckpt}")
            for name, ch in series["characters"].items():
                if only and name not in only:
                    continue
                seed = int(ch.get("seed", 12345))
                app = ", ".join(x for x in (ch.get("appearance", ""), ch.get("wardrobe", "")) if x)
                # 定妆图必须带上服装：这张图会被 FaceID 一直引用，衣服错整片都错
                photo = style.get("photo", "")
                outp = cc.txt2img(
                    f"{app}, {PORTRAIT}, {SDXL_STYLE}, {photo}".strip(", "),
                    neg=", ".join(x for x in (SDXL_NEG, series.get("negative_extra", "")) if x),
                    width=896, height=896, steps=34, cfg=5.0, ckpt=use_ckpt, seed=seed,
                    sampler="dpmpp_2m", scheduler="karras",
                    out_prefix=f"comfy/shortdrama-ref/{sd.name}/{name}",
                )
                p1 = ref_dir / f"{name}-face.png"
                p1.write_bytes(Path(outp).read_bytes())
                ch["ref_images"] = [str(p1.relative_to(sd)).replace("\\", "/")]
                print(f"[ref] {name} -> {p1.name}")
        finally:
            sdmod.kill_comfy()
    else:
        pid, started = sl.ensure_sd()
        try:
            sl.set_model(ckpt)
            for name, ch in series["characters"].items():
                if only and name not in only:
                    continue
                seed = ch.get("seed", 12345)
                lora = ch.get("lora")
                app = ch.get("appearance", "")
                p1 = ref_dir / f"{name}-face.png"
                gen_a1111(f"{app}, {PORTRAIT}", seed, lora).save(p1)
                p2 = ref_dir / f"{name}-sheet.png"
                gen_a1111(f"{app}, {SHEET}", seed + 1, lora).save(p2)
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
