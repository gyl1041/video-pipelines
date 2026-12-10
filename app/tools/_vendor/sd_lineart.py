#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SD 背景生成：2.5D 出图 -> 压成米黄纸淡墨底（不做 ip2p，避免结构与线条被打坏）。

定位：只给"环境/山水/器物/人物"类画面提供底图；卦象与图表一律程序化绘制，绝不交给 SD。

用法：
  py sd_lineart.py --spec sd-spec.json --outdir images/_sdline [--only 07,20]
  py sd_lineart.py --test 07
  py sd_lineart.py --spec ... --keep      # 跑完不关闭 SD

spec 格式：
  {"07": {"prompt": "misty mountains ...", "floor": 0.72, "seed": -1}}
"""
from __future__ import annotations

import argparse, base64, io, json, os, subprocess, sys, time, urllib.request
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

import paths as _paths
SD_HOME = _paths.SD_HOME
SD_PY = _paths.SD_PY
SD_HOST = _paths.SD_HOST
MODEL_25D = "黑暗寿司 2.5D 大颗寿司2.5D - v4.0_V4.0.safetensors"

# ---- ComfyUI backend（默认，2026-12-10 起）----
COMFY_ROOT = _paths.COMFY_ROOT
COMFY_PY = str(_paths.COMFY_PY)
COMFY_URL = _paths.COMFY_URL
BACKEND = "comfy"          # "comfy" | "a1111"
FLUX_UNET = "flux1-dev-fp8.safetensors"

# 风格 -> 模型（ComfyUI 按文件名精确/模糊匹配；尽量选 2.1~2.4GB 的小模型；大模型只在必须写实时用）
STYLE_MODEL = {
    "2.5d":     MODEL_25D,                                            # 2.4GB 山水/静物
    "ink":      MODEL_25D,                                            # 水墨感
    "gufeng":   "niji-v5-古风_v1.safetensors",                        # 2.18GB 古风器物/书籍
    "realistic":"majicMIX realistic 麦橘写实_v7.safetensors",         # 2.13GB 写实
    "anime":    "animagine-xl-3.1.safetensors",                       # SDXL 动漫/2.5D（高质量）
    "flux":     FLUX_UNET,                                            # Flux.1-dev fp8（最高质量，慢）
}
PAPER = (245, 235, 215)

NEG = ("text, words, letters, chinese characters, watermark, signature, seal, stamp, logo, "
       "frame, border, colorful, photo, 3d render, blurry, lowres, extra limbs, deformed")


def log(*a):
    print(*a, flush=True)


def _post(url, obj, timeout=600):
    req = urllib.request.Request(url, data=json.dumps(obj).encode(),
                                 headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=timeout))


def _get(url, timeout=10):
    return json.load(urllib.request.urlopen(url, timeout=timeout))


def ensure_sd(keep=False):
    """启动 SD WebUI（如未运行）。返回 (pid, started_by_us)。"""
    try:
        _get(SD_HOST + "/sdapi/v1/options", timeout=3)
        log("[sd] 复用已运行的 SD WebUI")
        return None, False
    except Exception:
        pass
    log("[sd] 启动 SD WebUI ...")
    env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    p = subprocess.Popen([str(SD_PY), "launch.py", "--api", "--listen", "--port", "7860",
                          "--skip-python-version-check", "--skip-install"],
                         cwd=str(SD_HOME), env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(180):
        time.sleep(2)
        try:
            _get(SD_HOST + "/sdapi/v1/options", timeout=3)
            log("[sd] 就绪")
            return p.pid, True
        except Exception:
            continue
    try:
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass
    raise SystemExit("[err] SD WebUI 启动超时")


def stop_sd(pid):
    if not pid:
        return
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    log(f"[sd] 已关闭 PID {pid}")


def set_model(title=MODEL_25D):
    models = _get(SD_HOST + "/sdapi/v1/sd-models", timeout=30)
    key = title.split(".")[0]
    match = next((m["title"] for m in models if key in m["title"]), None)
    if not match:
        raise SystemExit(f"[err] 找不到模型 {title}")
    _post(SD_HOST + "/sdapi/v1/options", {"sd_model_checkpoint": match}, timeout=300)
    log(f"[sd] 模型: {match}")


def b64_to_img(s):
    return Image.open(io.BytesIO(base64.b64decode(s.split(",", 1)[-1]))).convert("RGB")


# ---------------------------------------------------------------- ComfyUI 引擎
def _comfy():
    """延迟导入 comfy_client（放在 E:\\ComfyUI）。"""
    _vendor = os.path.dirname(os.path.abspath(__file__))
    if _vendor not in sys.path:
        sys.path.insert(0, _vendor)
    from comfy_client import ComfyClient
    return ComfyClient(COMFY_URL)


def _comfy_up(c, timeout=3):
    try:
        return c.is_up(timeout=timeout)
    except Exception:
        return False


def ensure_comfy(keep=False):
    """启动 ComfyUI（如未运行）。返回 (pid, started_by_us)，便于跑完回收显存。"""
    c = _comfy()
    if _comfy_up(c):
        log("[comfy] 复用已运行的 ComfyUI")
        return None, False
    log("[comfy] 启动 ComfyUI ...")
    out = open(COMFY_ROOT.parent / "comfy-server.log", "ab")
    p = subprocess.Popen([COMFY_PY, "main.py", "--listen", "127.0.0.1", "--port", "8188"],
                         cwd=str(COMFY_ROOT), stdout=out, stderr=subprocess.STDOUT,
                         env={**os.environ, "PYTHONIOENCODING": "utf-8"},
                         creationflags=0x00000008)  # DETACHED_PROCESS
    for _ in range(120):
        time.sleep(2)
        if _comfy_up(c):
            log("[comfy] 就绪")
            return p.pid, True
    try:
        subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass
    raise SystemExit("[err] ComfyUI 启动超时（见 E:\\ComfyUI\\comfy-server.log）")


def stop_comfy(pid):
    if not pid:
        return
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    log(f"[comfy] 已关闭 PID {pid}")


def comfy_txt2img(prompt, model=None, seed=-1, w=832, h=480, steps=28, cfg=6.0, neg=NEG):
    """经 ComfyUI 出图，返回 PIL Image。model 为 checkpoint 文件名；FLUX_UNET 走 Flux 工作流。"""
    c = _comfy()
    if model and os.path.basename(model) == FLUX_UNET:
        p = c.flux_txt2img(prompt, neg=neg, width=w, height=h, steps=steps,
                           seed=seed, out_prefix="wb/flux")
    else:
        ckpt = c.find_checkpoint(model or MODEL_25D)
        p = c.txt2img(prompt, neg=neg, width=w, height=h, steps=steps, cfg=cfg,
                      ckpt=ckpt, seed=seed, sampler="dpmpp_2m", scheduler="karras",
                      out_prefix="wb/sd")
    if not p or not os.path.exists(p):
        raise RuntimeError(f"ComfyUI 没有返回图片: {p}")
    return Image.open(p).convert("RGB")


def set_ckpt_comfy(model):
    c = _comfy()
    if model and os.path.basename(model) == FLUX_UNET:
        log(f"[comfy] 模型: Flux.1-dev (fp8)")
    else:
        log(f"[comfy] 模型: {c.find_checkpoint(model or MODEL_25D)}")


def txt2img(prompt, seed=-1, w=832, h=480, steps=28, model=None, cfg=6.0, neg=NEG):
    """统一出图入口：按 BACKEND 走 ComfyUI 或 A1111。"""
    if BACKEND == "comfy":
        if model and os.path.basename(model) == FLUX_UNET:
            # Flux 重分辨率：长边 1024，保持 16 的倍数
            scale = 1024.0 / max(w, h)
            w = max(384, int(round(w * scale / 16)) * 16)
            h = max(384, int(round(h * scale / 16)) * 16)
            steps = steps if steps >= 20 else 20
        return comfy_txt2img(prompt, model=model, seed=seed, w=w, h=h,
                             steps=steps, cfg=cfg, neg=neg)
    r = _post(SD_HOST + "/sdapi/v1/txt2img", {
        "prompt": prompt, "negative_prompt": neg, "steps": steps, "cfg_scale": cfg,
        "sampler_name": "DPM++ 2M Karras", "width": w, "height": h, "seed": seed,
        "batch_size": 1, "restore_faces": False,
    }, timeout=900)
    return b64_to_img(r["images"][0])


def to_paper_tone(img, size=(1600, 900), floor=0.72, blur=1.0):
    """把 SD 图压成米黄纸上的淡墨底（保留构图，去掉照片感与彩度）。"""
    im = img.convert("RGB").resize(size, Image.LANCZOS)
    g = np.array(im.convert("L").filter(ImageFilter.GaussianBlur(blur))).astype(np.float32) / 255.0
    f = floor + (1 - floor) * g
    out = np.array(PAPER, dtype=np.float32)[None, None, :] * f[..., None]
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))


def add_paper_grain(img, amp=3.5, seed=7):
    """给 SD 底图叠一层和程序化图一致的纸纹，保证整片风格统一。"""
    rng = np.random.default_rng(seed)
    arr = np.array(img).astype(np.float32)
    noise = rng.normal(0, amp, arr.shape[:2])[..., None]
    return Image.fromarray(np.clip(arr + noise, 0, 255).astype(np.uint8))


def compose_panel(raw_img_path, out_png, slot=(520, 130, 1000, 640), floor=0.70, crop=0.09, frame=True):
    """把 SD 原图做成"画片"：裁掉自带边框 -> 压纸色 -> 纸纹 -> 装裱细框 -> 贴到米黄纸。"""
    im = Image.open(raw_img_path).convert("RGB")
    w, h = im.size
    c = int(min(w, h) * crop)
    im = im.crop((c, c, w - c, h - c))
    x, y, pw, ph = slot
    im = im.resize((pw, ph), Image.LANCZOS)
    g = np.array(im.convert("L").filter(ImageFilter.GaussianBlur(1.0))).astype(np.float32) / 255
    tone = np.array(PAPER, np.float32)[None, None, :] * (floor + (1 - floor) * g)[..., None]
    tone = np.array(np.clip(tone, 0, 255), dtype=np.float32)
    rng = np.random.default_rng(7)
    tone = np.clip(tone + rng.normal(0, 3.0, tone.shape), 0, 255).astype(np.uint8)
    tone = Image.fromarray(tone)

    canvas = Image.new("RGB", (1600, 900), PAPER)
    mask = Image.new("L", tone.size, 0)
    ImageDraw.Draw(mask).rectangle([0, 0, tone.size[0], tone.size[1]], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(30))
    canvas.paste(tone, (x, y), mask)
    if frame:
        d = ImageDraw.Draw(canvas)
        d.rounded_rectangle([x - 14, y - 14, x + pw + 14, y + ph + 14], radius=6,
                            outline=(120, 116, 110), width=2)
        d.rounded_rectangle([x - 6, y - 6, x + pw + 6, y + ph + 6], radius=4,
                            outline=(168, 162, 152), width=1)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png)
    return out_png


def generate_one(prompt, out_png, seed=-1, floor=0.72, model=None, style=None):
    base = txt2img(prompt, seed=seed, model=model)
    final = add_paper_grain(to_paper_tone(base, floor=floor))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    final.save(out_png)
    raw = out_png.with_name(out_png.stem + "-raw.jpg")
    base.save(raw, quality=88)
    # 约定：SD 图统一做成画片，draw 脚本从 images/_sdbase 取用
    compose_panel(raw, out_png.parent.parent / "_sdbase" / out_png.name, floor=floor)
    return out_png


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec")
    ap.add_argument("--outdir", default=r"E:\whiteboard\projects\yijing3\images\_sdline")
    ap.add_argument("--only")
    ap.add_argument("--test")
    ap.add_argument("--floor", type=float, default=0.72, help="纸底保留度：越大越淡")
    ap.add_argument("--style", default="2.5d", help="默认风格: " + "/".join(STYLE_MODEL))
    ap.add_argument("--backend", default="comfy", choices=["comfy", "a1111"],
                    help="出图引擎：comfy(默认) 或 a1111")
    ap.add_argument("--steps", type=int, default=28)
    ap.add_argument("--keep", action="store_true", help="跑完不关闭后端")
    args = ap.parse_args()

    global BACKEND
    BACKEND = args.backend
    if BACKEND == "comfy":
        pid, _ = ensure_comfy()
        setter = set_ckpt_comfy
    else:
        pid, _ = ensure_sd()
        setter = set_model
    try:
        if args.test:
            p = args.test.zfill(2)
            prompt = ("misty mountains, traditional Chinese ink painting, soft mist layers, "
                      "distant peaks, empty sky")
            model = STYLE_MODEL.get(args.style)
            setter(model)
            out = generate_one(prompt, Path(args.outdir) / f"scene-{p}.png",
                               floor=args.floor, model=model)
            log(f"OUT={out}")
            return
        spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
        only = set(x.strip().zfill(2) for x in args.only.split(",")) if args.only else None
        jobs = []
        for key, cfg in spec.items():
            k = key.strip().zfill(2)
            if only and k not in only:
                continue
            style = cfg.get("style", args.style)
            model = STYLE_MODEL.get(style)
            if not model:
                raise SystemExit(f"[err] 未知风格 {style}，可选: {', '.join(STYLE_MODEL)}")
            jobs.append((k, cfg, style, model))
        # 同一模型的任务连在一起，避免反复换模型
        jobs.sort(key=lambda x: x[3])
        current = None
        for k, cfg, style, model in jobs:
            if model != current:
                setter(model)
                current = model
            t0 = time.time()
            out = generate_one(cfg["prompt"], Path(args.outdir) / f"scene-{k}.png",
                               seed=cfg.get("seed", -1), floor=cfg.get("floor", args.floor),
                               model=model, style=style)
            log(f"[sd] scene-{k} style={style} {time.time()-t0:.1f}s -> {out.name}")
    finally:
        if not args.keep:
            if BACKEND == "comfy":
                stop_comfy(pid)
            else:
                stop_sd(pid)


if __name__ == "__main__":
    main()
