#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
P5 动漫短剧 · 角色设定参考图（供 IP-Adapter Plus 用）

对 bible/characters.json 里每个角色生成 refs/<cid>.png（全身正面站立、纯色背景）。
make_keyframes 会自动把 refs/<cid>.png 挂到 IPAdapterAdvanced 上 → 角色跨镜头一致性。

用法:
  py tools\\make_charrefs.py <项目目录> [--force] [--only han_dad,kid]
"""
import argparse
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, r"E:\ComfyUI")

from asset_bible import load_bible, character_prompt, loras_for  # noqa: E402


def log(m):
    print(f"[charref {time.strftime('%H:%M:%S')}] {m}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("proj")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    proj = Path(args.proj).resolve()
    bible = load_bible(proj)
    style = bible["style"]
    chars = bible["characters"]
    only = {x.strip() for x in args.only.split(",") if x.strip()}

    refs = proj / "refs"
    refs.mkdir(exist_ok=True)
    todo = [cid for cid in chars if (not only or cid in only)]
    todo = [cid for cid in todo if args.force or not (refs / f"{cid}.png").exists()]
    if not todo:
        log("角色参考图都已存在")
        return

    from comfy_client import ComfyClient
    cc = ComfyClient()
    if not cc.is_up():
        log("启动 ComfyUI ...")
        cc.ensure_server(wait=180)

    ckpt = style.get("ckpt") or "animagine-xl-4.0.safetensors"
    ckpt_list = cc.list_checkpoints()
    if ckpt not in ckpt_list:
        cand = [c for c in ckpt_list if "animagine" in c.lower() or "illustrious" in c.lower()]
        if cand:
            ckpt = cand[0]
    loras = []
    lora_list = cc.list_loras()
    for lname, w in (loras_for({"chars": []}, bible) or []):
        # 角色参考图不要挂「建筑」LoRA（会把背景画成建筑设定图）
        if "architecture" in lname.lower() or "archi" in lname.lower():
            continue
        key = lname.replace("\\", "/")
        hit = next((x for x in lora_list if x == lname or x.replace("\\", "/").endswith("/" + key)), None)
        if hit:
            loras.append((hit, w))
    ref_style = "masterpiece, best quality, very aesthetic, clean polished lineart, cel shading, soft lighting, high detail"

    seed_base = int(style.get("seed", 20261215))
    for j, cid in enumerate(todo):
        c = chars[cid]
        pos = ", ".join(x for x in [
            ref_style,
            character_prompt(c),
            "solo, full body, standing, front view, looking at viewer, arms at sides, neutral expression",
            "white background, simple background, character reference sheet",
        ] if x)
        neg = style.get("negative", "") + ", architecture, building, scenery, landscape, ornate background"
        seed = int(c.get("seed") or (seed_base + j))
        w = 832
        h = 1216
        t0 = time.time()
        log(f"{cid}: 生成角色参考图 {w}x{h} seed={seed} ...")
        out = cc.txt2img(pos, neg=neg, width=w, height=h, steps=int(style.get("steps", 28)),
                         cfg=float(style.get("cfg", 6.0)), ckpt=ckpt, seed=seed,
                         sampler=style.get("sampler", "euler_ancestral"), scheduler="normal",
                         loras=loras or None, hires=False,
                         out_prefix=f"drama/{proj.name}/ref-{cid}", timeout=1800)
        if not out or not Path(out).exists():
            log(f"{cid}: 失败（ComfyUI 无产出）")
            continue
        from PIL import Image
        Image.open(out).convert("RGB").save(refs / f"{cid}.png")
        log(f"{cid} -> refs/{cid}.png ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
