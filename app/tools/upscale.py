#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
片段超分：把 i2v 出的 1280x704 片段用 RealESRGAN 放大重建到目标分辨率（默认 1920x1080）。

为什么需要这一步：
  Wan2.2 原生只出 1280x704，Remotion 成片是 1920x1080，直接拉就是 1.5 倍 bicubic 拉伸，
  整张脸都是糊的。lanczos 也只是插值，不恢复细节；RealESRGAN 能真的重建边缘。

预览模式不需要这一步：1280x704 已经是原生分辨率，Remotion 直接按 720p 输出即可。

顺序要求：必须在 MuseTalk 之后跑。MuseTalk 的嘴部贴图固定 256x256，
先超分再同步等于把 256 的糊再拉大一遍，白做。

超分引擎（--engine）：
  torch   默认。直接加载 RealESRGAN 权重，整帧 FP16 推理 + GPU area 缩放。
          A10 实测约 2.0~2.6 秒/帧，ComfyUI tile 约 5.2 秒/帧。
  esrgan  走 ComfyUI 的 ImageUpscaleWithModel（逐图 512 tile、FP32），兼容老环境。
  ffmpeg  lanczos + 轻锐化，秒级但细节软。

用法:
  py tools\\upscale.py projects\\shortdrama\\<名>\\ep\\video.json
  py tools\\upscale.py <video.json> --only 2,3 --force
  py tools\\upscale.py <video.json> --engine esrgan --batch 4
  py tools\\upscale.py <video.json> --dry-run

依赖：本地能找到 RealESRGAN_x4plus.pth（AV_MODELS/comfyui/upscale_models 或 ComfyUI 模型目录）。
torch 引擎不可用时自动回退 esrgan。
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import urllib.request
from pathlib import Path

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
PUBLIC = ROOT / "public"
COMFY_ROOT = Path(os.environ.get("COMFY_DIR", "/opt/ComfyUI/ComfyUI"))
COMFY_URL = "http://127.0.0.1:8188"
FFMPEG = os.environ.get("FFMPEG") or "ffmpeg"
MODEL = "RealESRGAN_x4plus.pth"
# 中间帧一律放纯 ASCII 目录：中文路径在 cv2/PIL 里容易炸
WORK = Path(tempfile.gettempdir()) / "autovideo_upscale"


def log(m):
    print(f"[upscale {time.strftime('%H:%M:%S')}] {m}", flush=True)


def ffmpeg():
    return FFMPEG if Path(FFMPEG).exists() else "ffmpeg"


def probe(path, entries):
    fp = str(Path(ffmpeg()).with_name("ffprobe.exe"))
    if not Path(fp).exists():
        fp = "ffprobe"
    out = subprocess.check_output(
        [fp, "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=" + entries, "-of", "csv=p=0", str(path)], text=True)
    return [x.strip() for x in out.strip().split(",") if x.strip()]


def extract_frames(src, dst: Path):
    """拆帧成 00001.png ...，返回 (帧率, 宽, 高, 帧数)。"""
    w, h = probe(src, "width,height")[:2]
    rate = probe(src, "r_frame_rate")[0]
    num, den = rate.split("/")
    fps = float(num) / float(den or 1)
    dst.mkdir(parents=True, exist_ok=True)
    subprocess.run([ffmpeg(), "-y", "-v", "error", "-i", str(src),
                    "-vsync", "passthrough", str(dst / "%05d.png")], check=True)
    n = len(list(dst.glob("*.png")))
    return fps, int(w), int(h), n


