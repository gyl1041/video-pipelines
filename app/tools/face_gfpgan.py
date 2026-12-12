#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""GFPGAN 快速修脸（MuseTalk 256 嘴糊的根治方案）

背景（嘴糊的真正原因）：
  MuseTalk 把脸抠出来缩到固定 **256×256** 重绘嘴型再缩放贴回，嘴/皮肤的高频细节
  在这一步被彻底抹掉，RealESRGAN 只放大不能凭空造唇纹。→ 成片嘴注定糊。

本方案的修法：
  在整帧分辨率上用 GFPGANv1.4 重建人脸（不是 256 贴图），把嘴/皮肤细节补回锐利，
  身份不变。用 insightface buffalo_l(SCRFD) 检测 + 5 点仿射对齐 512 → GFPGAN 修复
  → 逆变换羽化贴回。~0.7s/帧(GPU)，比 SDXL FaceDetailer 快 10~30 倍。

  blend 参数（默认 0.7）：修复脸与原脸的融合权重。1.0=全 GFPGAN（最锐但磨皮重/塑料感），
  0.7=锐度与皮肤纹理平衡（实测嘴部 4→7.5，无重影变形）。

依赖（装在 SD WebUI 的 python 环境里，用它跑本脚本）：
  pip install gfpgan basicsr  （basicsr 需 patch: torchvision.transforms.functional_tensor
   -> torchvision.transforms.functional 的 rgb_to_grayscale）+ insightface + 模型
  GFPGANv1.4.pth 放到 <SD_HOME>/models/GFPGAN/ 。
  （facexlib 的 retinaface/parsenet 权重本脚本不下载：检测用 insightface，已 patch 跳过。）

用法:
  <SD_PY> tools\\face_gfpgan.py projects\\shortdrama\\<名>\\video.json [--only 2,3,5] [--force] [--blend 0.7]
  <SD_PY> tools\\face_gfpgan.py 单个片段.mp4 [out.mp4] [--blend 0.7]
