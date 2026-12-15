# -*- coding: utf-8 -*-
"""Wan2.2 TI2V-5B (fp16, ComfyUI native) — 图生视频。

与 wan21_i2v.py 保持同一套接口，供 i2v_gen.py / i2v_wan22_batch.py 调用：
    upload_image(c, path)
    build_workflow(img, prompt, neg, w, h, length, steps, seed, cfg=1.0, shift=8.0,
                   lora=None, lora_strength=1.0, sampler="uni_pc", decode_mode="normal")
    run(c, wf)

Wan2.2 5B 使用 Wan22ImageToVideoLatent（只出 LATENT，不需要 CLIPVision），
VAE 是独立的 wan2.2_vae.safetensors。decode_mode 兼容旧参数，但这里统一在
ComfyUI 图内解码（23G A10 够用，且省去独立的 decode_latent.py）。
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
import uuid

_here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_here, "_vendor"))
from comfy_client import ComfyClient, _get, _post, COMFY_ROOT  # noqa: E402

FFMPEG = os.environ.get("FFMPEG") or "ffmpeg"
UNET = "wan2.2_ti2v_5B_fp16.safetensors"
TE = "umt5_xxl_fp8_e4m3fn_scaled.safetensors"
VAE = "wan2.2_vae.safetensors"
FPS = 24

NEG = ("色调艳丽, 过曝, 静态, 细节模糊不清, 字幕, 风格, 作品, 画作, 画面, 静止, "
       "整体发灰, 最差质量, 低质量, JPEG压缩残留, 丑陋的, 残缺的, 多余的手指, "
       "画得不好的手部, 画得不好的脸部, 畸形的, 毁容的, 形态畸形的肢体, 手指融合, "
       "静止不动的画面, 杂乱的背景, 三条腿, 背景人很多, 倒着走, "
       # 短剧一致性：Seedance 样例里「脸不变、服装不变、口型对上台词」是硬要求
       "人物变脸, 五官漂移, 左右脸不对称, 服装变化, 衣服变色, 发型变化, "
       "口型与台词不同步, 嘴部扭曲, 多张嘴, 画面闪烁, 鬼影, 重影, 人物分身, "
       # 文字道具：Wan 画小字会糊成乱码，宁可少字也别画错字
       "乱码文字, 密集小字, 扭曲的文字, 错别字, "
       # 物理连续性：用户明确点名的穿墙、家具/道具凭空出现、手上多东西
       "新增人物, 凭空出现的人物, 家具凭空出现, 道具凭空出现, 手中多出物体, "
       "人物穿墙, 穿过栏杆, 穿过墙体, 物体突然出现, 物体突然消失")


def upload_image(c, path):
    """上传首帧到 ComfyUI input/，返回服务器端文件名。"""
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
                   lora=None, lora_strength=1.0, sampler="uni_pc",
                   decode_mode="normal", end_img=None, **_ignored):
    """Wan2.2 TI2V-5B 原生工作流。

    length 必须是 4n+1（Wan 的 latent 时间压缩比 4）。
    decode_mode 仅为兼容旧调用方保留；当前始终在 ComfyUI 内 VAEDecode。
    """
    wf = {}

    def nid():
        nid.c = getattr(nid, "c", 0) + 1
        return str(nid.c)

    u = nid()
    wf[u] = {"class_type": "UNETLoader",
             "inputs": {"unet_name": UNET, "weight_dtype": "default"}}
    ms = nid()
    wf[ms] = {"class_type": "ModelSamplingSD3",
              "inputs": {"shift": shift, "model": [u, 0]}}
    if lora:
        lo = nid()
        wf[lo] = {"class_type": "LoraLoaderModelOnly",
                  "inputs": {"lora_name": lora, "strength_model": lora_strength,
                             "model": [ms, 0]}}
        model_ref = [lo, 0]
    else:
        model_ref = [ms, 0]

    cl = nid()
    wf[cl] = {"class_type": "CLIPLoader",
              "inputs": {"clip_name": TE, "type": "wan"}}
    v = nid()
    wf[v] = {"class_type": "VAELoader", "inputs": {"vae_name": VAE}}
    li = nid()
    wf[li] = {"class_type": "LoadImage", "inputs": {"image": img}}
    end_li = None
    if end_img:
        end_li = nid()
        wf[end_li] = {"class_type": "LoadImage", "inputs": {"image": end_img}}
    pos = nid()
    wf[pos] = {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": [cl, 0]}}
    negn = nid()
    wf[negn] = {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": [cl, 0]}}

    i2v = nid()
    if end_li is not None:
        # 首尾帧：Wan2.2 TI2V-5B 是 48 通道 latent + noise_mask 条件化，
        # 自定义节点把首/尾帧分别写进 latent 第 0 帧和最后一帧并置 mask=0。
        wf[i2v] = {"class_type": "Wan22FirstLastFrameToVideo",
                   "inputs": {"vae": [v, 0], "width": w, "height": h, "length": length,
                              "batch_size": 1, "start_image": [li, 0],
                              "end_image": [end_li, 0]}}
    else:
        wf[i2v] = {"class_type": "Wan22ImageToVideoLatent",
                   "inputs": {"vae": [v, 0], "width": w, "height": h, "length": length,
                              "batch_size": 1, "start_image": [li, 0]}}
    ks = nid()
    wf[ks] = {"class_type": "KSampler",
              "inputs": {"seed": seed, "steps": steps, "cfg": cfg,
                         "sampler_name": sampler or "uni_pc", "scheduler": "simple",
                         "denoise": 1.0, "model": model_ref,
                         "positive": [pos, 0], "negative": [negn, 0],
                         "latent_image": [i2v, 0]}}
    dec = nid()
    wf[dec] = {"class_type": "VAEDecode", "inputs": {"samples": [ks, 0], "vae": [v, 0]}}

    info = None
    try:
        info = _get("/object_info", timeout=120)
    except Exception:
        pass
    if info and "SaveVideo" in info:
        cvn = nid()
        wf[cvn] = {"class_type": "CreateVideo",
                   "inputs": {"images": [dec, 0], "fps": float(FPS)}}
        sv = nid()
        wf[sv] = {"class_type": "SaveVideo",
                  "inputs": {"video": [cvn, 0], "filename_prefix": "wan22/i2v",
                             "format": "auto", "codec": "auto"}}
    else:
        sw = nid()
        wf[sw] = {"class_type": "SaveAnimatedWEBP",
                  "inputs": {"images": [dec, 0], "filename_prefix": "wan22/i2v",
                             "fps": FPS, "lossless": False, "quality": 90,
                             "method": "default"}}
    return wf


def run(c, wf, timeout=7200):
    cid = str(uuid.uuid4())
    t0 = time.time()
    pid = _post("/prompt", {"prompt": wf, "client_id": cid})["prompt_id"]
    print(f"[wan22] queued {pid}", flush=True)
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
                cand = glob.glob(os.path.join(COMFY_ROOT, "output", "wan22", "i2v*"))
                if cand:
                    newest = max(cand, key=os.path.getmtime)
                    rel = os.path.relpath(newest, os.path.join(COMFY_ROOT, "output"))
                    outs = [{"filename": os.path.basename(rel),
                             "subfolder": os.path.dirname(rel).replace("\\", "/"),
                             "type": "output"}]
            print(f"[wan22] done in {(time.time()-t0)/60:.1f} min", flush=True)
            return outs
        if time.time() - t0 > timeout:
            raise RuntimeError("timeout")


def to_mp4(src, out, fps=FPS):
    if src.lower().endswith(".mp4"):
        import shutil
        shutil.copyfile(src, out)
        return out
    cmd = [FFMPEG, "-y", "-loglevel", "error", "-i", src,
           "-vf", f"fps={fps},scale=trunc(iw/2)*2:trunc(ih/2)*2",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18",
           "-movflags", "+faststart", out]
    subprocess.run(cmd, check=True)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True)
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--neg", default=NEG)
    ap.add_argument("--out", default=None)
    ap.add_argument("--size", default="1280x704")
    ap.add_argument("--frames", type=int, default=49)
    ap.add_argument("--steps", type=int, default=4)
    ap.add_argument("--cfg", type=float, default=1.0)
    ap.add_argument("--shift", type=float, default=8.0)
    ap.add_argument("--seed", type=int, default=-1)
    ap.add_argument("--lora", default="Wan22-Turbo/Wan22_TI2V_5B_Turbo_lora_rank_64_fp16.safetensors")
    args = ap.parse_args()

    w, h = [int(x) for x in args.size.lower().split("x")]
    seed = args.seed if args.seed >= 0 else int.from_bytes(os.urandom(4), "big") & 0x7FFFFFFF
    out = args.out or os.path.splitext(args.image)[0] + "-wan22.mp4"

    c = ComfyClient()
    if not c.is_up():
        raise SystemExit("[err] ComfyUI 未启动；先启动 127.0.0.1:8188")
    img = upload_image(c, args.image)
    wf = build_workflow(img, args.prompt, args.neg, w, h, args.frames,
                        args.steps, seed, cfg=args.cfg, shift=args.shift,
                        lora=args.lora)
    t0 = time.time()
    outs = run(c, wf)
    it = outs[-1]
    root = "output" if it.get("type") == "output" else "temp"
    src = os.path.join(COMFY_ROOT, root, it.get("subfolder", ""), it["filename"])
    to_mp4(src, out, fps=FPS)
    print(f"[wan22] OUT={out} ({os.path.getsize(out)/1e6:.1f}MB, {(time.time()-t0)/60:.1f}min)", flush=True)


if __name__ == "__main__":
    main()
