#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""GFPGAN 快速修脸（零 facexlib 下载版）：
用 insightface SCRFD(det_10g, 已内置) 检测人脸 + 5 点仿射对齐 512 -> GFPGANv1.4 修复 -> 逆变换贴回。
比 SDXL FaceDetailer 快 10-30 倍；修复 MuseTalk 256 贴嘴导致的嘴/脸模糊，不动身份。
运行: E:\\sd-webui-aki-v4.10\\python\\python.exe face_gfpgan.py <clip.mp4> [out.mp4]
"""
import os, sys, shutil, subprocess, tempfile, time, json, argparse
from pathlib import Path
import numpy as np
import cv2, torch
import insightface
from insightface.app import FaceAnalysis
# basicsr 1.4.2 仍按旧路径导入 torchvision.transforms.functional_tensor（新版 torchvision 已移除）
import torchvision.transforms.functional as _tv_functional
sys.modules.setdefault("torchvision.transforms.functional_tensor", _tv_functional)
from gfpgan import GFPGANer

PUBLIC = (Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)) / "public"
FFMPEG = os.environ.get("FFMPEG") or "ffmpeg"
FFPROBE = os.environ.get("FFPROBE") or "ffprobe"
MODEL = os.environ.get("GFPGAN_MODEL", os.environ.get("GFPGAN_PATH", "/opt/models/GFPGAN/GFPGANv1.4.pth"))

# arcface 5 点参考 (112x112 空间)
ARC = np.array([
    [38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366],
    [41.5493, 92.3655], [70.7299, 92.2041]], dtype=np.float32)

SIZE = 512
SRC = ARC * (SIZE / 112.0)


def probe(path, entries):
    out = subprocess.check_output([FFPROBE, "-v", "error", "-select_streams", "v:0",
                                   "-show_entries", "stream=" + entries,
                                   "-of", "default=nw=1:nk=1", str(path)], text=True)
    return out.strip().splitlines()


def build_restorer(dev):
    # 用 insightface 检测，跳过 facexlib retinaface/parsenet（权重下载慢/易损坏，clean 架构用不到）
    import facexlib.utils.face_restoration_helper as frh
    frh.init_detection_model = lambda *a, **k: None
    frh.init_parsing_model = lambda *a, **k: None
    return GFPGANer(model_path=MODEL, upscale=1, arch="clean",
                    channel_multiplier=2, bg_upsampler=None, device=dev)


def build_detector(dev):
    app = FaceAnalysis(name="buffalo_l", providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
    app.prepare(ctx_id=0 if dev.type == "cuda" else -1, det_size=(640, 640))
    return app


def restore_frame(det, rest, img, blend=0.65):
    """img: BGR; 返回修复后的 BGR 帧（无脸则原样返回）。blend=修复脸融合权重，低一点保留皮肤纹理。"""
    h, w = img.shape[:2]
    faces = det.get(img)
    if not faces:
        return img
    aligned, Ms = [], []
    for f in faces:
        kps = np.asarray(f.kps, dtype=np.float32)  # 5x2
        if kps.shape[0] != 5:
            continue
        M, inliers = cv2.estimateAffinePartial2D(kps, SRC, method=cv2.LMEDS)
        if M is None:
            continue
        aligned.append(cv2.warpAffine(img, M, (SIZE, SIZE), borderMode=cv2.BORDER_REPLICATE))
        Ms.append(M)
    if not aligned:
        return img
    out = img.copy()
    for M, af in zip(Ms, aligned):
        # 逐脸修复（has_aligned=True 只吃单张脸）
        _, restored_faces, _ = rest.enhance(af, has_aligned=True, only_center_face=False, paste_back=False)
        rf = restored_faces[0] if restored_faces else None
        if rf is None:
            continue
        rf = cv2.resize(rf, (SIZE, SIZE))
        # 与原始对齐脸融合，压低"塑料感"
        if blend < 1.0:
            rf = cv2.addWeighted(rf, blend, af, 1.0 - blend, 0)
        invM = cv2.invertAffineTransform(M)
        face_mask = cv2.warpAffine(np.full((SIZE, SIZE), 255, np.uint8), invM, (w, h))
        face_mask = cv2.GaussianBlur(face_mask, (0, 0), SIZE * 0.06)
        face_mask = face_mask[..., None].astype(np.float32) / 255.0
        warped = cv2.warpAffine(rf, invM, (w, h), borderMode=cv2.BORDER_REPLICATE)
        out = (warped * face_mask + out * (1 - face_mask)).astype(np.uint8)
    return out


def restore_clip(src, dst, verbose=True, blend=0.7):
    src, dst = Path(src), Path(dst)
    fps = probe(src, "r_frame_rate")[0] or "30/1"
    tmp = Path(tempfile.mkdtemp(prefix="gfpgan_"))
    fin, fout = tmp / "in", tmp / "out"
    fin.mkdir(); fout.mkdir()
    subprocess.run([FFMPEG, "-y", "-v", "error", "-i", str(src), str(fin / "%06d.png")], check=True)
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    rest = build_restorer(dev)
    det = build_detector(dev)
    files = sorted(fin.glob("*.png"))
    t0 = time.time()
    for k, f in enumerate(files, 1):
        img = cv2.imread(str(f))
        if img is None:
            continue
        try:
            res = restore_frame(det, rest, img, blend=blend)
        except Exception:
            res = img
        cv2.imwrite(str(fout / f.name), res)
        if verbose and k % 20 == 0:
            print(f"  {k}/{len(files)}  {time.time()-t0:.1f}s", flush=True)
    subprocess.run([FFMPEG, "-y", "-v", "error", "-framerate", fps,
                    "-i", str(fout / "%06d.png"),
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
                    "-pix_fmt", "yuv420p", str(dst)], check=True)
    shutil.rmtree(tmp, ignore_errors=True)
    return dst


def _has_face(sc):
    cast = sc.get("cast") or ([sc.get("speaker")] if sc.get("speaker") else [])
    who = sc.get("on_screen") or (cast[0] if cast else "")
    if not who or who == "旁白":
        return False
    if "no face" in (sc.get("visual") or "").lower():
        return False
    return True


def main_config(cfg_path, only, force, blend):
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    only = {int(x) for x in only.split(",") if x.strip().isdigit()}
    dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    rest = build_restorer(dev)
    det = build_detector(dev)
    jobs = []
    for i, sc in enumerate(cfg.get("scenes", []), 1):
        if only and i not in only:
            continue
        if not sc.get("clip"):
            continue
        if sc.get("faceGfpgan") and not force:
            print(f"[gfpgan] {i:02d} 已修过，跳过（--force 重做）", flush=True)
            continue
        if not _has_face(sc):
            print(f"[gfpgan] {i:02d} 无出镜角色/空镜，跳过", flush=True)
            continue
        clip = PUBLIC / sc["clip"]
        if not clip.exists():
            print(f"[gfpgan] {i:02d} 片段不存在 {clip}", flush=True)
            continue
        jobs.append((i, sc, clip))
    if not jobs:
        print("[gfpgan] 没有需要修脸的镜头", flush=True)
        return
    print(f"[gfpgan] 待修脸 {len(jobs)} 镜: " + ", ".join(f"{i:02d}" for i, _, _ in jobs), flush=True)
    t_all = time.time()
    for i, sc, clip in jobs:
        t0 = time.time()
        tmp = clip.with_name(clip.stem + ".gfp.mp4")
        restore_clip(clip, tmp, verbose=True, blend=blend)
        os.replace(tmp, clip) if tmp.exists() else None
        sc["faceGfpgan"] = True
        sc["faceGfpganBlend"] = blend
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[gfpgan] {i:02d} OK -> {sc['clip']}  ({time.time()-t0:.1f}s)", flush=True)
    print(f"[gfpgan] 完成 {len(jobs)} 镜  总 {time.time()-t_all:.1f}s", flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("target", help="video.json（批量）或单个 clip.mp4")
    ap.add_argument("out", nargs="?", default="", help="单 clip 模式的输出路径")
    ap.add_argument("--only", default="", help="逗号分隔幕号")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--blend", type=float, default=0.7)
    a = ap.parse_args()

    if a.target.lower().endswith(".json"):
        main_config(Path(a.target).resolve(), a.only, a.force, a.blend)
    else:
        src = a.target
        dst = a.out or str(Path(src).with_name(Path(src).stem + "-fr.mp4"))
        t = time.time()
        restore_clip(Path(src), Path(dst), blend=a.blend)
        print(f"DONE {dst}  blend={a.blend}  ({time.time()-t:.1f}s)", flush=True)