class Comfy:
    """够用就好的 ComfyUI HTTP 客户端：批量提交 + 批量取结果。"""

    def __init__(self, base=COMFY_URL):
        self.base = base.rstrip("/")

    def up(self, timeout=3):
        try:
            urllib.request.urlopen(self.base + "/system_stats", timeout=timeout).read()
            return True
        except Exception:
            return False

    def post(self, path, payload):
        req = urllib.request.Request(
            self.base + path, data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode())

    def get(self, path, timeout=60):
        with urllib.request.urlopen(self.base + path, timeout=timeout) as r:
            return json.loads(r.read().decode())

    def upload(self, path: Path, name: str):
        boundary = "----Comfy" + uuid.uuid4().hex
        data = path.read_bytes()
        body = b""
        body += f"--{boundary}\r\n".encode()
        body += f'Content-Disposition: form-data; name="image"; filename="{name}"\r\n'.encode()
        body += b"Content-Type: image/png\r\n\r\n" + data + b"\r\n"
        body += f"--{boundary}\r\n".encode()
        body += b'Content-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n'
        body += f"--{boundary}--\r\n".encode()
        req = urllib.request.Request(
            self.base + "/upload/image", data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read().decode()).get("name", name)

    def list_upscale_models(self):
        info = self.get("/object_info/UpscaleModelLoader")
        node = info.get("UpscaleModelLoader", {})
        req = node.get("input", {}).get("required", {})
        spec = req.get("model_name", [[]])
        # ComfyUI 新旧版 schema 不一样，两种都要认：
        #   旧: ["model_name"] == [["a.pth", "b.pth"]]
        #   新: ["model_name"] == ["COMBO", {"options": ["a.pth", "b.pth"]}]
        opts = []
        if isinstance(spec, list) and spec:
            first = spec[0]
            if isinstance(first, list):
                opts = first
            elif isinstance(first, str) and first == "COMBO" and len(spec) > 1:
                opts = (spec[1] or {}).get("options", []) if isinstance(spec[1], dict) else []
        return opts


def build_wf(img_names, model, out_w, out_h, prefix):
    """一组帧走一个 prompt：LoadImage×N -> ImageBatch 串起来 -> 一次模型推理。

    RealESRGAN 逐帧单发时 GPU 经常在等 HTTP/排队，批处理能把显存（只用了 ~20%）
    换成吞吐；23G 显存下 batch 4~8 通常安全。
    """
    wf = {
        "1": {"class_type": "UpscaleModelLoader", "inputs": {"model_name": model}},
        # 直接在 ComfyUI 里缩到成片尺寸，避免落地 3328x1920 的巨图
        "4": {"class_type": "ImageScale",
              "inputs": {"image": ["3", 0], "upscale_method": "lanczos",
                         "width": out_w, "height": out_h, "crop": "disabled"}},
        "5": {"class_type": "SaveImage", "inputs": {"images": ["4", 0], "filename_prefix": prefix}},
    }
    refs = []
    for k, name in enumerate(img_names):
        nid = str(10 + k)
        wf[nid] = {"class_type": "LoadImage", "inputs": {"image": name}}
        refs.append([nid, 0])
    if len(refs) == 1:
        img_ref = refs[0]
    else:
        cur = refs[0]
        nid = 100
        for r in refs[1:]:
            wf[str(nid)] = {"class_type": "ImageBatch",
                            "inputs": {"image1": cur, "image2": r}}
            cur = [str(nid), 0]
            nid += 1
        img_ref = cur
    wf["3"] = {"class_type": "ImageUpscaleWithModel",
               "inputs": {"upscale_model": ["1", 0], "image": img_ref}}
    return wf


def run_frames(c: Comfy, frames, model, out_w, out_h, prefix, batch=4):
    """按批提交 frames，返回 {原帧名: 输出路径}。batch=1 即旧的逐帧行为。"""
    batch = max(1, int(batch or 1))
    groups = [frames[i:i + batch] for i in range(0, len(frames), batch)]
    log(f"  批大小 {batch}，共 {len(groups)} 批（{len(frames)} 帧）")

    pids = {}
    for bi, group in enumerate(groups):
        names = [c.upload(f, f.name) for f in group]
        stem = f"{prefix}_b{bi:04d}"
        wf = build_wf(names, model, out_w, out_h, stem)
        r = c.post("/prompt", {"prompt": wf, "client_id": str(uuid.uuid4())})
        pids[r["prompt_id"]] = group

    got = {}
    t0 = time.time()
    remain = dict(pids)
    while remain:
        time.sleep(2.0)
        for pid in list(remain):
            try:
                h = c.get("/history/" + pid, timeout=30)
            except Exception:
                continue
            if pid not in h:
                continue
            entry = h[pid]
            st = entry.get("status", {})
            if st.get("status_str") == "error":
                raise RuntimeError("ComfyUI: " + json.dumps(st, ensure_ascii=False)[:500])
            outs = []
            for node_out in entry.get("outputs", {}).values():
                for img in node_out.get("images", []):
                    outs.append(COMFY_ROOT / "output" / img.get("subfolder", "") / img["filename"])
            group = remain[pid]
            if len(outs) != len(group):
                raise RuntimeError(f"批输出数不符：{len(outs)} != {len(group)}（{pid}）")
            # SaveImage 按批内顺序产出，直接按序号回填
            for f, p in zip(group, outs):
                got[f.name] = p
            remain.pop(pid)
        if time.time() - t0 > 3600:
            raise RuntimeError(f"超时，还剩 {len(remain)} 批")
    return got


