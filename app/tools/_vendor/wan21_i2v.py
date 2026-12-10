# -*- coding: utf-8 -*-
"""Wan2.1 I2V-14B (single unet, plain fp8) — aimdo 兼容的图生视频。

用法: py wan21_i2v.py --image a.png --prompt "..." --out a.mp4
"""
import argparse, json, os, subprocess, sys, time, uuid, urllib.request

_here = __import__("os").path.dirname(__import__("os").path.abspath(__file__))
sys.path.insert(0, __import__("os").path.join(_here, "_vendor"))
from comfy_client import ComfyClient, _get, _post, COMFY_ROOT, BASE  # noqa: E402

FFMPEG = r"E:\ffmpeg-5.1.2-essentials_build\bin\ffmpeg.exe"
UNET = "Wan2_1-I2V-14B-480P_fp8_e4m3fn.safetensors"
TE = "umt5_xxl_fp8_e4m3fn_scaled.safetensors"
VAE = "wan_2.1_vae.safetensors"
CLIPV = "clip_vision_h.safetensors"

NEG = ("色调艳丽, 过曝, 静态, 细节模糊不清, 字幕, 风格, 作品, 画作, 画面, 静止, "
       "整体发灰, 最差质量, 低质量, JPEG压缩残留, 丑陋的, 残缺的, 多余的手指, "
       "画得不好的手部, 画得不好的脸部, 畸形的, 毁容的, 形态畸形的肢体, 手指融合, "
       "静止不动的画面, 杂乱的背景, 三条腿, 背景人很多, 倒着走")


def upload_image(c, path):
    import mimetypes
    boundary = "----ComfyBoundary" + uuid.uuid4().hex
    fn = os.path.basename(path)
    with open(path, "rb") as f:
        data = f.read()
    body = b""
    body += f"--{boundary}\r\n".encode()
    body += f'Content-Disposition: form-data; name="image"; filename="{fn}"\r\n'.encode()
    body += b"Content-Type: image/png\r\n\r\n" + data + b"\r\n"
    body += f"--{boundary}\r\n".encode()
    body += b'Content-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n'
    body += f"--{boundary}--\r\n".encode()
    req = urllib.request.Request(c.base + "/upload/image", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode()).get("name", fn)


