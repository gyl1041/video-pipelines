#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""电影化短剧（cinema-v2）场景底图 + 镜头关键帧生成。

旧流程（推文式）：每镜独立 SDXL+FaceID 从零生成 → 同一个房间/街道每镜都变样。
cinema-v2：每场先出一张「空景 plate」（固定布局/陈设/光线/色调/seed）：
  * 同场所有镜头从同一张 plate 按 shot.crop 裁切 → 机位/景别变化，景物不变；
  * 人物用 SDXL FaceID + masked latent inpaint 叠进裁切画面，mask 外保持 plate 像素，
    出图后在 Python 里再用羽化蒙版做一次 alpha 合成，背景逐像素锁定；
  * 口型/动作镜可带 end_crop / end_compose 生成末帧（首尾帧 FLF 用）。

用法：
  python tools/cinema_stills.py <ep_dir> [--only 1,2] [--force]
                               [--plates-only] [--scenes S1,S2] [--skip-existing]
需 ComfyUI 在线（short_drama stage_stills 会自动用 --disable-dynamic-vram 启动）。
"""
import argparse
import json
import re
import os
import shutil
import sys
import time
from pathlib import Path

# 让脚本可独立运行：自动读取 av/.env（comfy_client 在 import 时读取 COMFY_ROOT 等）
def _load_dotenv():
    for cand in (Path(__file__).resolve().parent.parent.parent / ".env",
                 Path("/mnt/workspace/av/.env")):
        if cand.is_file():
            for ln in cand.read_text(encoding="utf-8").splitlines():
                ln = ln.strip()
                if not ln or ln.startswith("#") or "=" not in ln:
                    continue
                k, v = ln.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())
            return


_load_dotenv()

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS / "_vendor"))
sys.path.insert(0, str(TOOLS))
os.environ.setdefault("COMFY_ROOT", os.environ.get("COMFY_DIR", "/mnt/workspace/ComfyUI/ComfyUI"))

from asset_route import ensure_link  # noqa: E402
from comfy_client import ComfyClient  # noqa: E402

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

SDXL_CKPT = "Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors"
W, H = 1344, 768          # 生成分辨率（16:9 的略宽画幅，与 Wan 1280x704 接近）
OUT_W, OUT_H = 1920, 1080
STYLE_WORD = ("photorealistic cinematic film still, shot on 35mm, natural imperfect skin with "
              "visible pores, no makeup, no beauty retouching, cold overcast winter daylight, "
              "muted cold color grade, subtle film grain")
NEG_BASE = ("lineart, illustration, anime, cartoon, 3d render, cgi, plastic skin, waxy skin, "
            "airbrushed, beauty filter, makeup, lipstick, garbled text, watermark, signature, logo, subtitle, frame, border, lowres, blurry, jpeg artifacts, "
            "extra limbs, deformed, bad anatomy, extra fingers, fused fingers, mutated hand, "
            "duplicate person, multiple faces")
PLATE_NEG_EXTRA = ("people, person, man, woman, child, pedestrian, pedestrians, human, humans, "
                   "crowd, group, silhouette, face, figure, distant figure, walking person, car, vehicle, truck, bike, animal, "
                   "European architecture, British terrace houses, Western street")

FRAMING = {
    "establishing": "wide establishing shot, full body small in frame",
    "extreme_wide": "extreme wide shot, full body small in frame",
    "wide": "wide shot, full body in frame",
    "full": "full-body shot, head to feet",
    "medium": "medium shot from knees up, figure large in frame",
    "medium_close": "medium close-up from waist up, figure large in frame",
    "close": "close-up, head and shoulders, face large in frame",
    "extreme_close": "tight close-up, face and shoulders large in frame",
    "ots": "medium shot from waist up, figure large in frame, over-the-shoulder",
    "insert": "close detail shot",
    "reaction": "medium close-up from chest up, figure large in frame, candid reaction",
}
FOCUS = {
    "establishing": "deep focus, background clearly recognizable",
    "extreme_wide": "deep focus, background clearly recognizable",
    "wide": "deep focus, background clearly recognizable",
    "full": "natural depth of field, background clearly recognizable",
    "medium": "shallow depth of field, 35mm lens, background softly visible and recognizable",
    "medium_close": "shallow depth of field, 35mm lens, background softly visible and recognizable",
    "close": "shallow depth of field, 50mm lens, background softly blurred but recognizable",
    "extreme_close": "shallow depth of field, 50mm lens, background softly blurred",
    "ots": "shallow depth of field, 35mm lens, background softly visible and recognizable",
    "insert": "shallow depth of field, background recognizable",
    "reaction": "shallow depth of field, 35mm lens, background softly visible and recognizable",
}
DEFAULT_MASK = {
    "establishing": [0.42, 0.28, 0.58, 0.95],
    "extreme_wide": [0.42, 0.28, 0.58, 0.95],
    "wide": [0.36, 0.22, 0.64, 0.98],
    "full": [0.32, 0.12, 0.68, 0.99],
    "medium": [0.24, 0.06, 0.76, 1.0],
    "medium_close": [0.20, 0.02, 0.80, 1.0],
    "close": [0.16, 0.0, 0.84, 1.0],
    "extreme_close": [0.18, 0.0, 0.82, 1.0],
    "reaction": [0.18, 0.0, 0.82, 1.0],
    "ots": [0.34, 0.02, 0.82, 1.0],
    "insert": [0.25, 0.25, 0.75, 0.9],
}
DEFAULT_SHAPE = {
    "wide": "full", "full": "full", "establishing": "full", "extreme_wide": "full",
    "medium": "medium", "medium_close": "mcu", "close": "close", "extreme_close": "close",
    "reaction": "mcu", "ots": "medium", "insert": "bbox",
}


def log(m):
    print(f"[cinema-stills {time.strftime('%H:%M:%S')}] {m}", flush=True)


def load_series(ep_dir: Path):
    p = ep_dir.parent / "series.json"
    try:
        return json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception:
        return {}


def slug(s):
    import re
    return re.sub(r"[^A-Za-z0-9_]+", "_", str(s or "")).strip("_") or "S"


def crop_plate(plate_img: Image.Image, crop, w=W, h=H) -> Image.Image:
    pw, ph = plate_img.size
    x0, y0, x1, y1 = crop or [0, 0, 1, 1]
    x0, y0, x1, y1 = max(0.0, x0), max(0.0, y0), min(1.0, x1), min(1.0, y1)
    box = (int(round(x0 * pw)), int(round(y0 * ph)), int(round(x1 * pw)), int(round(y1 * ph)))
    box = (max(0, box[0]), max(0, box[1]), min(pw, max(box[2], box[0] + 2)), min(ph, max(box[3], box[1] + 2)))
    return plate_img.crop(box).resize((w, h), Image.LANCZOS)


def make_mask(w, h, bbox, shape="mcu"):
    """按景别生成贴合人物剪影的羽化蒙版。

    关键：蒙版必须紧贴「头-颈-肩-躯干」轮廓，而不是一个宽松的大椭圆+大梯形。
    宽松蒙版会让 SDXL 在蒙版内的背景区域自由发挥（凭空画车/路人/光斑），
    即使蒙版外像素锁定，也会在人物周围出现一圈「另一个场景」。
    剪影形状约定：bbox 是该人物的取景框（x0,y0,x1,y1 归一化）。
      close: 头占 bbox 上部 52%，胸肩占下部
      mcu  : 中近景（头占上部 ~38%）
      medium / bust: 中景（腰以上，头占上部 ~28%）
      full : 全身
      bbox : 椭圆（道具/局部）
    """
    x0, y0, x1, y1 = [float(v) for v in bbox]
    x0, x1 = sorted((max(0.0, min(1.0, x0)), max(0.0, min(1.0, x1))))
    y0, y1 = sorted((max(0.0, min(1.0, y0)), max(0.0, min(1.0, y1))))
    py0, py1 = int(y0 * h), int(y1 * h)
    px0, px1 = int(x0 * w), int(x1 * w)
    bw, bh = max(6, px1 - px0), max(6, py1 - py0)
    cx = (px0 + px1) // 2
    m = np.zeros((h, w), np.uint8)

    def ell(cy_f, ry_f, rx_f):
        cv2.ellipse(m, (cx, int(py0 + bh * cy_f)),
                    (max(2, int(bw * rx_f)), max(2, int(bh * ry_f))),
                    0, 0, 360, 255, -1)

    def torso(y_f, shoulder_w, bottom_w):
        sy = py0 + bh * y_f
        pts = np.array([
            [cx - bw * 0.09, sy - bh * 0.04],
            [cx + bw * 0.09, sy - bh * 0.04],
            [cx + bw * shoulder_w, sy + bh * 0.05],
            [cx + bw * bottom_w, py1],
            [cx - bw * bottom_w, py1],
            [cx - bw * shoulder_w, sy + bh * 0.05],
        ], np.int32)
        cv2.fillPoly(m, [pts], 255, lineType=cv2.LINE_AA)

    if shape == "full":
        ell(0.085, 0.085, 0.20)
        # 躯干 + 手臂
        torso(0.17, 0.26, 0.25)
        # 腰/腿
        for sgn in (-1, 1):
            pts = np.array([
                [cx + sgn * bw * 0.01, py0 + bh * 0.50],
                [cx + sgn * bw * 0.25, py0 + bh * 0.50],
                [cx + sgn * bw * 0.23, py1],
                [cx + sgn * bw * 0.04, py1],
            ], np.int32)
            cv2.fillPoly(m, [pts], 255, lineType=cv2.LINE_AA)
    elif shape == "bbox":
        cv2.ellipse(m, (cx, (py0 + py1) // 2), (max(2, int(bw * 0.46)), max(2, int(bh * 0.46))),
                    0, 0, 360, 255, -1)
    elif shape in ("close", "close_bust"):
        ell(0.26, 0.26, 0.24)
        torso(0.50, 0.32, 0.49)
    elif shape in ("mcu", "mcu_bust", "bust"):
        ell(0.19, 0.19, 0.21)
        torso(0.36, 0.32, 0.48)
    else:  # medium
        ell(0.14, 0.14, 0.19)
        torso(0.27, 0.30, 0.46)
    # 颈部连接（避免头和肩之间出现无蒙版缝隙）
    nw = bw * 0.10
    ny0 = int(py0 + bh * 0.12)
    ny1 = int(py0 + bh * 0.56)
    cv2.rectangle(m, (cx - int(nw), ny0), (cx + int(nw), ny1), 255, -1)
    k = max(7, int(min(w, h) * 0.014)) | 1
    return cv2.GaussianBlur(m, (k, k), 0)


def _img2np(img: Image.Image):
    return np.asarray(img.convert("RGB"), dtype=np.uint8)


def _np2img(arr):
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


def _tmp_path(ep_dir: Path, name: str) -> Path:
    d = ep_dir / "_tmp" / "cinema_stills"
    d.mkdir(parents=True, exist_ok=True)
    return d / name


def _uniq(ep_dir: Path, prefix: str, k: int) -> str:
    tag = time.strftime("%H%M%S") + f"{os.getpid() % 1000:03d}"
    return f"{prefix}_{tag}_{k}"


def sdxl_img2img(cc, init_path, prompt, neg, seed=1, steps=30, cfg=5.5, denoise=0.62,
                 out_prefix="comfy/cinema_i2i", timeout=1200):
    """SDXL img2img：用于同一场景的反打 plate（低重绘，继承色调/材质/建筑语言）。"""
    name = cc.upload_image(str(init_path))
    g = {"n": 0}

    def nid():
        g["n"] += 1
        return str(g["n"])
    wf = {}
    ck = nid(); wf[ck] = {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": SDXL_CKPT}}
    li = nid(); wf[li] = {"class_type": "LoadImage", "inputs": {"image": name}}
    ve = nid(); wf[ve] = {"class_type": "VAEEncode", "inputs": {"pixels": [li, 0], "vae": [ck, 2]}}
    pos = nid(); wf[pos] = {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": [ck, 1]}}
    ng = nid(); wf[ng] = {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": [ck, 1]}}
    ks = nid(); wf[ks] = {"class_type": "KSampler",
                          "inputs": {"seed": int(seed), "steps": int(steps), "cfg": float(cfg),
                                     "sampler_name": "dpmpp_2m", "scheduler": "karras",
                                     "denoise": float(denoise), "model": [ck, 0],
                                     "positive": [pos, 0], "negative": [ng, 0], "latent_image": [ve, 0]}}
    dec = nid(); wf[dec] = {"class_type": "VAEDecode", "inputs": {"samples": [ks, 0], "vae": [ck, 2]}}
    sv = nid(); wf[sv] = {"class_type": "SaveImage",
                          "inputs": {"filename_prefix": out_prefix, "images": [dec, 0]}}
    return cc._run(wf, timeout=timeout)


def sdxl_faceid_inpaint(cc, ep_dir, canvas_np, mask_u8, ref_path, prompt, neg, seed=1,
                        steps=30, cfg=5.0, weight=0.68, wf2=0.85, tag="k", timeout=1200,
                        use_faceid=True):
    """把角色按 mask 重绘进 plate 裁切画面（FaceID 锁脸 + masked latent inpaint）。"""
    h, w = canvas_np.shape[:2]
    k = _uniq(ep_dir, tag, int(time.time() * 1000) % 100000)
    canvas_p = _tmp_path(ep_dir, f"{k}_canvas.png")
    mask_p = _tmp_path(ep_dir, f"{k}_mask.png")
    _np2img(canvas_np).save(canvas_p)
    Image.fromarray(mask_u8, "L").save(mask_p)
    c_name = cc.upload_image(str(canvas_p))
    m_name = cc.upload_image(str(mask_p))
    r_name = cc.upload_image(str(ref_path))
    g = {"n": 0}

    def nid():
        g["n"] += 1
        return str(g["n"])
    wf = {}
    ck = nid(); wf[ck] = {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": SDXL_CKPT}}
    ci = nid(); wf[ci] = {"class_type": "LoadImage", "inputs": {"image": c_name}}
    mi = nid(); wf[mi] = {"class_type": "LoadImage", "inputs": {"image": m_name}}
    mt = nid(); wf[mt] = {"class_type": "ImageToMask", "inputs": {"image": [mi, 0], "channel": "red"}}
    ve = nid(); wf[ve] = {"class_type": "VAEEncode", "inputs": {"pixels": [ci, 0], "vae": [ck, 2]}}
    sn = nid(); wf[sn] = {"class_type": "SetLatentNoiseMask",
                          "inputs": {"samples": [ve, 0], "mask": [mt, 0]}}
    model_src = [ck, 0]
    if use_faceid:
        uni = nid(); wf[uni] = {"class_type": "IPAdapterUnifiedLoaderFaceID",
                                "inputs": {"model": [ck, 0], "preset": "FACEID PLUS V2",
                                           "lora_strength": 0.6, "provider": "CUDA"}}
        ri = nid(); wf[ri] = {"class_type": "LoadImage", "inputs": {"image": r_name}}
        fid = nid(); wf[fid] = {"class_type": "IPAdapterFaceID",
                                "inputs": {"model": [uni, 0], "ipadapter": [uni, 1], "image": [ri, 0],
                                           "weight": float(weight), "weight_faceidv2": float(wf2),
                                           "weight_type": "linear", "combine_embeds": "concat",
                                           "start_at": 0.0, "end_at": 1.0, "embeds_scaling": "V only"}}
        model_src = [fid, 0]
    pos = nid(); wf[pos] = {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": [ck, 1]}}
    ng = nid(); wf[ng] = {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": [ck, 1]}}
    ks = nid(); wf[ks] = {"class_type": "KSampler",
                          "inputs": {"seed": int(seed), "steps": int(steps), "cfg": float(cfg),
                                     "sampler_name": "dpmpp_2m", "scheduler": "karras",
                                     "denoise": 1.0, "model": model_src,
                                     "positive": [pos, 0], "negative": [ng, 0], "latent_image": [sn, 0]}}
    dec = nid(); wf[dec] = {"class_type": "VAEDecode", "inputs": {"samples": [ks, 0], "vae": [ck, 2]}}
    sv = nid(); wf[sv] = {"class_type": "SaveImage",
                          "inputs": {"filename_prefix": f"comfy/cinema/{ep_dir.name}/{tag}", "images": [dec, 0]}}
    outp = cc._run(wf, timeout=timeout)
    gen = Image.open(outp).convert("RGB")
    if gen.size != (w, h):
        gen = gen.resize((w, h), Image.LANCZOS)
    gen_np = _img2np(gen).astype(np.float32)
    a = (mask_u8.astype(np.float32) / 255.0)[..., None]
    out = canvas_np.astype(np.float32) * (1.0 - a) + gen_np * a
    return np.clip(out, 0, 255).astype(np.uint8)


def plate_prompt(scene, plate_def, series):
    loc = (series.get("locations") or {}).get(scene.get("location") or "") or {}
    st = scene.get("set") or {}
    bits = [plate_def.get("prompt") or st.get("prompt") or "",
            loc.get("env", ""), st.get("light") or loc.get("light", ""),
            st.get("palette") or loc.get("palette", ""),
            plate_def.get("extra", "")]
    body = ", ".join(x.strip(" ,") for x in bits if x and str(x).strip())
    return (f"utterly deserted and empty street scene, uninhabited, completely empty of people, no cars, "
            f"no animals, {body}, {STYLE_WORD}, 16:9 composition, cinematic location photograph")


def gen_plates(ep_dir, data, series, cc, force=False, plates_only_scenes=None):
    scenes = data.get("scenes") or []
    plates_dir = ep_dir / "plates"
    plates_dir.mkdir(parents=True, exist_ok=True)
    series_neg = (series.get("negative_extra") or "").strip()
    neg_plate = ", ".join(x for x in (NEG_BASE, PLATE_NEG_EXTRA, series_neg) if x)
    out = {}
    for si, scene in enumerate(scenes, 1):
        sid = scene.get("id") or f"S{si}"
        if plates_only_scenes and sid not in plates_only_scenes:
            continue
        st = scene.get("set") or {}
        plates = st.get("plates") or {}
        loc_seed = int(((series.get("locations") or {}).get(scene.get("location") or "") or {}).get("seed") or 300000 + si * 100)
        for pname in plates:
            pdef = plates[pname] or {}
            fp = plates_dir / f"{slug(sid)}_{pname}.png"
            if fp.exists() and not force:
                out[(sid, pname)] = fp
                continue
            prompt = plate_prompt(scene, pdef, series)
            seed = int(pdef.get("seed") if pdef.get("seed") is not None else loc_seed + ord(str(pname)[0]))
            t0 = time.time()
            if pdef.get("from"):
                src_fp = plates_dir / f"{slug(sid)}_{pdef['from']}.png"
                if not src_fp.exists():
                    raise SystemExit(f"[err] plate {sid}/{pname} from={pdef['from']} 尚未生成: {src_fp}")
                init = Image.open(src_fp).convert("RGB")
                crop = pdef.get("init_crop")
                if crop:
                    init = crop_plate(init, crop, W, H)
                else:
                    init = init.resize((W, H), Image.LANCZOS)
                tmp = _tmp_path(ep_dir, f"{slug(sid)}_{pname}_init.png")
                init.save(tmp)
                outp = sdxl_img2img(cc, tmp, prompt, neg_plate, seed=seed,
                                    steps=int(pdef.get("steps", 30)), cfg=float(pdef.get("cfg", 5.5)),
                                    denoise=float(pdef.get("denoise", 0.62)),
                                    out_prefix=f"comfy/cinema/{ep_dir.name}/plate_{slug(sid)}_{pname}")
                log(f"plate {sid}/{pname} <- from {pdef['from']} denoise={pdef.get('denoise', 0.62)}")
            else:
                outp = cc.txt2img(prompt, neg=neg_plate, width=W, height=H,
                                  steps=int(pdef.get("steps", 30)), cfg=float(pdef.get("cfg", 5.5)),
                                  ckpt=SDXL_CKPT, seed=seed, sampler="dpmpp_2m", scheduler="karras",
                                  loras=[], hires=True, hires_scale=1.35, hires_denoise=0.32,
                                  out_prefix=f"comfy/cinema/{ep_dir.name}/plate_{slug(sid)}_{pname}")
                log(f"plate {sid}/{pname} txt2img seed={seed}")
            img = Image.open(outp).convert("RGB")
            if img.size != (OUT_W, OUT_H):
                img = img.resize((OUT_W, OUT_H), Image.LANCZOS)
            img.save(fp)
            out[(sid, pname)] = fp
            log(f"  -> {fp.relative_to(ep_dir)} ({img.size[0]}x{img.size[1]}, {time.time()-t0:.1f}s)")
    return out


def char_ref_path(ep_dir, series, name):
    ch = (series.get("characters") or {}).get(name) or {}
    for r in (ch.get("ref_images") or []):
        p = Path(r)
        if not p.is_absolute():
            p = ep_dir.parent / r
        if p.is_file():
            return p
    return None


def birefnet_matte(cc, ep_dir, img_path, tag):
    """用 ComfyUI 内置 RemoveBackground(BiRefNet) 抠出生成图里的人形 alpha (0..1)。"""
    up = cc.upload_image(str(img_path))
    wf = {
        "1": {"class_type": "LoadBackgroundRemovalModel",
              "inputs": {"bg_removal_name": "BiRefNet_lite.safetensors"}},
        "2": {"class_type": "LoadImage", "inputs": {"image": up}},
        "3": {"class_type": "RemoveBackground",
              "inputs": {"bg_removal_model": ["1", 0], "image": ["2", 0], "resolution": 1024}},
        "4": {"class_type": "MaskToImage", "inputs": {"mask": ["3", 0]}},
        "5": {"class_type": "SaveImage",
              "inputs": {"images": ["4", 0],
                         "filename_prefix": f"comfy/cinema/{ep_dir.name}/matte_{tag}"}},
    }
    outp = cc._run(wf, timeout=600)
    m = np.asarray(Image.open(outp).convert("L"), dtype=np.float32) / 255.0
    # 只保留面积足够大的连通域，丢掉背景里误检的小碎块
    binm = (m > 0.25).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(binm, 8)
    if n > 1:
        keep = np.zeros_like(binm)
        h, w = binm.shape
        for i in range(1, n):
            if stats[i, cv2.CC_STAT_AREA] >= 0.005 * w * h:
                keep[lab == i] = 1
        if keep.sum() > 0:
            keep = cv2.dilate(keep, np.ones((9, 9), np.uint8))
            m = m * keep
    m[m < 0.02] = 0.0
    return m


def paste_person(canvas, gen_path, alpha, bbox, W, H):
    """把抠好的人像按 compose bbox（归一化取景框）缩放/对齐后贴到 plate 裁切画布上。

    背景区域（alpha=0）保持 canvas 原像素，从而同场所有镜头背景逐像素同源。
    """
    gen = Image.open(gen_path).convert("RGB").resize((W, H), Image.LANCZOS)
    a_full = np.asarray(Image.fromarray((alpha * 255).astype(np.uint8)).resize((W, H), Image.LANCZOS),
                        dtype=np.float32) / 255.0
    a_full[a_full < 0.01] = 0.0
    ys, xs = np.where(a_full > 0.5)
    if len(xs) == 0:
        raise RuntimeError(f"BiRefNet 没抠出人物: {gen_path}")
    pad = max(2, int(0.008 * W))
    px0, px1 = max(0, xs.min() - pad), min(W, xs.max() + 1 + pad)
    py0, py1 = max(0, ys.min() - pad), min(H, ys.max() + 1 + pad)
    pw, ph = px1 - px0, py1 - py0
    gen_np = np.asarray(gen, dtype=np.uint8)
    crop_rgb = gen_np[py0:py1, px0:px1]
    crop_a = a_full[py0:py1, px0:px1]
    x0, y0, x1, y1 = [float(v) for v in bbox]
    tx0, tx1 = int(round(x0 * W)), int(round(x1 * W))
    ty0, ty1 = int(round(y0 * H)), int(round(y1 * H))
    tw, th = max(8, tx1 - tx0), max(8, ty1 - ty0)
    scale = min(tw / pw, th / ph)
    nw, nh = max(4, int(round(pw * scale))), max(4, int(round(ph * scale)))
    person = Image.fromarray(crop_rgb, "RGB").resize((nw, nh), Image.LANCZOS)
    pa = np.asarray(Image.fromarray((crop_a * 255).astype(np.uint8), "L").resize((nw, nh), Image.LANCZOS),
                    dtype=np.float32) / 255.0
    pa[pa < 0.01] = 0.0
    dx = int(round((tx0 + tx1) / 2 - nw / 2))
    dy = int(ty1 - nh)
    dx = max(0, min(W - nw, dx))
    dy = max(0, min(H - nh, dy))
    out = canvas.copy()
    region = out[dy:dy + nh, dx:dx + nw].astype(np.float32)
    p_np = np.asarray(person, dtype=np.float32)
    out[dy:dy + nh, dx:dx + nw] = np.clip(region * (1.0 - pa[..., None]) + p_np * pa[..., None],
                                          0, 255).astype(np.uint8)
    full_a = np.zeros((H, W), np.float32)
    full_a[dy:dy + nh, dx:dx + nw] = pa
    # 人物最终落位框（归一化），写入 meta 供一致性卡口参考
    placed = [dx / W, dy / H, (dx + nw) / W, (dy + nh) / H]
    return out, full_a, placed


def _side_of(desc):
    d = str(desc or "").lower()
    if re.search(r"on the right side|right third|right side of (the )?frame|standing on the right", d):
        return "right"
    if re.search(r"on the left side|left third|left side of (the )?frame|standing on the left", d):
        return "left"
    if re.search(r"frame right|toward the right|to the right", d):
        return "right"
    if re.search(r"frame left|toward the left|to the left", d):
        return "left"
    return ""


def _facing_side(desc):
    """人物朝向/视线方向（不是站位）：left / right / ''。"""
    d = str(desc or "").lower()
    for m in re.finditer(r"(three-quarters? to the|facing|looking|stare|staring|gaze)[^,]{0,40}?(right|left)|frame (right|left)", d):
        side = m.group(2) or m.group(3)
        if side:
            return side
    return ""


def _place_side(desc, bbox, n_entries):
    """构图站位：对白轴线留视线空间（看右站左、看左站右）。"""
    facing = _facing_side(desc)
    if facing == "right":
        return "left"
    if facing == "left":
        return "right"
    s = _side_of(desc)
    if s:
        return s
    cxm = (float(bbox[0]) + float(bbox[2])) / 2
    if n_entries > 1 or cxm < 0.45:
        return "left"
    if cxm > 0.55:
        return "right"
    return ""


def _gaze_of(desc):
    facing = _facing_side(desc)
    d = str(desc or "").lower()
    if "looking down" in d or "head lowered" in d or "eyes cast down" in d:
        return "head lowered slightly, eyes cast down, not looking at camera"
    if facing == "left":
        return "body and head turned three-quarters toward the left side of frame, in three-quarter profile, gaze directed off-camera to the left, not looking at camera"
    if facing == "right":
        return "body and head turned three-quarters toward the right side of frame, in three-quarter profile, gaze directed off-camera to the right, not looking at camera"
    return "turned slightly to the side in three-quarter view, looking off-camera, not looking at camera"


def _compact_subject(ch, name):
    age = ch.get("age") or 25
    gender = ch.get("gender") or "person"
    if gender == "man":
        who = f"a handsome {age}-year-old mainland Chinese man, Chinese TV drama actor, clear double eyelids, bright almond eyes, soft oval face, short natural black hair with soft fringe, natural skin texture with visible pores"
    elif gender == "woman":
        who = f"a beautiful {age}-year-old mainland Chinese woman, Chinese TV drama actress, clear double eyelids, large bright almond eyes, gentle oval face, long loose black hair down past her shoulders, natural skin texture with visible pores"
    else:
        who = f"a {age}-year-old Chinese child"
    wardrobe = str(ch.get("wardrobe") or "").strip(" ,")
    items = [x.strip() for x in wardrobe.split(",") if x.strip()]
    keep = []
    for it in items:
        it = re.sub(r"^wearing\s+", "", it)
        if not keep:
            keep.append(it)
        elif len(" ".join(keep + [it]).split()) <= 10:
            keep.append(it)
    return f"{who}, wearing " + ", ".join(keep) if keep else who


def _look_phrase(desc):
    facing = _facing_side(desc)
    d = str(desc or "").lower()
    if "looking down" in d or "head lowered" in d or "eyes cast down" in d:
        if facing == "left":
            return "head lowered and turned three-quarters to the left, looking down and away, not looking at camera"
        if facing == "right":
            return "head lowered and turned three-quarters to the right, looking down and away, not looking at camera"
        return "head lowered, looking down and away, not looking at camera"
    if facing == "left":
        return ("seen in three-quarter profile turned to the left, showing the right cheek, head turned left, "
                "body angled to the left, looking off-camera left, not looking at camera")
    if facing == "right":
        return ("seen in three-quarter profile turned to the right, showing the left cheek, head turned right, "
                "body angled to the right, looking off-camera right, not looking at camera")
    return "turned slightly in three-quarter view, looking off-camera, not looking at camera"


def _core_desc(desc, speaking):
    parts = [x.strip() for x in re.split(r",", str(desc or "")) if x.strip()]
    drop = re.compile(
        r"^(standing|on the|in the|at the|close-up|medium|full|body three|face three|"
        r"looking toward an off-screen|looking at the (man|woman)|staring at an off-screen|"
        r"worn |wearing |a faded|under a worn)", re.I)
    keep = []
    for x in parts:
        if drop.search(x):
            continue
        if speaking and re.search(r"mouth set|lips pressed|mouth closed", x, re.I):
            continue
        keep.append(x)
    txt = ", ".join(keep)
    if speaking:
        txt = (txt + ", mouth slightly open speaking").strip(", ")
    elif not re.search(r"mouth|lips", txt, re.I):
        txt = (txt + ", mouth closed").strip(", ")
    words = txt.split()
    if len(words) > 16:
        txt = " ".join(words[:16]).rstrip(",")
    return txt


def _short_env(env_en, light):
    clauses = [c.strip() for c in str(env_en or "").split(",") if c.strip()]
    chosen, used = [], 0
    for cl in clauses:
        if re.search(r"no western|architecture|palette|schinese", cl, re.I):
            continue
        w = len(cl.split())
        if w < 2 or w > 14:
            continue
        if used + w > 14:
            continue
        chosen.append(cl)
        used += w
        if used >= 12:
            break
    if not chosen:
        chosen = ["a shabby northern Chinese small-town street in winter, wet cracked road, dirty snow"]
    lt = " ".join(str(light or "cold overcast winter daylight").split()[:6])
    return ", ".join(chosen + [lt])


def _inpaint_region(ce, mask, n_entries, side=None):
    x0, y0, x1, y1 = [float(v) for v in mask]
    x0, x1 = sorted((max(0.0, min(1.0, x0)), max(0.0, min(1.0, x1))))
    if n_entries > 1:
        if (x0 + x1) / 2 <= 0.5:
            rx0, rx1 = 0.0, min(0.53, max(x1 + 0.10, 0.45))
        else:
            rx0, rx1 = max(0.47, min(x0 - 0.10, 0.55)), 1.0
    else:
        side = side if side is not None else _place_side(ce.get("desc"), mask, n_entries)
        if side == "left":
            rx0, rx1 = 0.0, min(0.68, max(0.60, x1 + 0.06))
        elif side == "right":
            rx0, rx1 = max(0.32, min(0.40, x0 - 0.06)), 1.0
        else:
            rx0, rx1 = max(0.0, x0 - 0.12), min(1.0, x1 + 0.12)
    return [round(rx0, 4), 0.03, round(rx1, 4), 1.0]


def _rect_mask(w, h, reg, sigma):
    x0, y0, x1, y1 = [float(v) for v in reg]
    m = np.zeros((h, w), np.uint8)
    cv2.rectangle(m, (int(x0 * w), int(y0 * h)), (int(x1 * w), int(y1 * h)), 255, -1)
    return cv2.GaussianBlur(m, (0, 0), sigma)


def _candidate_score(raw, ss, facing, ref_emb, _ccast):
    """候选评分：必须有人脸、身份相似度够、朝向正确且不是正面证件照、脸大小合理。"""
    try:
        fs = _ccast.faces_of(raw[:, :, ::-1].copy())
    except Exception:
        fs = []
    if not fs:
        return -6.0, None, -1.0
    f = fs[0]
    x1, y1, x2, y2 = [float(v) for v in f["box"]]
    fw, fh = x2 - x1, y2 - y1
    sim_v = -1.0
    if ref_emb is not None:
        try:
            sim_v = _ccast.sim(f["emb"], ref_emb)
        except Exception:
            sim_v = -1.0
    sim_score = (sim_v - 0.30) * 6.0
    if sim_v < 0.42:
        sim_score -= 4.0
    target_h = {"close": 0.34, "extreme_close": 0.38, "medium_close": 0.30,
                "reaction": 0.30, "medium": 0.28, "ots": 0.26, "full": 0.16,
                "wide": 0.14, "establishing": 0.12, "extreme_wide": 0.12}.get(ss, 0.30)
    hfrac = fh / max(1.0, H)
    size_score = -abs(hfrac - target_h) * 5.0
    if hfrac > target_h + 0.10:
        size_score -= (hfrac - target_h - 0.10) * 15.0
    border_pen = 0.0
    if x1 < 0.015 * W or x2 > 0.985 * W or y1 < 0.015 * H or y2 > 0.985 * H:
        border_pen = -5.0
    size_score += border_pen
    yaw = float(f.get("yaw", 0.0))
    if facing == "right":
        signed = yaw
    elif facing == "left":
        signed = -yaw
    else:
        signed = abs(yaw)
    if facing in ("left", "right"):
        if signed < 0.03:
            yaw_score = -2.0
        else:
            yaw_score = min(signed, 0.35) * 3.0 - max(0.0, signed - 0.85) * 2.0
    else:
        yaw_score = 0.0
    extra = -4.0 * max(0, len(fs) - 1)
    return sim_score + size_score + yaw_score + extra, f, sim_v


def compose_shot(ep_dir, series, cc, plate_img, shot, compose_entries, crop, idx,
                 seed_base, force, tag, out_path, meta_key, reuse_gens=None):
    """cinema-v3 集成式关键帧：
    1) 在 plate 裁切画面上 masked latent inpaint 生成人物（不接 FaceID，避免正面证件照）；
       跑 2 个 seed 按 FaceID/构图启发式选一张（脸够大、朝向对、无多余人）；
    2) BiRefNet 抠出人物，按轴线把人物移到左/右三分之一，再叠回原 plate 裁切背景；
    3) 把头部裁出来放大到 768 跑 FaceID 二次固化（锁脸且保留 3/4 侧脸/场景光），
       再按羽化椭圆贴回全身帧。
    """
    import check_cast as _ccast
    base = crop_plate(plate_img, crop, W, H)
    canvas = _img2np(base)
    chars = series.get("characters") or {}
    loc = (series.get("locations") or {}).get(shot.get("scene") or "") or {}
    st = (shot.get("_scene_set") or {})
    if not st:
        st = shot.get("set") or {}
    env_bits = [st.get("prompt"), loc.get("env")]
    env_raw = shot.get("scene_env_en") or ", ".join(x for x in env_bits if x and str(x).strip())
    _bad = re.compile(r"empty|emptied|nobody|no people|no person|uninhabited|deserted|establishing|"
                      r"wide eye-level|completely empty|without people|no humans", re.I)
    _clauses = []
    for cl in re.split(r",", env_raw):
        cl = cl.strip()
        if not cl:
            continue
        if _bad.search(cl):
            cl2 = re.sub(r"^(wide eye-level establishing shot looking across an? )?(empty|deserted|uninhabited)\s+", "", cl, flags=re.I)
            if _bad.search(cl2):
                continue
            cl = cl2
        _clauses.append(cl)
    light = st.get("light") or loc.get("light") or ""
    palette = st.get("palette") or loc.get("palette") or ""
    loc_env = loc.get("env") or ""
    env_en = ", ".join(x for x in (", ".join(_clauses), loc_env, light, palette) if x and x.strip())
    ss = shot.get("shot_size") or "medium"
    framing = FRAMING.get(ss, "medium shot from the waist up, standing naturally")
    focus = FOCUS.get(ss, "shallow depth of field, 35mm lens, background softly visible and recognizable")
    series_neg = (series.get("negative_extra") or "").strip()
    char_neg_extra = ""
    neg = ", ".join(x for x in (
        NEG_BASE, series_neg,
        "wrong clothes, modern luxury, extra people, extra person, crowd, pedestrians, car, vehicle, truck, bike, animal, "
        "halo, glow, split image, collage, border, frame, facing camera, looking at camera, eye contact, frontal portrait, "
        "passport photo, ID photo, mugshot, studio portrait, studio lighting, warm studio light, centered composition, "
        "symmetrical, cutout, sticker, giant head, oversized face, straight-on face, front view, looking at viewer, "
        "background person, second person, person in background"
    ) if x)
    entries = []
    for ce in (compose_entries or []):
        if isinstance(ce, str):
            ce = {"char": ce}
        entries.append(dict(ce))
    n_entries = len([ce for ce in entries if ce.get("char") in chars])
    meta_entries = []
    gens_rel = []
    union_a = np.zeros((H, W), np.float32)
    done = []
    for ci, ce in enumerate(entries):
        name = ce.get("char")
        if name not in chars:
            log(f"  ! shot {idx:02d} compose 角色 {name} 不在 series，跳过")
            continue
        ch = chars[name]
        ref = char_ref_path(ep_dir, series, name)
        if ref is None:
            raise SystemExit(f"[err] 角色 {name} 没有可用 ref_images（FaceID 需要参考脸）")
        bbox = ce.get("mask") or DEFAULT_MASK.get(ss, [0.24, 0.06, 0.76, 1.0])
        shape = ce.get("shape") or DEFAULT_SHAPE.get(ss, "mcu")
        desc = ce.get("desc") or shot.get("compose_desc") or ""
        if isinstance(desc, dict):
            desc = desc.get(name, "")
        pose = ce.get("pose") or ""
        expr = ce.get("expression") or ""
        facing = _facing_side(desc)
        place = _place_side(desc, bbox, n_entries)
        reg = ce.get("inpaint") or _inpaint_region(ce, bbox, n_entries, side=place)
        speaking = (name == shot.get("speaker")) and bool(shot.get("text")) and bool(shot.get("lip", True))
        desc_clean = re.sub(r"mouth closed", "", desc, flags=re.I)
        if speaking:
            desc_clean += ", mouth slightly open speaking"
        elif not re.search(r"mouth|lips", desc_clean, flags=re.I):
            desc_clean += ", mouth closed, lips together"
        subject = _compact_subject(ch, name)
        place_phrase = (f"standing in the {place} third of frame" if place else "standing off-center in frame")
        core_desc = _core_desc(desc, speaking)
        look = _look_phrase(desc)
        env_short = _short_env(env_en, st.get("light") or loc.get("light"))
        feats = str(ch.get("features") or "").strip(" ,")
        if feats:
            feats = ", ".join(x.strip() for x in feats.split(",")[:3])
        subj_full = (subject + ", " + feats).strip(", ") if feats else subject
        p1_bits = [
            "cinematic film still", framing, look, subj_full, place_phrase, core_desc,
            env_short, "35mm lens, shallow depth of field, subtle film grain, 16:9",
            "natural daylight matching scene, soft contact shadow",
        ]
        neg_use = neg
        ch_neg = str(ch.get("negative_extra") or "").strip(" ,")
        if ch_neg:
            neg_use = neg + ", " + ch_neg
        prompt1 = ", ".join(x for x in p1_bits if x and str(x).strip())
        if len(prompt1.split()) > 96:
            prompt1 = " ".join(prompt1.split()[:96]).rstrip(", ")
        log(f"  shot {idx:02d} [{tag}] {name} prompt1({len(prompt1.split())}w): {prompt1}")
        seed = int(seed_base + ci * 101 + (int(ce.get("seed_offset") or 0)))
        if n_entries == 1 and not ce.get("inpaint"):
            mask_u8 = np.full((H, W), 255, np.uint8)
        else:
            mask_u8 = _rect_mask(W, H, reg, 26)
        wt1 = max(0.44, min(0.50, float(ch.get("faceid_weight", 0.70)) * 0.68))
        ref_emb = None
        try:
            _rimg = _img2np(Image.open(ref).convert("RGB"))
            _rfs = _ccast.faces_of(_rimg[:, :, ::-1].copy())
            if _rfs:
                ref_emb = _rfs[0]["emb"]
        except Exception:
            ref_emb = None
        t0 = time.time()
        best = None
        for kseed in (seed, seed + 37, seed + 73):
            raw_c = sdxl_faceid_inpaint(
                cc, ep_dir, canvas, mask_u8, ref, prompt1, neg_use, seed=kseed,
                steps=30, cfg=5.5, weight=wt1, wf2=0.9,
                tag=f"{tag}_c{ci}_raw{kseed % 1000}", use_faceid=True)
            sc, f, sim_v = _candidate_score(raw_c, ss, facing, ref_emb, _ccast)
            if best is None or sc > best[0]:
                best = (sc, raw_c, f, kseed, sim_v)
            # 至少两张候选；若身份/朝向还不够好再补一张
            if kseed == seed + 37 and best[4] >= 0.47 and best[2] is not None and abs(float(best[2].get("yaw", 0.0))) >= 0.05:
                break
        sc_best, raw, f_info, used_seed, sim_best = best
        t_gen = time.time() - t0
        gens_dir = ep_dir / "out" / "gens"
        gens_dir.mkdir(parents=True, exist_ok=True)
        raw_p = gens_dir / f"{tag}_c{ci}_raw.png"
        _np2img(raw).save(raw_p)
        matte = birefnet_matte(cc, ep_dir, str(raw_p), f"{tag}_c{ci}")
        if f_info is not None:
            m_bin = (matte > 0.4).astype(np.uint8)
            nlab, labels, _st, _ce = cv2.connectedComponentsWithStats(m_bin, 8)
            if nlab > 1:
                fx1, fy1, fx2, fy2 = [float(v) for v in f_info["box"]]
                face_mask = np.zeros_like(m_bin)
                cv2.rectangle(face_mask, (int(fx1), int(fy1)), (int(fx2), int(fy2)), 1, -1)
                best_lab, best_cnt = 0, -1
                for lab in range(1, nlab):
                    cnt = int(((labels == lab).astype(np.uint8) * face_mask).sum())
                    if cnt > best_cnt:
                        best_cnt, best_lab = cnt, lab
                if best_lab > 0:
                    keep = (labels == best_lab).astype(np.uint8)
                    keep = cv2.dilate(keep, np.ones((9, 9), np.uint8))
                    matte = matte * keep
        k = max(5, int(min(W, H) * 0.02)) | 1
        reg_keep = cv2.dilate((mask_u8 > 16).astype(np.uint8), np.ones((k, k), np.uint8))
        matte = matte * reg_keep
        a = cv2.GaussianBlur(matte.astype(np.float32), (0, 0), 1.0)
        a = np.clip((a - 0.10) / 0.85, 0.0, 1.0)
        # 按对白轴线把人物平移到左/右三分之一
        ys, xs = np.where(a > 0.1)
        if len(xs):
            cx_now = (xs.min() + xs.max()) / 2.0 / W
            target_cx = {"left": 0.33, "right": 0.67}.get(place, 0.5)
            dx = (target_cx - cx_now) * W
            bw_px = xs.max() - xs.min()
            margin = 0.01 * W
            min_cx = margin + bw_px / 2.0
            max_cx = W - margin - bw_px / 2.0
            dx = max(min_cx - (xs.min() + xs.max()) / 2.0, min(max_cx - (xs.min() + xs.max()) / 2.0, dx))
            if abs(dx) > 2:
                M = np.float32([[1, 0, dx], [0, 1, 0]])
                raw = cv2.warpAffine(raw, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
                a = cv2.warpAffine(a, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
                a = np.clip(a, 0.0, 1.0)
        canvas = np.clip(canvas.astype(np.float32) * (1.0 - a[..., None]) +
                         raw.astype(np.float32) * a[..., None], 0, 255).astype(np.uint8)
        union_a = np.maximum(union_a, a)
        ys, xs = np.where(a > 0.1)
        if len(xs):
            pb = [round(float(xs.min()) / W, 4), round(float(ys.min()) / H, 4),
                  round(float(xs.max()) / W, 4), round(float(ys.max()) / H, 4)]
        else:
            pb = [float(x) for x in reg]
        meta_entries.append({"char": name, "bbox": [float(x) for x in bbox], "shape": shape,
                             "inpaint": [float(x) for x in reg],
                             "crop": [float(x) for x in crop], "plate": shot.get("plate"),
                             "placed_bbox": pb, "seed": used_seed, "cand_score": round(float(sc_best), 3)})
        gens_rel.append(str(raw_p.relative_to(ep_dir)).replace("\\", "/"))
        done.append({"ce": ce, "name": name, "ch": ch, "ref": ref, "desc": desc,
                     "pose": pose, "expr": expr, "gaze": look, "desc_clean": desc_clean,
                     "seed": used_seed, "placed": pb, "ss": ss, "reg": reg,
                     "facing": facing, "place": place})
        log(f"  shot {idx:02d} [{tag}] {name} ({ss}) inpaint {t_gen:.1f}s (seed {used_seed}, sim {sim_best:.2f}, score {sc_best:.2f}) + matte {time.time()-t0-t_gen:.1f}s")
    img = _np2img(canvas)
    if img.size != (OUT_W, OUT_H):
        img = img.resize((OUT_W, OUT_H), Image.LANCZOS)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)
    meta = {"crop": [float(x) for x in crop], "compose": meta_entries,
            "gens": gens_rel, "file": out_path.name, "plate": shot.get("plate")}
    if (union_a > 0).any():
        masks_dir = ep_dir / "out" / "masks"
        masks_dir.mkdir(parents=True, exist_ok=True)
        mf = masks_dir / f"{out_path.stem}-mask.png"
        ma = Image.fromarray((np.clip(union_a, 0, 1) * 255).astype(np.uint8), "L").resize((OUT_W, OUT_H), Image.LANCZOS)
        ma.save(mf)
        meta["mask_file"] = str(mf.relative_to(ep_dir)).replace("\\", "/")
    return meta


def zoom_still(ep_dir, still_path, crop, end_crop, out_path, meta_still, end_entries):
    """推/拉镜末帧：直接从首帧关键帧按 end_crop 相对 crop 做几何裁切放大，
    人物/服装/光线/背景与首帧逐像素同源，FLF 不会漂移。"""
    img = Image.open(still_path).convert("RGB")
    w, h = img.size
    cx0, cy0, cx1, cy1 = [float(v) for v in crop]
    ex0, ey0, ex1, ey1 = [float(v) for v in end_crop]
    rx0 = (ex0 - cx0) / max(1e-6, (cx1 - cx0))
    rx1 = (ex1 - cx0) / max(1e-6, (cx1 - cx0))
    ry0 = (ey0 - cy0) / max(1e-6, (cy1 - cy0))
    ry1 = (ey1 - cy0) / max(1e-6, (cy1 - cy0))
    if not (-0.02 <= rx0 < rx1 <= 1.02 and -0.02 <= ry0 < ry1 <= 1.02):
        return None
    rx0, ry0 = max(0.0, rx0), max(0.0, ry0)
    rx1, ry1 = min(1.0, rx1), min(1.0, ry1)
    box = (int(round(rx0 * w)), int(round(ry0 * h)), int(round(rx1 * w)), int(round(ry1 * h)))
    if box[2] - box[0] < 16 or box[3] - box[1] < 16:
        return None
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.crop(box).resize((w, h), Image.LANCZOS).save(out_path)
    meta = dict(meta_still)
    mf = meta_still.get("mask_file")
    if mf and (ep_dir / mf).is_file():
        mm = Image.open(ep_dir / mf).convert("L")
        if mm.size != (w, h):
            mm = mm.resize((w, h), Image.LANCZOS)
        end_mf = ep_dir / "out" / "masks" / f"{out_path.stem}-mask.png"
        end_mf.parent.mkdir(parents=True, exist_ok=True)
        mm.crop(box).resize((w, h), Image.LANCZOS).save(end_mf)
        meta["mask_file"] = str(end_mf.relative_to(ep_dir)).replace("\\", "/")
    meta["crop"] = [float(x) for x in end_crop]
    meta["compose"] = list(end_entries or [])
    meta["file"] = out_path.name
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ep_dir")
    ap.add_argument("--only", default="", help="逗号分隔全局镜号 1,3")
    ap.add_argument("--scenes", default="", help="只出这些场次，如 S1,S2")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--plates-only", action="store_true")
    ap.add_argument("--skip-existing", action="store_true")
    ap.add_argument("--hero", type=int, default=0, help="只出一张 hero 关键帧（遵守先试一镜）")
    a = ap.parse_args()
    ep_dir = Path(a.ep_dir).resolve()
    if ep_dir.is_file():
        ep_dir = ep_dir.parent
    data = json.loads((ep_dir / "shots.json").read_text(encoding="utf-8-sig"))
    series = load_series(ep_dir)
    if not str(data.get("format") or "").startswith("cinema"):
        raise SystemExit("[err] 不是 cinema-v2 shots.json（先跑 cinema_prep.py --compile）")
    scenes_by_id = {str(s.get("id") or f"S{i}"): s for i, s in enumerate(data.get("scenes") or [], 1)}
    only = {int(x) for x in a.only.split(",") if x.strip().isdigit()}
    want_scenes = {x.strip() for x in a.scenes.split(",") if x.strip()}
    if a.hero:
        only = {a.hero}

    cc = ComfyClient()
    if not cc.is_up():
        raise SystemExit("[err] ComfyUI 未启动（127.0.0.1:8188）；请用 short_drama.py --stage stills "
                         "或手动启动 ComfyUI --disable-dynamic-vram")

    stills_dir = ep_dir / "stills"
    stills_dir.mkdir(parents=True, exist_ok=True)
    ensure_link(ROOT / "public" / "images" / ep_dir.name, stills_dir)

    # 只有显式 --plates-only --force 才重出 plate；普通 --force 只重出关键帧，避免同场背景被换
    plates = gen_plates(ep_dir, data, series, cc,
                        force=(a.force and a.plates_only and not a.hero),
                        plates_only_scenes=want_scenes or None)
    if a.plates_only:
        log("plates-only 完成")
        return

    meta_p = ep_dir / "out" / "keyframe_meta.json"
    meta = {}
    if meta_p.exists():
        try:
            meta = json.loads(meta_p.read_text(encoding="utf-8-sig"))
        except Exception:
            meta = {}
    shots = data.get("shots") or []
    for idx, shot in enumerate(shots, 1):
        if only and idx not in only:
            continue
        sid = shot.get("scene_id") or ""
        if want_scenes and sid not in want_scenes:
            continue
        sc = dict(shot)
        sc["_scene_set"] = (scenes_by_id.get(sid) or {}).get("set") or {}
        plate_key = (sid, shot.get("plate") or "A")
        plate_fp = plates.get(plate_key) or (ep_dir / "plates" / f"{slug(sid)}_{shot.get('plate') or 'A'}.png")
        if not Path(plate_fp).exists():
            raise SystemExit(f"[err] 找不到 plate: {plate_fp}")
        plate_img = Image.open(plate_fp).convert("RGB")
        seed_base = int(shot.get("still_seed") or (710000 + idx * 97 + int(((series.get('locations') or {}).get(shot.get('scene') or '') or {}).get('seed') or 0) % 1000))
        outp = stills_dir / f"scene-{idx:02d}.png"
        if a.skip_existing and outp.exists() and not a.force:
            log(f"shot {idx:02d} 已存在，跳过")
            continue
        if not (outp.exists() and not a.force):
            entries = shot.get("compose_entries") or shot.get("compose") or []
            log(f"shot {idx:02d} {shot.get('id')} [{shot.get('shot_size')}] plate={plate_key} -> {outp.name}")
            m = compose_shot(ep_dir, series, cc, plate_img, sc, entries, shot.get("crop") or [0, 0, 1, 1],
                             idx, seed_base, a.force, f"k{idx:02d}", outp, "still")
            meta.setdefault(f"scene-{idx:02d}", {})["still"] = m
        else:
            log(f"shot {idx:02d} 已存在，跳过（--force 重出）")
        # 末帧（首尾帧 FLF）：默认与首帧同机位（固定镜头），有 end_crop 则推/拉镜
        crop0 = shot.get("crop") or [0, 0, 1, 1]
        entries0 = shot.get("compose_entries") or shot.get("compose") or []
        if shot.get("end_src") or shot.get("end_compose") or shot.get("end_crop"):
            ep_out = stills_dir / f"scene-{idx:02d}-end.png"
            end_crop = shot.get("end_crop") or crop0
            end_entries = shot.get("end_compose") or entries0
            sm = (meta.get(f"scene-{idx:02d}") or {}).get("still") or {}
            same = ([round(float(x), 4) for x in end_crop] == [round(float(x), 4) for x in crop0]
                    and json.dumps(end_entries, sort_keys=True, ensure_ascii=False)
                    == json.dumps(entries0, sort_keys=True, ensure_ascii=False))
            if same and outp.exists():
                # 固定机位：末帧=首帧，直接复制（FLF 首尾同帧锁死构图与背景）
                if a.force or not ep_out.exists():
                    shutil.copyfile(outp, ep_out)
                    m2 = dict(sm)
                    mf = sm.get("mask_file")
                    if mf and (ep_dir / mf).is_file():
                        end_mf = ep_dir / "out" / "masks" / f"scene-{idx:02d}-end-mask.png"
                        shutil.copyfile(ep_dir / mf, end_mf)
                        m2["mask_file"] = str(end_mf.relative_to(ep_dir)).replace("\\", "/")
                    m2["file"] = ep_out.name
                    meta.setdefault(f"scene-{idx:02d}", {})["end"] = m2
                    log(f"shot {idx:02d} END 固定机位 = 首帧（复制）")
            elif not (ep_out.exists() and not a.force):
                log(f"shot {idx:02d} END [{shot.get('shot_size')}] crop={end_crop} -> {ep_out.name}")
                # 推/拉镜末帧优先用首帧关键帧几何裁切放大：人物/场景完全同源，FLF 零漂移
                m2 = None
                if outp.exists():
                    chars0 = [e if isinstance(e, str) else e.get("char") for e in entries0]
                    chars1 = [e if isinstance(e, str) else e.get("char") for e in end_entries]
                    if chars0 == chars1:
                        m2 = zoom_still(ep_dir, outp, crop0, end_crop, ep_out, sm, end_entries)
                        if m2:
                            log(f"shot {idx:02d} END 由首帧几何缩放生成（{m2['crop']}）")
                if m2 is None:
                    m2 = compose_shot(ep_dir, series, cc, plate_img, sc, end_entries, end_crop,
                                      idx, seed_base + 5000, a.force, f"e{idx:02d}", ep_out, "end")
                meta.setdefault(f"scene-{idx:02d}", {})["end"] = m2
        else:
            meta.setdefault(f"scene-{idx:02d}", {}).pop("end", None)
    meta_p.parent.mkdir(parents=True, exist_ok=True)
    meta_p.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"完成：plates {len(plates)} 张，关键帧写入 {stills_dir}，meta -> {meta_p}")


if __name__ == "__main__":
    main()
