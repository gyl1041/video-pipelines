#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 ModelScope 模型清单（rel|bytes|sha256|url|note）。
所有 URL 用 API 端点（实测比 resolve 快 ~100 倍）。
"""
import json
import sys
import urllib.parse
import urllib.request

API = "https://modelscope.cn/api/v1/models/{repo}/repo/files?Revision=master&Root={root}"
DL = "https://modelscope.cn/api/v1/models/{repo}/repo?Revision=master&FilePath={path}"

# (repo, Root 目录, 远程文件名, 本地相对路径, 说明)
SPECS = [
    ("RunDiffusion/Juggernaut-XL-v9", "",
     "Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors",
     "comfyui/checkpoints/Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors", "SDXL写实底模"),
    ("Comfy-Org/Wan_2.2_ComfyUI_repackaged", "split_files/diffusion_models",
     "wan2.2_ti2v_5B_fp16.safetensors",
     "comfyui/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors", "Wan2.2 TI2V-5B fp16"),
    ("Comfy-Org/Wan_2.1_ComfyUI_repackaged", "split_files/text_encoders",
     "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
     "comfyui/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors", "umt5文本编码"),
    ("Comfy-Org/Wan_2.2_ComfyUI_repackaged", "split_files/vae",
     "wan2.2_vae.safetensors",
     "comfyui/vae/wan2.2_vae.safetensors", "Wan2.2 VAE"),
    # Wan2.2 TI2V 不再需要 CLIPVision（Wan22ImageToVideoLatent 只要首帧）。
    # 4 步 Turbo LoRA 不在 ModelScope，走 hf-mirror：
    #   hf-mirror.com/Kijai/WanVideo_comfy/resolve/main/LoRAs/Wan22-Turbo/
    #   Wan22_TI2V_5B_Turbo_lora_rank_64_fp16.safetensors
    # 生成完清单后手动追加该行（见 deploy/models.manifest）。
    ("ai-forever/Real-ESRGAN", "",
     "RealESRGAN_x4.pth",
     "comfyui/upscale_models/RealESRGAN_x4plus.pth", "超分x4"),
    ("ai-forever/Real-ESRGAN", "",
     "RealESRGAN_x2.pth",
     "comfyui/upscale_models/RealESRGAN_x2plus.pth", "超分x2"),
    ("guaidao/IP-Adapter-FaceID", "",
     "ip-adapter-faceid-plusv2_sdxl.bin",
     "comfyui/ipadapter/ip-adapter-faceid-plusv2_sdxl.bin", "FaceID主体"),
    ("guaidao/IP-Adapter-FaceID", "",
     "ip-adapter-faceid-plusv2_sdxl_lora.safetensors",
     "comfyui/loras/ip-adapter-faceid-plusv2_sdxl_lora.safetensors", "FaceID LoRA"),
    ("AI-ModelScope/IP-Adapter", "models/image_encoder",
     "model.safetensors",
     "comfyui/clip_vision/CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors", "IPAdapter图像编码器"),
    ("muse/GFPGANv1.4", "",
     "GFPGANv1.4.pth",
     "GFPGAN/GFPGANv1.4.pth", "GFPGAN修脸"),
    ("bytedance-community/LatentSync-1.6", "",
     "latentsync_unet.pt",
     "LatentSync/latentsync_unet.pt", "LatentSync1.6 unet"),
    ("bytedance-community/LatentSync-1.6", "whisper",
     "tiny.pt",
     "LatentSync/whisper/tiny.pt", "whisper tiny"),
    ("stabilityai/sd-vae-ft-mse", "",
     "diffusion_pytorch_model.safetensors",
     "LatentSync/sd-vae-ft-mse/diffusion_pytorch_model.safetensors", "sd-vae-ft-mse"),
    ("stabilityai/sd-vae-ft-mse", "",
     "config.json",
     "LatentSync/sd-vae-ft-mse/config.json", "sd-vae config"),
    ("fireicewolf/buffalo_l", "",
     "det_10g.onnx",
     "insightface/buffalo_l/det_10g.onnx", "buffalo_l det"),
    ("fireicewolf/buffalo_l", "",
     "2d106det.onnx",
     "insightface/buffalo_l/2d106det.onnx", "buffalo_l 106pts"),
    ("fireicewolf/buffalo_l", "",
     "genderage.onnx",
     "insightface/buffalo_l/genderage.onnx", "buffalo_l genderage"),
    ("fireicewolf/buffalo_l", "",
     "w600k_r50.onnx",
     "insightface/buffalo_l/w600k_r50.onnx", "buffalo_l recog"),
    ("fireicewolf/buffalo_l", "",
     "1k3d68.onnx",
     "insightface/buffalo_l/1k3d68.onnx", "buffalo_l 3d68"),
]


def listing(repo, root):
    url = API.format(repo=repo, root=urllib.parse.quote(root))
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        d = json.loads(r.read().decode())
    return (d.get("Data") or {}).get("Files") or []


def main():
    cache = {}
    out = []
    for repo, root, rname, rel, note in SPECS:
        key = (repo, root)
        if key not in cache:
            cache[key] = listing(repo, root)
        hit = None
        for f in cache[key]:
            # 目录列表接口返回的 Path 可能带 root 前缀，按结尾匹配
            if f.get("Path") == rname or f.get("Path", "").endswith("/" + rname) or f.get("Path") == root + "/" + rname:
                hit = f
                break
        if not hit:
            print(f"[err] 清单里找不到 {repo}/{rname}", file=sys.stderr)
            continue
        full = f"{root}/{rname}" if root else rname
        url = DL.format(repo=repo, path=urllib.parse.quote(full))
        out.append("|".join([rel, str(hit["Size"]), hit.get("Sha256") or "", url, note]))
    print("\n".join(out))


if __name__ == "__main__":
    main()
