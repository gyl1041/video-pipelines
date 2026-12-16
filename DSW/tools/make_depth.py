#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Monocular depth map (Depth-Anything-V2-Small ONNX, CPU) → grayscale PNG for ControlNet-depth.

用法: python tools/make_depth.py <img> <out.png>
"""
import argparse
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image

DEFAULT_MODEL = os.environ.get("DEPTH_ONNX", "/mnt/workspace/models/depth/dav2_small/model_fp16.onnx")
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)
SIZE = 518


def depth_map(img_path, out_path, model_path=None):
    import onnxruntime as ort
    model_path = model_path or DEFAULT_MODEL
    im = Image.open(img_path).convert("RGB")
    w, h = im.size
    # keep aspect ratio, resize shorter side to 518, pad to multiple of 14 (max 518+)
    scale = SIZE / min(w, h)
    nw, nh = int(round(w * scale / 14)) * 14, int(round(h * scale / 14)) * 14
    r = im.resize((nw, nh), Image.BICUBIC)
    # center crop / pad to 518x518-like multiple? use resize to (518, 518) directly (simple, as community)
    r = im.resize((SIZE, SIZE), Image.BICUBIC)
    arr = (np.asarray(r, dtype=np.float32) / 255.0 - MEAN) / STD
    x = arr.transpose(2, 0, 1)[None].astype(np.float32)
    so = ort.SessionOptions()
    so.intra_op_num_threads = min(4, os.cpu_count() or 2)
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
    sess = ort.InferenceSession(model_path, so, providers=["CPUExecutionProvider"])
    inp = sess.get_inputs()[0].name
    out = sess.run(None, {inp: x})[0]
    d = np.asarray(out, dtype=np.float32).squeeze()
    d = (d - d.min()) / max(1e-6, (d.max() - d.min()))
    # crop letterbox: because we resized (not padded), just resize back directly
    dimg = Image.fromarray((d * 255).astype(np.uint8), mode="L").resize((w, h), Image.BICUBIC)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    dimg.save(out_path)
    return out_path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("out")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    a = ap.parse_args()
    print(depth_map(a.image, a.out, a.model))


if __name__ == "__main__":
    main()
