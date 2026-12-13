#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
片段超分：把 i2v 出的 832x480 片段用 RealESRGAN 放大重建到目标分辨率（默认 1920x1080）。

为什么需要这一步：
  i2v 只出 832x480，Remotion 成片是 1920x1080，直接拉就是 2.25 倍 bicubic 拉伸，
  整张脸都是糊的。lanczos 也只是插值，不恢复细节；RealESRGAN 能真的重建边缘。

顺序要求：必须在 MuseTalk 之后跑。MuseTalk 的嘴部贴图固定 256x256，
先超分再同步等于把 256 的糊再拉大一遍，白做。

用法:
  py tools\\upscale.py projects\\shortdrama\\<名>\\ep\\video.json
  py tools\\upscale.py <video.json> --only 2,3 --force
  py tools\\upscale.py <video.json> --dry-run

依赖：ComfyUI 里能读到 RealESRGAN_x4plus.pth（sd-webui 的 models/RealESRGAN 已共享）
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


def build_wf(img_name, model, out_w, out_h, prefix):
    return {
        "1": {"class_type": "UpscaleModelLoader", "inputs": {"model_name": model}},
        "2": {"class_type": "LoadImage", "inputs": {"image": img_name}},
        "3": {"class_type": "ImageUpscaleWithModel",
              "inputs": {"upscale_model": ["1", 0], "image": ["2", 0]}},
        # 直接在 ComfyUI 里缩到成片尺寸，避免落地 3328x1920 的巨图
        "4": {"class_type": "ImageScale",
              "inputs": {"image": ["3", 0], "upscale_method": "lanczos",
                         "width": out_w, "height": out_h, "crop": "disabled"}},
        "5": {"class_type": "SaveImage", "inputs": {"images": ["4", 0], "filename_prefix": prefix}},
    }


def run_frames(c: Comfy, frames, model, out_w, out_h, prefix):
    """把 frames 全部提交进队列，再统一轮询。返回 {原帧名: 输出路径}。"""
    pids = {}
    for f in frames:
        name = c.upload(f, f.name)
        # 上传会改名去重，这里用「上传名 + 序号」保证每帧前缀唯一
        stem = f"{prefix}_p{f.stem}"
        wf = build_wf(name, model, out_w, out_h, stem)
        r = c.post("/prompt", {"prompt": wf, "client_id": str(uuid.uuid4())})
        pids[r["prompt_id"]] = f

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
            for node_out in entry.get("outputs", {}).values():
                for img in node_out.get("images", []):
                    p = COMFY_ROOT / "output" / img.get("subfolder", "") / img["filename"]
                    got[remain[pid].name] = p
                    break
            remain.pop(pid)
        if time.time() - t0 > 3600:
            raise RuntimeError(f"超时，还剩 {len(remain)} 帧")
    return got


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config", help="projects/xxx/video.json")
    ap.add_argument("--only", default="", help="逗号分隔场号")
    ap.add_argument("--force", action="store_true", help="已超分过也重做")
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--engine", choices=["esrgan", "ffmpeg"], default="esrgan",
                    help="ffmpeg=lanczos+锐化，秒级但细节略软；esrgan=逐帧模型，慢")
    ap.add_argument("--fast", action="store_true",
                    help="用 RealESRGAN_x4plus_anime_6B（快约 3 倍，细节略软；赶时间用）")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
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
            got = run_frames(c, frames, args.model, args.width, args.height, prefix)

            miss = [f.name for f in frames if f.name not in got]
            if miss:
                raise RuntimeError(f"{i:02d} 缺 {len(miss)} 帧输出：{miss[:3]}")

            # 按原帧序编号，再合回视频
            seq = d / "seq"
            seq.mkdir(exist_ok=True)
            for idx, f in enumerate(frames, 1):
                shutil.copyfile(got[f.name], seq / f"{idx:05d}.png")
            tmp_out = d / "upscaled.mp4"
            subprocess.run([ffmpeg(), "-y", "-v", "error", "-framerate", f"{fps:g}",
                            "-i", str(seq / "%05d.png"),
                            "-c:v", "libx264", "-preset", "medium", "-crf", "16",
                            "-pix_fmt", "yuv420p", str(tmp_out)], check=True)
            shutil.copyfile(tmp_out, clip)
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
