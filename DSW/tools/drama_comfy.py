#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""P5 drama_anime 共享 ComfyUI 客户端 / 模型解析 / 服务生命周期。

只依赖标准库 + requests-free urllib；产物通过 /view 下载到指定路径。
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
REPO = ROOT.parent
BASE = os.environ.get("COMFY_URL", "http://127.0.0.1:8188")
COMFY_ROOT = os.environ.get("COMFY_DIR") or os.environ.get("COMFY_ROOT") or "/opt/ComfyUI/ComfyUI"
COMFY_PY = os.environ.get("COMFY_PY") or sys.executable


def load_env(force=False):
    """把仓库 .env 读进 os.environ（已有环境变量不覆盖）。"""
    envp = REPO / ".env"
    if not envp.is_file():
        return
    for line in envp.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if force or k not in os.environ:
            os.environ[k] = v


load_env()


def _base():
    return os.environ.get("COMFY_URL", BASE).rstrip("/")


def log(m):
    print(f"[comfy {time.strftime('%H:%M:%S')}] {m}", flush=True)


def _get(path, timeout=60):
    with urllib.request.urlopen(_base() + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _post(path, payload, timeout=120):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(_base() + path, data=data,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "replace")
        except Exception:
            body = ""
        raise RuntimeError(f"ComfyUI HTTP {e.code} {path}: {body[:2000]}") from e


def is_up(timeout=3):
    try:
        with urllib.request.urlopen(_base() + "/system_stats", timeout=timeout):
            return True
    except Exception:
        return False


def ensure_server(lowvram=False, disable_dynamic_vram=False, wait=180, extra_args=None, force_restart=False):
    """启动 ComfyUI（必要时先杀掉旧进程切换 flag）。"""
    if is_up():
        if not force_restart:
            return True
        kill_server()
    argv = [COMFY_PY, "main.py", "--listen", "127.0.0.1", "--port", "8188"]
    if lowvram:
        argv.append("--lowvram")
    if disable_dynamic_vram:
        argv.append("--disable-dynamic-vram")
    if extra_args:
        argv += list(extra_args)
    root = os.environ.get("COMFY_DIR") or COMFY_ROOT
    logf = open(os.path.join(os.path.dirname(root), "comfy-server.log"), "ab")
    log("启动 ComfyUI: " + " ".join(argv[1:]))
    subprocess.Popen(argv, cwd=root, stdout=logf, stderr=subprocess.STDOUT,
                     start_new_session=True,
                     env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    t0 = time.time()
    while time.time() - t0 < wait:
        time.sleep(2)
        if is_up():
            log(f"ComfyUI 就绪 {time.time()-t0:.1f}s")
            return True
    raise RuntimeError("ComfyUI 启动超时")


def kill_server():
    out = subprocess.run(["pgrep", "-f", r"ComfyUI/main\.py|main\.py --listen"],
                         capture_output=True, text=True).stdout
    pids = [x for x in out.split() if x.isdigit() and int(x) != os.getpid()]
    for pid in pids:
        try:
            os.kill(int(pid), 9)
        except Exception:
            pass
    if pids:
        log("已关闭 ComfyUI PID: " + ",".join(pids))
    time.sleep(2)


def info():
    return _get("/object_info", timeout=120)


def model_list(node, field):
    try:
        return list(info()[node]["input"]["required"][field][0])
    except Exception:
        return []


def upload_image(path, name=None):
    """上传本地图片到 ComfyUI，返回 LoadImage 可用名字（subfolder/name）。"""
    path = Path(path)
    boundary = "----Drama" + uuid.uuid4().hex
    fn = name or path.name
    data = path.read_bytes()
    body = b""
    body += f"--{boundary}\r\n".encode()
    body += f'Content-Disposition: form-data; name="image"; filename="{fn}"\r\n'.encode()
    body += b"Content-Type: application/octet-stream\r\n\r\n" + data + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    req = urllib.request.Request(_base() + "/upload/image", data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=120) as r:
        res = json.loads(r.read().decode("utf-8"))
    nm = res.get("name", fn)
    sub = res.get("subfolder") or ""
    return f"{sub}/{nm}" if sub else nm


def fetch_output(item, dest):
    """从 /view 下载 ComfyUI 输出到 dest。"""
    q = urllib.parse.urlencode({
        "filename": item["filename"],
        "subfolder": item.get("subfolder", ""),
        "type": item.get("type", "output"),
    })
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(_base() + "/view?" + q, timeout=300) as r:
        data = r.read()
    tmp = dest.with_suffix(dest.suffix + ".part")
    tmp.write_bytes(data)
    tmp.replace(dest)
    return dest


def run_workflow(wf, timeout=1800, dest=None, poll=1.0):
    """提交 workflow，阻塞直到完成；返回 outputs 列表；dest 给定时下载第一张图/视频。"""
    cid = str(uuid.uuid4())
    t0 = time.time()
    res = _post("/prompt", {"prompt": wf, "client_id": cid})
    pid = res.get("prompt_id")
    if not pid:
        raise RuntimeError("提交失败: %s" % json.dumps(res, ensure_ascii=False)[:500])
    log(f"queued {pid}")
    while True:
        time.sleep(poll)
        try:
            h = _get("/history/" + pid)
        except Exception:
            continue
        if pid not in h:
            if time.time() - t0 > timeout:
                raise RuntimeError(f"ComfyUI 超时 {timeout}s pid={pid}")
            continue
        entry = h[pid]
        st = entry.get("status", {})
        if st.get("status_str") == "error":
            raise RuntimeError("ComfyUI error: " + json.dumps(st, ensure_ascii=False)[:1500])
        if not st.get("completed", True) and st.get("status_str") == "running":
            continue
        outs = []
        for node_out in (entry.get("outputs") or {}).values():
            for val in node_out.values():
                if isinstance(val, list):
                    for it in val:
                        if isinstance(it, dict) and it.get("filename"):
                            outs.append(it)
        if outs:
            log(f"done {time.time()-t0:.1f}s")
            if dest is not None:
                fetch_output(outs[0], dest)
            return outs, time.time() - t0
        if time.time() - t0 > timeout:
            raise RuntimeError("ComfyUI 无输出且超时")
        if st.get("completed"):
            raise RuntimeError("ComfyUI 完成但无输出文件")


# ---------- 模型解析 ----------
# 文件名以 T3 实际下载为准；若不存在则做模糊匹配并给出明确报错
SD_CKPT_MAP = {
    "illustrious_xl": "Illustrious-XL-v2.0.safetensors",
    "illustrious-xl": "Illustrious-XL-v2.0.safetensors",
    "illustrious": "Illustrious-XL-v2.0.safetensors",
}
STYLE_LORA_MAP = {
    "guoman_style_v1.safetensors": "GuoFengChaHua_sdxl.safetensors",
    "guoman": "GuoFengChaHua_sdxl.safetensors",
    "guofeng": "GuoFengChaHua_sdxl.safetensors",
}
IPADAPTER_NAME = "ip-adapter-plus_sdxl_vit-h.safetensors"
CLIP_VISION_NAME = "CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors"
CONTROLNET_DEPTH = "controlnet-depth-sdxl-1.0-fp16.safetensors"
CONTROLNET_OPENPOSE = "controlnet-openpose-sdxl-1.0.safetensors"
WAN_VAE = "wan2.2_vae.safetensors"
WAN_TE = "umt5_xxl_fp8_e4m3fn_scaled.safetensors"
WAN_CLIP_VISION = "clip_vision_h.safetensors"
WAN_A14B_HIGH = "wan2.2_i2v_high_noise_14B_fp8_e4m3fn.safetensors"
WAN_A14B_LOW = "wan2.2_i2v_low_noise_14B_fp8_e4m3fn.safetensors"
WAN_LORA_HIGH = "lightx2v_high_noise_4step.safetensors"
WAN_LORA_LOW = "lightx2v_low_noise_4step.safetensors"


def resolve_checkpoint(name=None):
    name = name or os.environ.get("SD_CKPT") or "illustrious_xl"
    want = SD_CKPT_MAP.get(name.lower(), name)
    have = model_list("CheckpointLoaderSimple", "ckpt_name")
    if want in have:
        return want
    # 路径直接存在
    if Path(name).is_file():
        return name
    cands = [h for h in have if Path(h).name.lower() == Path(want).name.lower()]
    if cands:
        return cands[0]
    stem = Path(want).stem.lower()[:10]
    cands = [h for h in have if stem in h.lower()]
    if cands:
        return cands[0]
    raise RuntimeError(f"SD checkpoint not found: {want} (have: {have})")


def ensure_lora_visible(path, loras_root=None):
    """ComfyUI 只能按 loras 目录内相对名加载 LoRA；外部文件建软链到 loras/_drama/。"""
    if not path:
        return ""
    p = Path(path)
    if not p.is_absolute():
        # 已是 ComfyUI loras 内的相对名？
        loras_root = Path(loras_root or os.path.join(os.environ.get("AV_MODELS", "/mnt/workspace/models"), "comfyui", "loras"))
        cand = loras_root / p
        if cand.exists():
            return str(p).replace("\\", "/")
        return str(p).replace("\\", "/")
    if not p.exists():
        raise FileNotFoundError(f"LoRA not found: {p}")
    loras_root = Path(loras_root or os.path.join(os.environ.get("AV_MODELS", "/mnt/workspace/models"), "comfyui", "loras"))
    d = loras_root / "_drama"
    d.mkdir(parents=True, exist_ok=True)
    lnk = d / p.name
    if lnk.is_symlink():
        try:
            if lnk.resolve() == p.resolve():
                return f"_drama/{p.name}"
        except Exception:
            pass
        lnk.unlink()
    elif lnk.exists():
        if lnk.resolve() == p.resolve():
            return f"_drama/{p.name}"
        # 同名不同文件：加前缀避免覆盖
        lnk = d / (p.parent.name + "_" + p.name)
        if lnk.exists() or lnk.is_symlink():
            return f"_drama/{lnk.name}"
    try:
        lnk.symlink_to(p.resolve())
    except FileExistsError:
        pass
    return f"_drama/{lnk.name}"


def resolve_style_lora(name=None):
    """style lora：env SD_STYLE_LORA > style.json.lora；返回 ComfyUI 可加载名，无则空。"""
    name = name if name is not None else (os.environ.get("SD_STYLE_LORA") or "")
    if not name:
        return ""
    mapped = STYLE_LORA_MAP.get(str(name).lower(), name)
    if Path(mapped).is_absolute() and Path(mapped).is_file():
        return ensure_lora_visible(mapped)
    loras = model_list("LoraLoader", "lora_name")
    if mapped in loras:
        return mapped
    stem = Path(mapped).stem.lower()
    cands = [x for x in loras if stem in x.lower()]
    if cands:
        return cands[0]
    # 环境里给了名字但文件尚缺：不静默失败，显式报错
    raise RuntimeError(f"style LoRA not found in ComfyUI loras: {mapped} (have {len(loras)} loras)")


def resolve_ipadapter():
    have = model_list("IPAdapterModelLoader", "ipadapter_file")
    if IPADAPTER_NAME in have:
        return IPADAPTER_NAME
    cands = [x for x in have if "plus" in x.lower() and "sdxl" in x.lower() and "vit-h" in x.lower()]
    if cands:
        return cands[0]
    raise RuntimeError(f"IP-Adapter Plus SDXL not found: {IPADAPTER_NAME} (have {have})")


def resolve_clip_vision(wan=False):
    have = model_list("CLIPVisionLoader", "clip_name")
    want = WAN_CLIP_VISION if wan else CLIP_VISION_NAME
    if want in have:
        return want
    cands = [x for x in have if Path(x).name.lower() == want.lower()]
    if cands:
        return cands[0]
    if wan:
        # clip_vision_h 与 CLIP-ViT-H 同架构（都是 ViT-H/14），若精确文件缺失可回退
        cands = [x for x in have if "clip_vision_h" in x.lower() or "vit-h" in x.lower()]
        if cands:
            return cands[0]
    raise RuntimeError(f"clip vision not found: {want} (have {have})")


def resolve_controlnet(kind):
    field = "control_net_name"
    have = model_list("ControlNetLoader", field)
    want = CONTROLNET_DEPTH if kind == "depth" else CONTROLNET_OPENPOSE
    if want in have:
        return want
    cands = [x for x in have if kind in x.lower()]
    if cands:
        return cands[0]
    raise RuntimeError(f"ControlNet {kind} not found: {want} (have {have})")


def resolve_wan_model(name):
    have = model_list("UNETLoader", "unet_name")
    if name in have:
        return name
    cands = [x for x in have if Path(x).name == name or name in x]
    if cands:
        return cands[0]
    raise RuntimeError(f"Wan model not found: {name} (have {have})")


def resolve_wan_clip():
    have = model_list("CLIPLoader", "clip_name")
    if WAN_TE in have:
        return WAN_TE
    cands = [x for x in have if "umt5" in x.lower()]
    if cands:
        return cands[0]
    raise RuntimeError(f"Wan text encoder not found: {WAN_TE} (have {have})")


def resolve_wan_vae():
    have = model_list("VAELoader", "vae_name")
    if WAN_VAE in have:
        return WAN_VAE
    cands = [x for x in have if "wan2.2" in x.lower() and "vae" in x.lower()]
    if cands:
        return cands[0]
    raise RuntimeError(f"Wan VAE not found: {WAN_VAE} (have {have})")


def resolve_wan_lora(name):
    have = model_list("LoraLoaderModelOnly", "lora_name")
    if name in have:
        return name
    cands = [x for x in have if Path(x).name == name or name in x]
    if cands:
        return cands[0]
    raise RuntimeError(f"Wan LoRA not found: {name} (have {have})")


if __name__ == "__main__":
    print("COMFY_URL=", _base(), "up=", is_up())
    if is_up():
        print("checkpoints:", model_list("CheckpointLoaderSimple", "ckpt_name"))
        print("unets:", model_list("UNETLoader", "unet_name"))
