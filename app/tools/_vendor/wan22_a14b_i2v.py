# -*- coding: utf-8 -*-
"""Wan2.2 A14B I2V（high/low noise 双专家, fp8_e4m3fn, ComfyUI native）— 图生视频。

接口与 wan22_5b_i2v.py 一致：
    upload_image(c, path)
    build_workflow(img, prompt, neg, w, h, length, steps, seed, cfg=1.0, shift=8.0,
                   sampler="euler", scheduler="simple", lora_high=..., lora_low=...,
                   lora_strength=1.0, ...)
    run(c, wf, timeout=7200)

双专家：高噪专家跑前 steps/2 步，低噪专家接剩余步数（KSamplerAdvanced + leftover noise）。
lightx2v 4step 蒸馏 LoRA 分别挂 high/low；cfg=1.0。
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import uuid

_here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _here)
from comfy_client import ComfyClient, _get, _post, COMFY_ROOT  # noqa: E402

FFMPEG = os.environ.get("FFMPEG") or "ffmpeg"
FPS = 24
UNET_HIGH = "wan2.2_i2v_high_noise_14B_fp8_e4m3fn.safetensors"
UNET_LOW = "wan2.2_i2v_low_noise_14B_fp8_e4m3fn.safetensors"
TE = "umt5_xxl_fp8_e4m3fn_scaled.safetensors"
VAE = "wan2.2_vae.safetensors"
CLIP_VISION = "clip_vision_h.safetensors"
LORA_HIGH = "Wan22-A14B/lightx2v_high_noise_4step.safetensors"
LORA_LOW = "Wan22-A14B/lightx2v_low_noise_4step.safetensors"


def _resolve(model_list, want, kind):
    if want in model_list:
        return want
    for x in model_list:
        if os.path.basename(x) == os.path.basename(want) or os.path.basename(want) in x:
            return x
    raise RuntimeError(f"{kind} not found: {want} (have {model_list})")


def upload_image(c, path):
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
    req = urllib.request.Request(
        c.base + "/upload/image", data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode()).get("name", fn)


def build_workflow(img, prompt, neg, w, h, length, steps, seed, cfg=1.0, shift=8.0,
                   sampler="euler", scheduler="simple",
                   lora_high=LORA_HIGH, lora_low=LORA_LOW, lora_strength=1.0,
                   unet_high=UNET_HIGH, unet_low=UNET_LOW,
                   te=TE, vae_name=VAE, clip_vision=CLIP_VISION,
                   split_step=None, filename_prefix="wan22_a14b/i2v", **_ignored):
    """构造双专家 A14B I2V 工作流。length 必须 4n+1。"""
    info = None
    try:
        info = _get("/object_info", timeout=60)
    except Exception:
        pass
    if info:
        unets = info.get("UNETLoader", {}).get("input", {}).get("required", {}).get("unet_name", [[]])[0]
        loras = info.get("LoraLoaderModelOnly", {}).get("input", {}).get("required", {}).get("lora_name", [[]])[0]
        clips = info.get("CLIPLoader", {}).get("input", {}).get("required", {}).get("clip_name", [[]])[0]
        vaes = info.get("VAELoader", {}).get("input", {}).get("required", {}).get("vae_name", [[]])[0]
        cvs = info.get("CLIPVisionLoader", {}).get("input", {}).get("required", {}).get("clip_name", [[]])[0]
        unet_high = _resolve(unets, unet_high, "unet_high")
        unet_low = _resolve(unets, unet_low, "unet_low")
        if lora_high:
            lora_high = _resolve(loras, lora_high, "lora_high")
        if lora_low:
            lora_low = _resolve(loras, lora_low, "lora_low")
        te = _resolve(clips, te, "te")
        vae_name = _resolve(vaes, vae_name, "vae")
        clip_vision = _resolve(cvs, clip_vision, "clip_vision")
    steps = int(steps)
    split = int(split_step) if split_step is not None else max(1, steps // 2)
    wf = {}
    c = [0]

    def nid():
        c[0] += 1
        return str(c[0])

    def expert(unet_name, lora_name):
        u = nid()
        wf[u] = {"class_type": "UNETLoader",
                 "inputs": {"unet_name": unet_name, "weight_dtype": "default"}}
        ms = nid()
        wf[ms] = {"class_type": "ModelSamplingSD3",
                  "inputs": {"shift": float(shift), "model": [u, 0]}}
        ref = [ms, 0]
        if lora_name:
            lo = nid()
            wf[lo] = {"class_type": "LoraLoaderModelOnly",
                      "inputs": {"lora_name": lora_name, "strength_model": float(lora_strength),
                                 "model": ref}}
            ref = [lo, 0]
        return ref

    high_ref = expert(unet_high, lora_high)
    low_ref = expert(unet_low, lora_low)

    cl = nid()
    wf[cl] = {"class_type": "CLIPLoader", "inputs": {"clip_name": te, "type": "wan"}}
    v = nid()
    wf[v] = {"class_type": "VAELoader", "inputs": {"vae_name": vae_name}}
    li = nid()
    wf[li] = {"class_type": "LoadImage", "inputs": {"image": img}}
    # Wan I2V 需要 CLIP vision 条件（clip_vision_h）
    cvl = nid()
    wf[cvl] = {"class_type": "CLIPVisionLoader", "inputs": {"clip_name": clip_vision}}
    cve = nid()
    wf[cve] = {"class_type": "CLIPVisionEncode",
               "inputs": {"clip_vision": [cvl, 0], "image": [li, 0], "crop": "center"}}
    pos = nid()
    wf[pos] = {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": [cl, 0]}}
    negn = nid()
    wf[negn] = {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": [cl, 0]}}
    i2v = nid()
    wf[i2v] = {"class_type": "WanImageToVideo",
               "inputs": {"positive": [pos, 0], "negative": [negn, 0],
                          "vae": [v, 0], "width": int(w), "height": int(h),
                          "length": int(length), "batch_size": 1,
                          "clip_vision_output": [cve, 0], "start_image": [li, 0]}}
    ks1 = nid()
    wf[ks1] = {"class_type": "KSamplerAdvanced",
               "inputs": {"add_noise": "enable", "noise_seed": int(seed),
                          "steps": steps, "cfg": float(cfg),
                          "sampler_name": sampler or "euler",
                          "scheduler": scheduler or "simple",
                          "start_at_step": 0, "end_at_step": split,
                          "return_with_leftover_noise": "enable",
                          "model": high_ref,
                          "positive": [i2v, 0], "negative": [i2v, 1],
                          "latent_image": [i2v, 2]}}
    ks2 = nid()
    wf[ks2] = {"class_type": "KSamplerAdvanced",
               "inputs": {"add_noise": "disable", "noise_seed": int(seed),
                          "steps": steps, "cfg": float(cfg),
                          "sampler_name": sampler or "euler",
                          "scheduler": scheduler or "simple",
                          "start_at_step": split, "end_at_step": steps,
                          "return_with_leftover_noise": "disable",
                          "model": low_ref,
                          "positive": [i2v, 0], "negative": [i2v, 1],
                          "latent_image": [ks1, 0]}}
    dec = nid()
    wf[dec] = {"class_type": "VAEDecode", "inputs": {"samples": [ks2, 0], "vae": [v, 0]}}
    cv = nid()
    wf[cv] = {"class_type": "CreateVideo",
              "inputs": {"images": [dec, 0], "fps": float(FPS)}}
    sv = nid()
    wf[sv] = {"class_type": "SaveVideo",
              "inputs": {"video": [cv, 0], "filename_prefix": filename_prefix,
                         "format": "auto", "codec": "auto"}}
    return wf


def run(c, wf, timeout=7200):
    cid = str(uuid.uuid4())
    t0 = time.time()
    pid = _post("/prompt", {"prompt": wf, "client_id": cid})["prompt_id"]
    print(f"[wan22_a14b] queued {pid}", flush=True)
    while True:
        time.sleep(2)
        h = _get("/history/" + pid)
        if pid in h:
            st = h[pid].get("status", {})
            if st.get("status_str") == "error":
                raise RuntimeError("ComfyUI error: " + json.dumps(st, ensure_ascii=False)[:1500])
            outs = []
            for node_out in h[pid].get("outputs", {}).values():
                for key, val in node_out.items():
                    if isinstance(val, list):
                        for it in val:
                            if isinstance(it, dict) and it.get("filename"):
                                outs.append(it)
            if not outs:
                cand = glob.glob(os.path.join(COMFY_ROOT, "output", "wan22_a14b", "i2v*"))
                if cand:
                    newest = max(cand, key=os.path.getmtime)
                    rel = os.path.relpath(newest, os.path.join(COMFY_ROOT, "output"))
                    outs = [{"filename": os.path.basename(rel),
                             "subfolder": os.path.dirname(rel).replace("\\", "/"),
                             "type": "output"}]
            print(f"[wan22_a14b] done in {(time.time()-t0)/60:.1f} min", flush=True)
            return outs
        if time.time() - t0 > timeout:
            raise RuntimeError("timeout")


def to_mp4(src, out, fps=FPS):
    if src.lower().endswith(".mp4"):
        shutil.copyfile(src, out)
        return out
    cmd = [FFMPEG, "-y", "-loglevel", "error", "-i", src,
           "-vf", f"fps={fps},scale=trunc(iw/2)*2:trunc(ih/2)*2",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16",
           "-movflags", "+faststart", out]
    subprocess.run(cmd, check=True)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True)
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--neg", default="deformed hands, extra fingers, extra limbs, text, watermark, face distortion, flicker")
    ap.add_argument("--out", default=None)
    ap.add_argument("--size", default="1280x720")
    ap.add_argument("--frames", type=int, default=81)
    ap.add_argument("--steps", type=int, default=4)
    ap.add_argument("--cfg", type=float, default=1.0)
    ap.add_argument("--shift", type=float, default=8.0)
    ap.add_argument("--seed", type=int, default=-1)
    a = ap.parse_args()
    w, h = [int(x) for x in a.size.lower().split("x")]
    seed = a.seed if a.seed >= 0 else int.from_bytes(os.urandom(4), "big") & 0x7FFFFFFF
    out = a.out or os.path.splitext(a.image)[0] + "-a14b.mp4"
    c = ComfyClient()
    if not c.is_up():
        raise SystemExit("[err] ComfyUI 未启动；先启动 127.0.0.1:8188")
    img = upload_image(c, a.image)
    wf = build_workflow(img, a.prompt, a.neg, w, h, a.frames, a.steps, seed,
                        cfg=a.cfg, shift=a.shift)
    t0 = time.time()
    outs = run(c, wf)
    it = outs[-1]
    root = "output" if it.get("type") == "output" else "temp"
    src = os.path.join(COMFY_ROOT, root, it.get("subfolder", ""), it["filename"])
    to_mp4(src, out, fps=FPS)
    print(f"[wan22_a14b] OUT={out} ({os.path.getsize(out)/1e6:.1f}MB, {(time.time()-t0)/60:.1f}min)")


if __name__ == "__main__":
    main()
