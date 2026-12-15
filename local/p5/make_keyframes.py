#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
P5 动漫短剧 · 关键帧（first.png）

构图/景别/机位/场景/角色 全部在这一步定死；Wan I2V 只负责"让它动"。
做法：以场景板裁切图（wide/A/B/OTS）为 init 图做 img2img（denoise 0.55 左右），
      + 角色 LoRA（如有）+ 角色 trigger/appearance/wardrobe + 动作/景别 prompt。
      底图与场景板同源 → 陈设/光向/色调不漂；denoise 给人物/动作留出重绘空间。

产物：
  stills/shot-XX.png
  stills/keyframes.json（seed / prompt / init / lora 权重，供复现）

用法:
  py tools\\make_keyframes.py <项目目录> [--only 1,3] [--force] [--txt2img] [--denoise 0.55]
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

from asset_bible import load_bible, load_storyboard, build_prompt, loras_for  # noqa: E402


def log(m):
    print(f"[keyframe {time.strftime('%H:%M:%S')}] {m}", flush=True)


def nid_factory():
    n = [0]

    def nid():
        n[0] += 1
        return str(n[0])
    return nid


def run_img2img(cc, prompt, neg, init_path, denoise, width, height, steps, cfg,
                ckpt, seed, loras, clip_skip=None, sampler="euler_ancestral",
                scheduler="normal", out_prefix="drama/kf", timeout=1800):
    name = cc.upload_image(str(init_path))
    nid = nid_factory()
    wf = {}
    ck = nid()
    wf[ck] = {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ckpt}}
    MODEL, CLIP, VAE = [ck, 0], [ck, 1], [ck, 2]
    for lname, strength in (loras or []):
        lid = nid()
        wf[lid] = {"class_type": "LoraLoader", "inputs": {
            "lora_name": lname, "strength_model": float(strength), "strength_clip": float(strength),
            "model": MODEL, "clip": CLIP}}
        MODEL, CLIP = [lid, 0], [lid, 1]
    if clip_skip:
        cs = nid()
        wf[cs] = {"class_type": "CLIPSetLastLayer", "inputs": {"clip": CLIP, "stop_at_clip_layer": int(clip_skip)}}
        CLIP = [cs, 0]
    pos = nid(); wf[pos] = {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": CLIP}}
    negn = nid(); wf[negn] = {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": CLIP}}
    img = nid(); wf[img] = {"class_type": "LoadImage", "inputs": {"image": name}}
    enc = nid(); wf[enc] = {"class_type": "VAEEncode", "inputs": {"pixels": [img, 0], "vae": VAE}}
    ks = nid(); wf[ks] = {"class_type": "KSampler", "inputs": {
        "seed": int(seed), "steps": int(steps), "cfg": float(cfg),
        "sampler_name": sampler, "scheduler": scheduler, "denoise": float(denoise),
        "model": MODEL, "positive": [pos, 0], "negative": [negn, 0], "latent_image": [enc, 0]}}
    dec = nid(); wf[dec] = {"class_type": "VAEDecode", "inputs": {"samples": [ks, 0], "vae": VAE}}
    sav = nid(); wf[sav] = {"class_type": "SaveImage", "inputs": {"filename_prefix": out_prefix, "images": [dec, 0]}}
    return cc._run(wf, timeout=timeout)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("proj")
    ap.add_argument("--only", default="")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--txt2img", action="store_true", help="强制全部 txt2img（默认：有角色的镜头就是 txt2img，空镜才用场景板 img2img）")
    ap.add_argument("--denoise", type=float, default=0.0, help="0=用 style.img2img_denoise（默认 0.55）")
    args = ap.parse_args()
    proj = Path(args.proj).resolve()
    bible = load_bible(proj)
    sb = load_storyboard(proj)
    style = bible["style"]
    chars = bible["characters"]
    scenes = bible["scenes"]
    only = {int(x) for x in args.only.split(",") if x.strip().isdigit()}

    ckpt = style.get("ckpt") or "animagine-xl-4.0.safetensors"
    width = int(style.get("keyframe_width", 1216))
    height = int(style.get("keyframe_height", 704))
    steps = int(style.get("steps", 28))
    cfg = float(style.get("cfg", 6.0))
    sampler = style.get("sampler", "euler_ancestral")
    clip_skip = style.get("clip_skip")
    denoise = args.denoise or float(style.get("img2img_denoise", 0.55))

    stills = proj / "stills"
    stills.mkdir(exist_ok=True)
    vdir = stills / "versions"
    vdir.mkdir(exist_ok=True)
    ap_path = proj / "approvals.json"
    approvals = {}
    if ap_path.exists():
        try:
            approvals = json.loads(ap_path.read_text(encoding="utf-8-sig"))
        except Exception:
            approvals = {}
    from PIL import Image

    todo = []
    for i, shot in enumerate(sb["shots"], 1):
        if only and i not in only:
            continue
        target = stills / f"shot-{i:02d}.png"
        if target.exists() and not args.force:
            log(f"{i:02d} 已有关键帧，跳过（--force 重出）")
            continue
        todo.append((i, shot, target))
    if not todo:
        log("没有需要生成的关键帧")
        return

    from comfy_client import ComfyClient
    cc = ComfyClient()
    if not cc.is_up():
        log("启动 ComfyUI ...")
        cc.ensure_server(wait=180)
    ckpts = cc.list_checkpoints()
    if ckpt not in ckpts:
        cand = [c for c in ckpts if "animagine" in c.lower() or "illustrious" in c.lower() or "noob" in c.lower()]
        if not cand:
            raise SystemExit(f"[err] ckpt {ckpt} 不存在，可用：{ckpts[:8]}")
        ckpt = cand[0]
        log(f"ckpt 回退为 {ckpt}")
    lora_list = cc.list_loras()

    metas = {}
    kmeta = stills / "keyframes.json"
    if kmeta.exists():
        try:
            metas = json.loads(kmeta.read_text(encoding="utf-8"))
        except Exception:
            metas = {}

    for i, shot, target in todo:
        sid = shot.get("id") or f"s{i:02d}"
        prev = approvals.get(sid) or {}
        prev_ver = int(prev.get("version") or 0)
        # 旧版归档（即梦式：旧版不删，带版本号可回溯）
        if target.exists():
            old_v = prev_ver or 1
            shutil.copy2(target, vdir / f"{sid}_v{old_v:02d}.png")
            new_ver = (prev_ver or 1) + 1
        else:
            new_ver = prev_ver + 1 if prev_ver else 1
        pos, neg = build_prompt(shot, bible)
        loras = []
        for lname, w in loras_for(shot, bible):
            key = lname.replace("\\", "/")
            hit = next((x for x in lora_list
                        if x == lname or x.replace("\\", "/").endswith("/" + key.lstrip("/")) or x.replace("\\", "/") == key), None)
            if hit:
                loras.append((hit, w))
            else:
                log(f"{i:02d} [warn] LoRA 不存在，跳过: {lname}")

        # init：分镜 crop > refs[0] > 场景 wide
        sc = scenes.get(shot.get("scene"), {})
        pdir = proj / "scenes" / shot.get("scene", "") / "plates"
        crop_key = shot.get("crop") or "wide"
        init = None
        use_txt2img = args.txt2img or bool(shot.get("chars"))
        if not use_txt2img:
            if (pdir / f"{crop_key}.png").exists():
                init = pdir / f"{crop_key}.png"
            elif shot.get("refs"):
                r = Path(shot["refs"][0])
                r = r if r.is_absolute() else (proj / r)
                if r.exists():
                    init = r
            elif (pdir / "wide.png").exists():
                init = pdir / "wide.png"

        seed = shot.get("seed")
        if seed is None:
            c0 = (shot.get("chars") or [None])[0]
            if c0 and chars.get(c0, {}).get("seed") is not None:
                seed = int(chars[c0]["seed"])
        if seed is None:
            seed = abs(hash(f"{proj.name}-{sid}")) % 1000000

        # 空镜（无角色）用更低 denoise 保住场景板布局；有角色镜用全局 denoise 让人物能"长"出来
        shot_denoise = float(shot.get("denoise") or (denoise if shot.get("chars") else min(denoise, 0.45)))
        t0 = time.time()
        log(f"{i:02d} {sid}: {'img2img ' + init.name + f' denoise={shot_denoise}' if init else 'txt2img'} seed={seed} ...")
        if init:
            tmp = stills / f"_init-{i:02d}.png"
            im = Image.open(init).convert("RGB").resize((width, height))
            im.save(tmp)
            out = run_img2img(cc, pos, neg, tmp, shot_denoise, width, height, steps, cfg,
                              ckpt, seed, loras, clip_skip=clip_skip, sampler=sampler,
                              scheduler="normal", out_prefix=f"drama/{proj.name}/kf-{sid}")
            try:
                tmp.unlink()
            except Exception:
                pass
        else:
            out = cc.txt2img(pos, neg=neg, width=width, height=height, steps=steps, cfg=cfg,
                             ckpt=ckpt, seed=seed, sampler=sampler, scheduler="normal",
                             loras=loras or None, hires=False,
                             out_prefix=f"drama/{proj.name}/kf-{sid}", timeout=1800)
        if not out or not Path(out).exists():
            raise SystemExit(f"[err] {i:02d}: ComfyUI 无产出")
        Image.open(out).convert("RGB").save(target)
        shutil.copy2(target, vdir / f"{sid}_v{new_ver:02d}.png")
        metas[sid] = {"shot": i, "file": f"shot-{i:02d}.png", "version": new_ver, "seed": seed,
                      "init": str(init.relative_to(proj)) if init else None,
                      "denoise": shot_denoise if init else None,
                      "prompt": pos, "negative": neg, "lora": loras,
                      "sha1": hashlib.sha1(target.read_bytes()).hexdigest()}
        kmeta.write_text(json.dumps(metas, ensure_ascii=False, indent=1), encoding="utf-8")
        approvals[sid] = {"status": "待检查", "version": new_ver,
                          "updated": time.strftime("%Y-%m-%d %H:%M:%S"), "note": ""}
        ap_path.write_text(json.dumps(approvals, ensure_ascii=False, indent=1), encoding="utf-8")
        log(f"{i:02d} -> {target.name} v{new_ver} ({time.time()-t0:.0f}s)")


if __name__ == "__main__":
    main()
