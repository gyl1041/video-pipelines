#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""P5 量化指标：CLIP 图像相似度（复用 ComfyUI CLIP-ViT-H 权重）、insightface 人脸余弦、曝光/音频探测。"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import drama_comfy as dc  # noqa: E402  (会加载 .env)

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
COMFY_ROOT = os.environ.get("COMFY_DIR") or os.environ.get("COMFY_ROOT") or "/mnt/workspace/ComfyUI/ComfyUI"
CLIP_CKPT = Path(os.environ.get("AV_MODELS", "/mnt/workspace/models")) / "comfyui" / "clip_vision" / "CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors"

_clip_model = None


def _load_clip():
    global _clip_model
    if _clip_model is None:
        if COMFY_ROOT not in sys.path:
            sys.path.insert(0, COMFY_ROOT)
        import comfy.clip_vision as cv  # noqa: E402
        ckpt = CLIP_CKPT
        if not ckpt.is_file():
            ckpt = Path(COMFY_ROOT) / "models" / "clip_vision" / "CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors"
        if not ckpt.is_file():
            raise RuntimeError(f"CLIP-ViT-H weights not found: {CLIP_CKPT}")
        _clip_model = cv.load(str(ckpt))
    return _clip_model


def clip_embed_paths(paths):
    """返回 {path: normalized embedding np.ndarray}。"""
    import torch
    from PIL import Image
    m = _load_clip()
    out = {}
    for p in paths:
        p = str(p)
        im = Image.open(p).convert("RGB")
        arr = np.asarray(im, dtype=np.float32) / 255.0
        t = torch.from_numpy(arr)[None, ...]  # NHWC
        with torch.no_grad():
            o = m.encode_image(t, crop=True)
            emb = o["image_embeds"].float().cpu().numpy().reshape(-1)
        n = float(np.linalg.norm(emb)) or 1.0
        out[p] = emb / n
    return out


def clip_sim_pair(a_path, b_path):
    e = clip_embed_paths([a_path, b_path])
    return float(np.dot(e[str(a_path)], e[str(b_path)]))


def face_embeds(path):
    """返回 insightface 检测结果列表（按面积降序，含 normed_embedding / yaw / frontal）。"""
    if str(Path(__file__).resolve().parent) not in sys.path:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
    import check_cast as cc  # noqa: E402
    import cv2
    im = cv2.imread(str(path)) if not isinstance(path, np.ndarray) else path
    if im is None:
        return []
    return cc.faces_of(im)


def face_cos(emb_a, emb_b):
    return float(np.dot(emb_a, emb_b))


def yavg_of_video(path, start=None, duration=None):
    """ffmpeg signalstats 抽 YAVG；单帧用 start。"""
    cmd = ["ffmpeg", "-hide_banner", "-nostats"]
    if start is not None:
        cmd += ["-ss", str(start)]
    if duration is not None:
        cmd += ["-t", str(duration)]
    cmd += ["-i", str(path), "-vf", "signalstats,metadata=print:file=-", "-an", "-f", "null", "-"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    vals = []
    for line in r.stdout.splitlines():
        m = re.search(r"lavfi\.signalstats\.YAVG=([0-9.]+)", line)
        if m:
            vals.append(float(m.group(1)))
    if not vals:
        # 部分 ffmpeg 版本 metadata 输出在 stderr
        for line in r.stderr.splitlines():
            m = re.search(r"lavfi\.signalstats\.YAVG=([0-9.]+)", line)
            if m:
                vals.append(float(m.group(1)))
    return vals


def video_yavg_mean(path):
    vals = yavg_of_video(path)
    return float(np.mean(vals)) if vals else None


def loudness_lufs(path):
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
           "-af", "ebur128=peak=true", "-f", "null", "-"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    txt = (r.stderr or "") + (r.stdout or "")
    vals = re.findall(r"I:\s*(-?[0-9.]+)\s*LUFS", txt)
    if not vals:
        return None
    return float(vals[-1])


def image_size(path):
    from PIL import Image
    with Image.open(path) as im:
        return im.size


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "clip":
        print(clip_sim_pair(sys.argv[2], sys.argv[3]))
    elif len(sys.argv) >= 2 and sys.argv[1] == "lufs":
        print(loudness_lufs(sys.argv[2]))
    elif len(sys.argv) >= 2 and sys.argv[1] == "faces":
        for f in face_embeds(sys.argv[2]):
            print(f["frontal"], round(f["yaw"], 3), tuple(round(x) for x in f["box"]), f["emb"][:3])
    else:
        print("usage: drama_metrics.py clip A B | lufs VIDEO | faces IMG")