def _find_esrgan_model(name):
    """模型名 -> 本地权重路径（ComfyUI 共享目录 / AV_MODELS）。"""
    cands = []
    env = os.environ.get("REALESRGAN_MODEL")
    if env:
        cands.append(Path(env))
    avm = os.environ.get("AV_MODELS")
    if avm:
        cands.append(Path(avm) / "comfyui" / "upscale_models" / name)
    cands += [
        Path("/mnt/workspace/models/comfyui/upscale_models") / name,
        Path(os.environ.get("COMFY_DIR", "/opt/ComfyUI/ComfyUI")) / "models" / "upscale_models" / name,
    ]
    for p in cands:
        if p.exists():
            return p
    raise SystemExit(f"[err] 找不到超分模型 {name}；可用 REALESRGAN_MODEL 指定路径")


def run_frames_torch(frames, model_name, out_w, out_h, batch=4, out_dir=None):
    """不经过 ComfyUI：整帧 + FP16 + 多帧一批直接推理。

    ComfyUI 的 ImageUpscaleWithModel 内部是逐图 512 tile、FP32，GPU 利用率很高但吞吐低；
    这里整帧推理并真正按 batch 并行，23G 显存足够，通常快数倍。
    """
    import numpy as np
    import torch
    from PIL import Image
    import torchvision.transforms.functional as _tv_functional
    # basicsr 1.4.2 仍按旧路径导入 torchvision.transforms.functional_tensor（新版 torchvision 已移除）
    import sys as _sys
    _sys.modules.setdefault("torchvision.transforms.functional_tensor", _tv_functional)
    from basicsr.archs.rrdbnet_arch import RRDBNet

    if not torch.cuda.is_available():
        raise RuntimeError("torch 版超分需要 CUDA")
    mp = _find_esrgan_model(model_name)
    scale = 2 if "x2" in model_name else 4
    num_block = 6 if "anime_6B" in model_name else 23
    ckpt = torch.load(mp, map_location="cpu", weights_only=True)
    state = ckpt.get("params_ema") or ckpt.get("params") or ckpt
    net = RRDBNet(num_in_ch=3, num_out_ch=3, num_feat=64,
                  num_block=num_block, num_grow_ch=32, scale=scale)
    net.load_state_dict(state, strict=True)
    net.eval().half().cuda()

    out_dir = Path(out_dir or (frames[0].parent.parent / "torch"))
    out_dir.mkdir(parents=True, exist_ok=True)
    got = {}
    bs = max(1, int(batch or 4))
    i = 0
    while i < len(frames):
        chunk = frames[i:i + bs]
        imgs = [np.asarray(Image.open(f).convert("RGB"), dtype=np.float32) / 255.0 for f in chunk]
        x = torch.from_numpy(np.stack(imgs)).permute(0, 3, 1, 2).contiguous().half().cuda()
        try:
            with torch.inference_mode():
                y = net(x).clamp_(0.0, 1.0)
                # 4 倍放大后是 5120x2816，PIL LANCZOS 缩到 1080p 要 1~2 秒/帧；
                # 放到 GPU 上做 area 降采样，几乎不花时间且无振铃。
                if (y.shape[-1], y.shape[-2]) != (out_w, out_h):
                    if out_w <= y.shape[-1] and out_h <= y.shape[-2]:
                        y = torch.nn.functional.interpolate(y, size=(out_h, out_w), mode="area")
                    else:
                        y = torch.nn.functional.interpolate(y, size=(out_h, out_w),
                                                            mode="bilinear", align_corners=False)
            arr = (y.float().permute(0, 2, 3, 1).cpu().numpy() * 255.0).round().astype(np.uint8)
        except torch.cuda.OutOfMemoryError:
            torch.cuda.empty_cache()
            if bs == 1:
                raise
            bs = max(1, bs // 2)
            log(f"  显存不足，批大小降到 {bs} 重试")
            continue
        for f, a in zip(chunk, arr):
            Image.fromarray(a).save(out_dir / f"{f.stem}.png")
            got[f.name] = out_dir / f"{f.stem}.png"
        i += len(chunk)
        log(f"  torch 超分 {i}/{len(frames)} 帧")
    del net
    torch.cuda.empty_cache()
    return got


def _assemble(frames, got, fps, d, out_path):
    """把超分帧按原帧序编号、合回 mp4（不带音轨）。"""
    miss = [f.name for f in frames if f.name not in got]
    if miss:
        raise RuntimeError(f"缺 {len(miss)} 帧输出：{miss[:3]}")
    seq = d / "seq"
    seq.mkdir(exist_ok=True)
    for idx, f in enumerate(frames, 1):
        shutil.copyfile(got[f.name], seq / f"{idx:05d}.png")
    tmp_out = d / "upscaled.mp4"
    subprocess.run([ffmpeg(), "-y", "-v", "error", "-framerate", f"{fps:g}",
                    "-i", str(seq / "%05d.png"),
                    "-c:v", "libx264", "-preset", "medium", "-crf", "16",
                    "-pix_fmt", "yuv420p", str(tmp_out)], check=True)
    shutil.copyfile(tmp_out, out_path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config", help="projects/xxx/video.json")
    ap.add_argument("--only", default="", help="逗号分隔场号")
    ap.add_argument("--force", action="store_true", help="已超分过也重做")
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--engine", choices=["torch", "esrgan", "ffmpeg"], default="torch",
                    help="torch=整帧 FP16 直跑（默认，最快）；esrgan=ComfyUI 逐图 tile；"
                         "ffmpeg=lanczos+锐化，秒级但细节略软")
    ap.add_argument("--batch", type=int, default=None,
                    help="torch 引擎每批帧数（默认 1，实测 batch>1 不提速只吃显存）；"
                         "esrgan 引擎默认 4")
    ap.add_argument("--fast", action="store_true",
                    help="用 RealESRGAN_x4plus_anime_6B（若已安装；快约 3 倍，细节略软）")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if args.batch is None:
        args.batch = 1 if args.engine == "torch" else 4
    if args.engine == "torch":
        try:
            import torch  # noqa: F401
            import torchvision.transforms.functional as _tv_functional
            # 兼容 basicsr 1.4.2 的旧导入路径
            import sys as _sys
            _sys.modules.setdefault("torchvision.transforms.functional_tensor", _tv_functional)
            from basicsr.archs.rrdbnet_arch import RRDBNet  # noqa: F401
        except Exception as e:
            log(f"torch 引擎不可用（{e}），回退 ComfyUI esrgan")
            args.engine = "esrgan"
            if args.batch == 1:
                args.batch = 4
    if args.fast and args.model == MODEL:
        args.model = "RealESRGAN_x4plus_anime_6B.pth"

    cfg_path = Path(args.config).resolve()
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    only = {int(x) for x in args.only.split(",") if x.strip().isdigit()}

    jobs = []
    for i, sc in enumerate(cfg.get("scenes", []), 1):
        if only and i not in only:
            continue
        if not sc.get("clip"):
            continue
        if sc.get("upscaled") and not args.force:
            log(f"{i:02d} 已超分过，跳过（--force 重做）")
            continue
        jobs.append((i, sc, PUBLIC / sc["clip"]))

    if not jobs:
        log("没有需要超分的镜头")
        return
    log(f"待超分 {len(jobs)} 镜 -> {args.width}x{args.height}（{args.model}）")
    for i, sc, clip in jobs:
        log(f"  {i:02d} {clip.name} {probe(clip, 'width,height')}")
    if args.dry_run:
        return

    if args.engine == "ffmpeg":
        # 秒级超分：832x480 -> 1920x1080，lanczos + 轻锐化
        n = 0
        for i, sc, clip in jobs:
            tmp = clip.with_name(clip.stem + ".ups.tmp.mp4")
            subprocess.run([ffmpeg(), "-y", "-v", "error", "-i", str(clip),
                            "-vf", f"scale={args.width}:{args.height}:flags=lanczos,"
                                   "unsharp=5:5:0.3:3:3:0.0",
                            "-c:v", "libx264", "-preset", "medium", "-crf", "16",
                            "-pix_fmt", "yuv420p", "-an", str(tmp)], check=True)
            os.replace(tmp, clip)
            sc["upscaled"] = True
            sc["upscaleModel"] = "ffmpeg-lanczos"
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            log(f"{i:02d} OK -> {clip.name} {probe(clip, 'width,height')}")
            n += 1
        log(f"完成 {n} 镜")
        return

    if args.engine == "torch":
        # 不经过 ComfyUI：整帧 FP16 批量推理，帧直接出到目标尺寸
        for i, sc, clip in jobs:
            d = cfg_path.parent / "_tmp" / "upscale" / f"{i:02d}"
            shutil.rmtree(d, ignore_errors=True)
            d.mkdir(parents=True, exist_ok=True)
            frames_dir = d / "in"
            fps, w, h, n = extract_frames(clip, frames_dir)
            log(f"{i:02d} 拆帧 {n} 帧 @{fps:g}fps {w}x{h}，torch 整帧超分 ...")

            frames = sorted(frames_dir.glob("*.png"))
            got = run_frames_torch(frames, args.model, args.width, args.height,
                                   batch=args.batch, out_dir=d / "out")
            _assemble(frames, got, fps, d, clip)
            sc["upscaled"] = True
            sc["upscaleModel"] = f"torch:{args.model}"
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            log(f"{i:02d} OK -> {clip.name} {probe(clip, 'width,height')}")
            shutil.rmtree(d, ignore_errors=True)
        log(f"完成 {len(jobs)} 镜")
        return

    sys.path.insert(0, str(ROOT / "tools"))
    import short_drama as sd  # 复用启停 ComfyUI 的逻辑，避免和 i2v/静帧抢显存

    c = Comfy()
    started = False
    if not c.up():
        sd.start_comfy(disable_dynamic_vram=False)
        started = True
    try:
        models = c.list_upscale_models()
        if args.model not in models:
            raise SystemExit(f"[err] ComfyUI 里读不到 {args.model}，现有：{models}")
        log(f"超分模型就绪：{args.model}")

        for i, sc, clip in jobs:
            d = cfg_path.parent / "_tmp" / "upscale" / f"{i:02d}"
            shutil.rmtree(d, ignore_errors=True)
            d.mkdir(parents=True, exist_ok=True)
            frames_dir = d / "in"
            fps, w, h, n = extract_frames(clip, frames_dir)
            log(f"{i:02d} 拆帧 {n} 帧 @{fps:g}fps {w}x{h}，开始超分 ...")

            frames = sorted(frames_dir.glob("*.png"))
            prefix = f"upsc/{cfg_path.parent.name}/{i:02d}"
            got = run_frames(c, frames, args.model, args.width, args.height, prefix,
                             batch=args.batch)

            _assemble(frames, got, fps, d, clip)
            sc["upscaled"] = True
            sc["upscaleModel"] = args.model
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            log(f"{i:02d} OK -> {clip.name} {probe(clip, 'width,height')}")
            shutil.rmtree(d, ignore_errors=True)
    finally:
        if started:
            sd.kill_comfy()

    log(f"完成 {len(jobs)} 镜")


if __name__ == "__main__":
    main()