def build_workflow(img, prompt, neg, w, h, length, steps, seed, cfg=5.0, shift=8.0,
                   lora=None, lora_strength=1.0):
    wf = {}
    def nid():
        nid.c = getattr(nid, "c", 0) + 1
        return str(nid.c)
    u = nid(); wf[u] = {"class_type": "UNETLoader",
                        "inputs": {"unet_name": UNET, "weight_dtype": "default"}}
    ms = nid(); wf[ms] = {"class_type": "ModelSamplingSD3",
                          "inputs": {"shift": shift, "model": [u, 0]}}
    if lora:
        lo = nid(); wf[lo] = {"class_type": "LoraLoaderModelOnly",
                              "inputs": {"lora_name": lora, "strength_model": lora_strength,
                                         "model": [ms, 0]}}
        ms_prev = [lo, 0]
    else:
        ms_prev = [ms, 0]
    cl = nid(); wf[cl] = {"class_type": "CLIPLoader",
                          "inputs": {"clip_name": TE, "type": "wan"}}
    v = nid(); wf[v] = {"class_type": "VAELoader", "inputs": {"vae_name": VAE}}
    cv = nid(); wf[cv] = {"class_type": "CLIPVisionLoader", "inputs": {"clip_name": CLIPV}}
    li = nid(); wf[li] = {"class_type": "LoadImage", "inputs": {"image": img}}
    cve = nid(); wf[cve] = {"class_type": "CLIPVisionEncode",
                            "inputs": {"clip_vision": [cv, 0], "image": [li, 0], "crop": "none"}}
    pos = nid(); wf[pos] = {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": [cl, 0]}}
    negn = nid(); wf[negn] = {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": [cl, 0]}}
    i2v = nid(); wf[i2v] = {"class_type": "WanImageToVideo",
                            "inputs": {"positive": [pos, 0], "negative": [negn, 0], "vae": [v, 0],
                                       "width": w, "height": h, "length": length, "batch_size": 1,
                                       "clip_vision_output": [cve, 0], "start_image": [li, 0]}}
    ks = nid(); wf[ks] = {"class_type": "KSampler",
                          "inputs": {"seed": seed, "steps": steps, "cfg": cfg,
                                     "sampler_name": "uni_pc", "scheduler": "simple", "denoise": 1.0,
                                     "model": ms_prev, "positive": [i2v, 0], "negative": [i2v, 1],
                                     "latent_image": [i2v, 2]}}
    dec = nid(); wf[dec] = {"class_type": "VAEDecode", "inputs": {"samples": [ks, 0], "vae": [v, 0]}}
    info = None
    try:
        info = _get("/object_info", timeout=120)
    except Exception:
        pass
    if info and "SaveVideo" in info:
        cvn = nid(); wf[cvn] = {"class_type": "CreateVideo",
                                "inputs": {"images": [dec, 0], "fps": 16.0}}
        sv = nid(); wf[sv] = {"class_type": "SaveVideo",
                              "inputs": {"video": [cvn, 0], "filename_prefix": "wan21/i2v",
                                         "format": "auto", "codec": "auto"}}
        kind = "video"
    else:
        sw = nid(); wf[sw] = {"class_type": "SaveAnimatedWEBP",
                              "inputs": {"images": [dec, 0], "filename_prefix": "wan21/i2v",
                                         "fps": 16, "lossless": False, "quality": 90,
                                         "method": "default"}}
        kind = "webp"
    return wf, kind


def run(c, wf, timeout=7200):
    cid = str(uuid.uuid4())
    t0 = time.time()
    pid = _post("/prompt", {"prompt": wf, "client_id": cid})["prompt_id"]
    print(f"[wan21] queued {pid}", flush=True)
    while True:
        time.sleep(2)
        h = _get("/history/" + pid)
        if pid in h:
            st = h[pid].get("status", {})
            if st.get("status_str") == "error":
                raise RuntimeError("ComfyUI error: " + json.dumps(st, ensure_ascii=False)[:1200])
            outs = []
            for node_out in h[pid].get("outputs", {}).values():
                for key, val in node_out.items():
                    if isinstance(val, list):
                        for it in val:
                            if isinstance(it, dict) and it.get("filename"):
                                outs.append(it)
            if not outs:
                import glob
                cand = glob.glob(os.path.join(COMFY_ROOT, "output", "wan21", "i2v*"))
                if cand:
                    newest = max(cand, key=os.path.getmtime)
                    rel = os.path.relpath(newest, os.path.join(COMFY_ROOT, "output"))
                    outs = [{"filename": os.path.basename(rel),
                             "subfolder": os.path.dirname(rel).replace("\\", "/"),
                             "type": "output"}]
            print(f"[wan21] done in {(time.time()-t0)/60:.1f} min", flush=True)
            return outs
        if time.time() - t0 > timeout:
            raise RuntimeError("timeout")


def to_mp4(src, out, fps=16):
    if src.lower().endswith(".mp4"):
        shutil = __import__("shutil"); shutil.copyfile(src, out); return out
    cmd = [FFMPEG, "-y", "-loglevel", "error", "-i", src,
           "-vf", f"fps={fps},scale=trunc(iw/2)*2:trunc(ih/2)*2",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-movflags", "+faststart", out]
    subprocess.run(cmd, check=True)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True)
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--neg", default=NEG)
    ap.add_argument("--out", default=None)
    ap.add_argument("--size", default="832x480")
    ap.add_argument("--frames", type=int, default=49)
    ap.add_argument("--steps", type=int, default=20)
    ap.add_argument("--cfg", type=float, default=5.0)
    ap.add_argument("--seed", type=int, default=-1)
    ap.add_argument("--fps", type=int, default=16)
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()

    w, h = [int(x) for x in args.size.lower().split("x")]
    seed = args.seed if args.seed >= 0 else int.from_bytes(os.urandom(4), "big") & 0x7FFFFFFF
    out = args.out or os.path.splitext(args.image)[0] + "-wan21.mp4"

    c = ComfyClient()
    srv_pid = None
    if not c.is_up():
        print("[wan21] starting ComfyUI ...", flush=True)
        logf = open(os.path.join(os.path.dirname(COMFY_ROOT), "comfy-server.log"), "ab")
        p = subprocess.Popen(["D:\\APP\\python312\\python.exe", "main.py",
                              "--listen", "127.0.0.1", "--port", "8188"],
                             cwd=COMFY_ROOT, stdout=logf, stderr=subprocess.STDOUT,
                             creationflags=0x00000008)
        srv_pid = p.pid
        for _ in range(180):
            time.sleep(2)
            if c.is_up():
                break
        else:
            raise SystemExit("[err] ComfyUI 启动超时")
    try:
        img = upload_image(c, args.image)
        wf, kind = build_workflow(img, args.prompt, args.neg, w, h, args.frames,
                                  args.steps, seed, cfg=args.cfg)
        t0 = time.time()
        outs = run(c, wf)
        it = outs[-1]
        root = "output" if it.get("type") == "output" else "temp"
        src = os.path.join(COMFY_ROOT, root, it.get("subfolder", ""), it["filename"])
        to_mp4(src, out, fps=args.fps)
        print(f"[wan21] OUT={out} ({os.path.getsize(out)/1e6:.1f}MB, {(time.time()-t0)/60:.1f}min)", flush=True)
    finally:
        if srv_pid and not args.keep:
            subprocess.run(["taskkill", "/PID", str(srv_pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    main()