"""
import os, sys, shutil, subprocess, tempfile, time, json, argparse
from pathlib import Path
import numpy as np
import cv2, torch
from insightface.app import FaceAnalysis
from gfpgan import GFPGANer

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402

FFMPEG = str(paths.FFMPEG)
FFPROBE = str(paths.FFPROBE)
PUBLIC = paths.ROOT / "public"


def _model_path():
    v = os.environ.get("GFPGAN_MODEL")
    if v:
        return v
    try:
        cfgp = paths.REPO / "config.json"
        if cfgp.exists():
            v = json.loads(cfgp.read_text(encoding="utf-8")).get("gfpgan_model")
            if v:
                return v
    except Exception:
        pass
    return str(paths.SD_HOME / "models" / "GFPGAN" / "GFPGANv1.4.pth")


MODEL = _model_path()

# arcface 5 点参考（112×112 空间）
ARC = np.array([
    [38.2946, 51.6963], [73.5318, 51.5014], [56.0252, 71.7366],
    [41.5493, 92.3655], [70.7299, 92.2041]], dtype=np.float32)
SIZE = 512
SRC = ARC * (SIZE / 112.0)


def _log(m):
    print(f"[gfpgan {time.strftime('%H:%M:%S')}] {m}", flush=True)


def probe(path, entries):
    out = subprocess.check_output([FFPROBE, "-v", "error", "-select_streams", "v:0",
                                   "-show_entries", "stream=" + entries,
                                   "-of", "default=nw=1:nk=1", str(path)], text=True)
    return out.strip().splitlines()


def build_restorer(dev):
    # 检测交给 insightface，跳过 facexlib 的 retinaface/parsenet（权重下载慢/易损坏，clean 架构用不到）
    import facexlib.utils.face_restoration_helper as frh
    frh.init_detection_model = lambda *a, **k: None
    frh.init_parsing_model = lambda *a, **k: None
    if not Path(MODEL).exists():
        raise SystemExit(f"[err] 找不到 GFPGAN 模型 {MODEL}；设 GFPGAN_MODEL 或 config.json: gfpgan_model")
    return GFPGANer(model_path=MODEL, upscale=1, arch="clean",
                    channel_multiplier=2, bg_upsampler=None, device=dev)


def build_detector(dev):
    app = FaceAnalysis(name="buffalo_l",
                       providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
    app.prepare(ctx_id=0 if dev.type == "cuda" else -1, det_size=(640, 640))
    return app


def restore_frame(det, rest, img, blend=0.7):
    h, w = img.shape[:2]
    faces = det.get(img)
    if not faces:
        return img
    aligned, Ms = [], []
    for f in faces:
        kps = np.asarray(f.kps, dtype=np.float32)
        if kps.shape[0] != 5:
            continue
        M, _ = cv2.estimateAffinePartial2D(kps, SRC, method=cv2.LMEDS)
        if M is None:
            continue
        aligned.append(cv2.warpAffine(img, M, (SIZE, SIZE), borderMode=cv2.BORDER_REPLICATE))
        Ms.append(M)
    if not aligned:
        return img
    out = img.copy()
    for M, af in zip(Ms, aligned):
        _, restored_faces, _ = rest.enhance(af, has_aligned=True, only_center_face=False, paste_back=False)
        rf = restored_faces[0] if restored_faces else None
        if rf is None:
            continue
        rf = cv2.resize(rf, (SIZE, SIZE))
        if blend < 1.0:
            rf = cv2.addWeighted(rf, blend, af, 1.0 - blend, 0)
        invM = cv2.invertAffineTransform(M)
        mask = cv2.warpAffine(np.full((SIZE, SIZE), 255, np.uint8), invM, (w, h))
        mask = cv2.GaussianBlur(mask, (0, 0), SIZE * 0.06)
        mask = mask[..., None].astype(np.float32) / 255.0
        warped = cv2.warpAffine(rf, invM, (w, h), borderMode=cv2.BORDER_REPLICATE)
        out = (warped * mask + out * (1 - mask)).astype(np.uint8)
    return out


def restore_clip(src, dst, det, rest, blend=0.7, verbose=True):
    src, dst = Path(src), Path(dst)
    fps = probe(src, "r_frame_rate")[0] or "30/1"
    tmp = Path(tempfile.mkdtemp(prefix="gfpgan_"))
    fin, fout = tmp / "in", tmp / "out"
    fin.mkdir(); fout.mkdir()
    subprocess.run([FFMPEG, "-y", "-v", "error", "-i", str(src), str(fin / "%06d.png")], check=True)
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
            _log(f"  {k}/{len(files)}  {time.time()-t0:.1f}s")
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
    rest, det = build_restorer(dev), build_detector(dev)
    jobs = []
    for i, sc in enumerate(cfg.get("scenes", []), 1):
        if only and i not in only:
            continue
        if not sc.get("clip"):
            continue
        if sc.get("faceGfpgan") and not force:
            _log(f"{i:02d} 已修过，跳过（--force 重做）")
            continue
        if not _has_face(sc):
            _log(f"{i:02d} 无出镜角色/空镜，跳过")
            continue
        clip = PUBLIC / sc["clip"]
        if not clip.exists():
            _log(f"{i:02d} 片段不存在 {clip}")
            continue
        jobs.append((i, sc, clip))
    if not jobs:
        _log("没有需要修脸的镜头")
        return
    _log(f"待修脸 {len(jobs)} 镜: " + ", ".join(f"{i:02d}" for i, _, _ in jobs))
    t_all = time.time()
    for i, sc, clip in jobs:
        t0 = time.time()
        tmp = clip.with_name(clip.stem + ".gfp.mp4")
        restore_clip(clip, tmp, det, rest, blend=blend)
        os.replace(tmp, clip)
        sc["faceGfpgan"] = True
        sc["faceGfpganBlend"] = blend
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        _log(f"{i:02d} OK -> {sc['clip']}  ({time.time()-t0:.1f}s)")
    _log(f"完成 {len(jobs)} 镜  总 {time.time()-t_all:.1f}s")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("target", help="video.json（批量）或单个 clip.mp4")
    ap.add_argument("out", nargs="?", default="", help="单 clip 模式输出路径")
    ap.add_argument("--only", default="")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--blend", type=float, default=0.7)
    a = ap.parse_args()
    if a.target.lower().endswith(".json"):
        main_config(Path(a.target).resolve(), a.only, a.force, a.blend)
    else:
        dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        rest, det = build_restorer(dev), build_detector(dev)
        src = a.target
        dst = a.out or str(Path(src).with_name(Path(src).stem + "-fr.mp4"))
        t = time.time()
        restore_clip(Path(src), Path(dst), det, rest, blend=a.blend)
        print(f"DONE {dst}  blend={a.blend}  ({time.time()-t:.1f}s)")


if __name__ == "__main__":
    main()
