#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
P5 动漫短剧 · 场景板（scene plates）

每个场景只生成 1 张广角设定图（wide.png），再**物理裁切**出 A / B / OTS 机位底图。
为什么：裁切出来的底图与原图是同一批像素——陈设位置/道具/光向/色调不可能漂，
IP-Adapter 只保"风格气质"，保不住道具位置。

产物：
  scenes/<sid>/plates/wide.png  A.png  B.png  OTS.png
  scenes/<sid>/plates.json   （crop 坐标 + 源图 sha1）

用法:
  py tools\\scene_plates.py <项目目录> [--only sid1,sid2] [--force]
"""
import argparse
import hashlib
import json
import shutil
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, r"E:\ComfyUI")
sys.path.insert(0, str(Path(__file__).resolve().parent))

from asset_bible import load_bible, load_storyboard, scene_prompt  # noqa: E402

# 4 个机位 = wide 图的裁切比例 (x0, y0, x1, y1)
DEFAULT_CROPS = {
    "wide": (0.0, 0.0, 1.0, 1.0),
    "A": (0.0, 0.05, 0.45, 0.92),      # 正打：左半
    "B": (0.55, 0.05, 1.0, 0.92),      # 反打：右半
    "OTS": (0.18, 0.02, 0.86, 0.88),   # 过肩/中景
}


def log(m):
    print(f"[plates {time.strftime('%H:%M:%S')}] {m}", flush=True)


def bbox_from(scene: dict, key: str):
    crops = scene.get("crops") or {}
    b = crops.get(key) or DEFAULT_CROPS[key]
    return tuple(float(x) for x in b)


def crop_to(src: Path, dst: Path, box):
    from PIL import Image
    im = Image.open(src).convert("RGB")
    w, h = im.size
    x0, y0, x1, y1 = box
    px = (max(0, int(x0 * w)), max(0, int(y0 * h)), min(w, int(x1 * w)), min(h, int(y1 * h)))
    im.crop(px).save(dst)
    return px


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("proj")
    ap.add_argument("--only", default="")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    proj = Path(args.proj).resolve()
    bible = load_bible(proj)
    style = bible["style"]
    scenes = bible["scenes"]
    only = {x.strip() for x in args.only.split(",") if x.strip()}

    ckpt = style.get("ckpt") or "animagine-xl-4.0.safetensors"
    width = int(style.get("plate_width", 1344))
    height = int(style.get("plate_height", 768))
    steps = int(style.get("steps", 28))
    cfg = float(style.get("cfg", 6.0))
    sampler = style.get("sampler", "euler_ancestral")
    loras = []
    if style.get("lora"):
        loras.append((style["lora"], float(style.get("lora_weight", 0.7))))

    todo = []
    for sid, sc in scenes.items():
        if only and sid not in only:
            continue
        pdir = proj / "scenes" / sid / "plates"
        if (pdir / "wide.png").exists() and all((pdir / f"{k}.png").exists() for k in DEFAULT_CROPS) and not args.force:
            log(f"{sid}: 已有场景板，跳过（--force 重出）")
            continue
        todo.append((sid, sc, pdir))

    if not todo:
        log("没有需要生成的场景板")
        return

    from comfy_client import ComfyClient
    cc = ComfyClient()
    if not cc.is_up():
        log("启动 ComfyUI ...")
        cc.ensure_server(wait=180)
    ckpts = cc.list_checkpoints()
    if ckpt not in ckpts:
        # 在可用列表里找相似名字
        cand = [c for c in ckpts if "animagine" in c.lower() or "illustrious" in c.lower() or "noob" in c.lower()]
        if not cand:
            raise SystemExit(f"[err] ckpt {ckpt} 不存在，可用：{ckpts[:8]}")
        ckpt = cand[0]
        log(f"ckpt 回退为 {ckpt}")

    for sid, sc, pdir in todo:
        pdir.mkdir(parents=True, exist_ok=True)
        prompt = f"{style.get('style','')}, {scene_prompt(sc)}, no people, empty scene, establishing shot, wide angle, {style.get('suffix','')}"
        neg = style.get("negative", "")
        seed = int(sc.get("seed", abs(hash(sid)) % 1000000))
        log(f"{sid}: 生成广角场景图 {width}x{height} seed={seed} ...")
        t0 = time.time()
        out = cc.txt2img(
            prompt, neg=neg, width=width, height=height, steps=steps, cfg=cfg,
            ckpt=ckpt, seed=seed, sampler=sampler, scheduler="normal",
            loras=loras or None, hires=False, out_prefix=f"drama/{proj.name}/{sid}",
            timeout=1800,
        )
        if not out or not Path(out).exists():
            raise SystemExit(f"[err] {sid}: ComfyUI 没有产出图片")
        shutil.copy2(out, pdir / "wide.png")
        log(f"{sid}: wide.png 完成 {time.time()-t0:.0f}s -> {pdir/'wide.png'}")

        meta = {"scene": sid, "wide": {"file": "wide.png", "bbox": [0, 0, 1, 1],
                                       "sha1": hashlib.sha1((pdir / "wide.png").read_bytes()).hexdigest()},
                "prompt": prompt, "seed": seed, "ckpt": ckpt}
        for key in ("A", "B", "OTS"):
            px = crop_to(pdir / "wide.png", pdir / f"{key}.png", bbox_from(sc, key))
            meta[key] = {"file": f"{key}.png", "bbox": list(bbox_from(sc, key)), "px": list(px)}
        (pdir.parent / "plates.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        log(f"{sid}: 裁切 A/B/OTS 完成")


if __name__ == "__main__":
    main()
