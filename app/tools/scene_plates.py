#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T4 场景板：每个场景生成 1 张广角场景图，裁切出 A/B/OTS 机位底图 + plates.json。

用法:
  python tools/scene_plates.py <ep_dir_or_bible_dir> [--force] [--only scene_id] [--seed N]
输出:
  <ep>/scenes/<id>/plates/{wide,A,B,OTS}.png + plates.json + plates_sheet.png
"""
import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import asset_bible as ab  # noqa: E402
import drama_comfy as dc  # noqa: E402
import pro_canvas as pc  # noqa: E402

from PIL import Image, ImageDraw, ImageFilter  # noqa: E402

WIDE_W, WIDE_H = 1920, 1080
GEN_W, GEN_H = 1536, 864
PLATE_FILES = ("wide", "A", "B", "OTS")


def _derive_crops(img, out_dir, vertical: bool):
    """从 1920x1080 广角底图裁出 A/B/OTS。

    - 横屏（旧）：A/B 左右 640x1080，OTS 1280x720 左侧 30% 前景虚化；
    - 竖屏（pro 9:16）：A/B/OTS 均裁 608x1080 竖条，映射 720x1280 关键帧。
    """
    if vertical:
        cw = int(round(WIDE_H * 9 / 16 / 2) * 2)  # 608（偶数）
        a_box = (0, 0, cw, WIDE_H)
        b_box = (WIDE_W - cw, 0, WIDE_W, WIDE_H)
        ots_box = ((WIDE_W - cw) // 2, 0, (WIDE_W - cw) // 2 + cw, WIDE_H)
        img.crop(a_box).save(out_dir / "A.png")
        img.crop(b_box).save(out_dir / "B.png")
        ots = img.crop(ots_box)
        blurred = ots.filter(ImageFilter.GaussianBlur(radius=14))
        W, H = ots.size
        mask = Image.new("L", (W, H), 0)
        px = mask.load()
        fg_w = max(1, int(W * 0.22))
        for x in range(fg_w):
            val = int(255 * (1.0 - x / fg_w) ** 1.4)
            for y in range(H):
                px[x, y] = val
        Image.composite(blurred, ots, mask).save(out_dir / "OTS.png")
        return {
            "A": {"file": "A.png", "crop": list(a_box), "view": "left_vertical_slice"},
            "B": {"file": "B.png", "crop": list(b_box), "view": "right_vertical_slice"},
            "OTS": {"file": "OTS.png", "crop": list(ots_box), "view": "over_shoulder_vertical",
                    "foreground_blur": "left 22% gradient"},
        }
    # A 左 1/3（正打背景）；B 右 1/3（反打背景）
    a_box = (0, 0, WIDE_W // 3, WIDE_H)
    b_box = (WIDE_W * 2 // 3, 0, WIDE_W, WIDE_H)
    img.crop(a_box).save(out_dir / "A.png")
    img.crop(b_box).save(out_dir / "B.png")
    # OTS 过肩：右侧 16:9 区域 + 左侧前景虚化
    ots_box = (WIDE_W // 3, WIDE_H // 6, WIDE_W, WIDE_H - WIDE_H // 6)  # 1280x720
    ots = img.crop(ots_box)
    blurred = ots.filter(ImageFilter.GaussianBlur(radius=18))
    W, H = ots.size
    mask = Image.new("L", (W, H), 0)
    px = mask.load()
    fg_w = int(W * 0.30)
    for x in range(fg_w):
        val = int(255 * (1.0 - x / max(1, fg_w)) ** 1.4)
        for y in range(H):
            px[x, y] = val
    Image.composite(blurred, ots, mask).save(out_dir / "OTS.png")
    return {
        "A": {"file": "A.png", "crop": list(a_box), "view": "left_third"},
        "B": {"file": "B.png", "crop": list(b_box), "view": "right_third"},
        "OTS": {"file": "OTS.png", "crop": list(ots_box), "view": "over_shoulder_right",
                "foreground_blur": "left 30% gradient"},
    }


def _sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _scene_prompt(scene, style):
    props = scene.get("props") or []
    if isinstance(props, str):
        props = [props]
    sp0 = (scene.get("plate_prompt") or "").strip()
    if sp0:
        parts = [style.get("style", ""), sp0]
        pal = scene.get("palette") or style.get("palette")
        if pal:
            if isinstance(pal, list):
                pal = " ".join(str(x) for x in pal)
            parts.append(f"color palette {pal}")
        parts.append("wide establishing shot, empty scene, detailed environment, "
                     "anime background art, consistent architecture, 16:9")
        return ", ".join(p.strip(" ,") for p in parts if p and str(p).strip())
    parts = [
        style.get("style", ""),
        f"location: {scene.get('location', '')}",
        f"time: {scene.get('time', '')}",
        f"weather: {scene.get('weather', '')}",
        ("props: " + ", ".join(props)) if props else "",
        f"lighting: {scene.get('light', '')}",
    ]
    if scene.get("palette") or style.get("palette"):
        pal = scene.get("palette") or style.get("palette")
        if isinstance(pal, list):
            pal = " ".join(str(x) for x in pal)
        parts.append(f"color palette {pal}")
    sp = (scene.get("plate_prompt") or "").strip()
    if sp:
        parts.append(sp)
    parts.append("wide establishing shot, empty scene, no humans, detailed environment, "
                 "anime background art, consistent architecture, 16:9")
    return ", ".join(p.strip(" ,") for p in parts if p and str(p).strip())


def _scene_negative(style, scene):
    neg = [style.get("negative", ""), scene.get("plate_negative", "")]
    neg.append("people, person, crowd, "
               "text, watermark, signature, logo, frame, border, split screen, panorama distortion, "
               "monochrome, sketch, lineart")
    return ", ".join(x.strip(" ,") for x in neg if x and str(x).strip())


def _build_wide_workflow(prompt, neg, seed, ckpt, style_lora, style_weight, steps=28, cfg=5.5):
    wf = {}
    c = [0]

    def nid():
        c[0] += 1
        return str(c[0])

    ck = nid()
    wf[ck] = {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ckpt}}
    model, clip = [ck, 0], [ck, 1]
    if style_lora:
        lo = nid()
        wf[lo] = {"class_type": "LoraLoader",
                  "inputs": {"lora_name": style_lora, "strength_model": float(style_weight),
                             "strength_clip": float(style_weight),
                             "model": model, "clip": clip}}
        model, clip = [lo, 0], [lo, 1]
    pos = nid()
    wf[pos] = {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": clip}}
    negn = nid()
    wf[negn] = {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": clip}}
    lat = nid()
    wf[lat] = {"class_type": "EmptyLatentImage",
               "inputs": {"width": GEN_W, "height": GEN_H, "batch_size": 1}}
    ks = nid()
    wf[ks] = {"class_type": "KSampler",
              "inputs": {"seed": int(seed), "steps": int(steps), "cfg": float(cfg),
                         "sampler_name": "dpmpp_2m", "scheduler": "karras", "denoise": 1.0,
                         "model": model, "positive": [pos, 0], "negative": [negn, 0],
                         "latent_image": [lat, 0]}}
    v = nid()
    wf[v] = {"class_type": "VAELoader", "inputs": {"vae_name": "sdxl_vae.safetensors"}} \
        if "sdxl_vae.safetensors" in dc.model_list("VAELoader", "vae_name") else None
    if wf[v] is None:
        del wf[v]
        v = ck
        v_slot = 2
    else:
        v_slot = 0
    dec = nid()
    wf[dec] = {"class_type": "VAEDecode", "inputs": {"samples": [ks, 0], "vae": [v, v_slot]}}
    sav = nid()
    wf[sav] = {"class_type": "SaveImage",
               "inputs": {"filename_prefix": f"drama/plates/w_{seed}", "images": [dec, 0]}}
    return wf


def make_plates_for_scene(ep_dir, scene, style, plates, force=False, seed_base=0):
    sid = scene["id"]
    out_dir = ep_dir / "scenes" / sid / "plates"
    out_dir.mkdir(parents=True, exist_ok=True)
    canvas = pc.resolve_canvas(ep_dir)
    vertical = bool(canvas["vertical"])
    crop_aspect = canvas["aspect"]
    meta_p = out_dir / "plates.json"
    if meta_p.is_file() and not force and all((out_dir / f"{n}.png").is_file() for n in PLATE_FILES):
        try:
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
            if meta.get("wide_sha1"):
                # 旧横屏 plates 在竖屏 pro 项目里：直接用 wide 重新裁竖条，不必重跑 ComfyUI
                if meta.get("crop_aspect") != crop_aspect and (out_dir / "wide.png").is_file():
                    img = Image.open(out_dir / "wide.png").convert("RGB")
                    crops = _derive_crops(img, out_dir, vertical)
                    for k, v in crops.items():
                        v["sha1"] = _sha1(out_dir / v["file"])
                    meta["crop_aspect"] = crop_aspect
                    meta["plates"] = {"wide": meta.get("plates", {}).get("wide") or {
                        "file": "wide.png", "crop": [0, 0, WIDE_W, WIDE_H], "view": "wide",
                        "sha1": meta["wide_sha1"]}, **crops}
                    meta_p.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
                return meta, 0.0, True
        except Exception:
            pass

    ckpt = dc.resolve_checkpoint()
    style_lora = dc.resolve_style_lora(style.get("lora") or None) if (style.get("lora") or os.environ.get("SD_STYLE_LORA")) else ""
    style_weight = float(style.get("lora_weight", 0.7) or 0.7)
    prompt = _scene_prompt(scene, style)
    neg = _scene_negative(style, scene)
    seed = (int(seed_base) + int(hashlib.sha1(sid.encode()).hexdigest()[:8], 16)) & 0x7FFFFFFF
    if scene.get("plate_seed") is not None:
        seed = int(scene["plate_seed"])

    wf = _build_wide_workflow(prompt, neg, seed, ckpt, style_lora, style_weight,
                              steps=int(scene.get("plate_steps", 28)),
                              cfg=float(scene.get("plate_cfg", 5.5)))
    tmp_out = out_dir / "_wide_raw.png"
    t0 = time.time()
    dc.run_workflow(wf, timeout=900, dest=tmp_out)
    elapsed = time.time() - t0

    img = Image.open(tmp_out).convert("RGB").resize((WIDE_W, WIDE_H), Image.LANCZOS)
    wide_p = out_dir / "wide.png"
    img.save(wide_p)
    try:
        tmp_out.unlink()
    except Exception:
        pass

    crops = _derive_crops(img, out_dir, vertical)
    for k, v in crops.items():
        v["sha1"] = _sha1(out_dir / v["file"])

    wide_sha1 = _sha1(wide_p)
    meta = {
        "scene_id": sid,
        "wide_sha1": wide_sha1,
        "seed": seed,
        "gen_size": [GEN_W, GEN_H],
        "out_size": [WIDE_W, WIDE_H],
        "crop_aspect": crop_aspect,
        "crop_sizes": {k: list(Image.open(out_dir / v["file"]).size) for k, v in crops.items()},
        "prompt": prompt,
        "negative": neg,
        "checkpoint": ckpt,
        "style_lora": style_lora,
        "style_weight": style_weight,
        "elapsed_s": round(elapsed, 1),
        "plates": {
            "wide": {"file": "wide.png", "crop": [0, 0, WIDE_W, WIDE_H], "view": "wide",
                     "sha1": wide_sha1},
            **crops,
        },
    }
    meta_p.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    # 并排验收图
    thumbs = []
    for name in PLATE_FILES:
        im = Image.open(out_dir / f"{name}.png").convert("RGB")
        im.thumbnail((480, 360), Image.LANCZOS)
        canvas = Image.new("RGB", (480, 400), (24, 24, 24))
        canvas.paste(im, ((480 - im.width) // 2, 30 + (360 - im.height) // 2))
        d = ImageDraw.Draw(canvas)
        d.text((8, 8), f"{sid} / {name}", fill=(230, 230, 230))
        thumbs.append(canvas)
    sheet = Image.new("RGB", (480 * len(thumbs), 400), (12, 12, 12))
    for i, t in enumerate(thumbs):
        sheet.paste(t, (i * 480, 0))
    sheet.save(out_dir / "plates_sheet.png")
    plates[sid] = meta
    return meta, elapsed, False


def run(ep_or_bible, force=False, only=None, seed=0, keep_comfy=False):
    ep_dir, _ = ab.load_storyboard_ep(ep_or_bible) if hasattr(ab, "load_storyboard_ep") else (None, None)
    if ep_dir is None:
        p = Path(ep_or_bible).resolve()
        if (p / "bible").is_dir():
            ep_dir = p
        elif p.name == "bible":
            ep_dir = p.parent
        else:
            raise SystemExit(f"找不到 bible/: {p}")
    bible = ab.load_bible(ep_dir)
    style = bible["style"]
    scenes = bible["_scenes_raw"]
    only_set = {x.strip() for x in (only or "").split(",") if x.strip()}
    if only_set:
        scenes = [s for s in scenes if s["id"] in only_set]

    for sc in scenes:
        sc.setdefault("id", sc.get("id"))
    dc.ensure_server(disable_dynamic_vram=False)
    plates = {}
    try:
        # 保留已有记录
        for sc in bible["_scenes_raw"]:
            mp = ep_dir / "scenes" / sc["id"] / "plates" / "plates.json"
            if mp.is_file():
                try:
                    plates[sc["id"]] = json.loads(mp.read_text(encoding="utf-8"))
                except Exception:
                    pass
        for sc in scenes:
            meta, el, skipped = make_plates_for_scene(ep_dir, sc, style, plates, force=force, seed_base=seed)
            print(f"[plates] {sc['id']}: {'skip' if skipped else 'ok'} {el:.1f}s "
                  f"wide={meta['plates']['wide']['file']} sha1={meta['wide_sha1'][:10]}", flush=True)
    finally:
        pass
    (ep_dir / "scenes" / "plates.json").write_text(
        json.dumps(plates, ensure_ascii=False, indent=2), encoding="utf-8")
    return plates


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target", help="episode dir（含 bible/）或 bible 目录")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--only", default="", help="逗号分隔 scene id")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--keep-comfy", action="store_true", help="跑完不关 ComfyUI")
    args = ap.parse_args()
    try:
        run(args.target, force=args.force, only=args.only, seed=args.seed)
    finally:
        if not args.keep_comfy:
            dc.kill_server()


if __name__ == "__main__":
    main()
