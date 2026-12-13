# 上传到云服务器的文件清单

> 目标：把本机模型/素材，按云端期望的目录结构，一次性传到 `/mnt/workspace/`
> **代码不用传**（`git clone` 即可）。

---

## 0. 最快做法（推荐）

```powershell
# 在本机执行：生成一个"已排好目录"的上传包（用硬链接，不占额外空间）
cd E:\AI\pipelines\autovideo
powershell -ExecutionPolicy Bypass -File deploy\upload_to_cloud.ps1

# 产物：E:\cloud_upload\  （结构已经是云端的 /mnt/workspace 结构）
```

然后把 `E:\cloud_upload` 整个上传：
- **OSS**：`ossutil cp -r E:\cloud_upload oss://你的bucket/av/`
- 或 **JupyterLab 上传 / scp**：`scp -r E:\cloud_upload\* root@实例:/mnt/workspace/`

---

## 1. 模型清单（必传，约 37 GB）

| # | 本机路径 | 云端目标（相对 /mnt/workspace） | 大小 |
|---|---|---|---|
| 1 | `E:\ComfyUI\ComfyUI\models\checkpoints\Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors` | `models/comfyui/checkpoints/` | 6.6G |
| 2 | `E:\ComfyUI\models_extra\diffusion_models\Wan2_1-I2V-14B-480P_fp8_e4m3fn.safetensors` | `models/comfyui/diffusion_models/` | 15.8G |
| 3 | `E:\ComfyUI\models_extra\text_encoders\umt5_xxl_fp8_e4m3fn_scaled.safetensors` | `models/comfyui/text_encoders/` | 6.3G |
| 4 | `E:\ComfyUI\models_extra\clip_vision\clip_vision_h.safetensors` | `models/comfyui/clip_vision/` | 1.2G |
| 5 | `E:\ComfyUI\models_extra\loras\Lightx2v\lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors` | `models/comfyui/loras/Lightx2v/`（**保留 Lightx2v 子目录**） | 704M |
| 6 | `E:\sd-webui-aki-v4.10\models\VAE\wan_2.1_vae.safetensors` | `models/comfyui/vae/` | 242M |
| 7 | `E:\sd-webui-aki-v4.10\models\RealESRGAN\RealESRGAN_x4plus.pth` | `models/comfyui/upscale_models/` | 64M |
| 8 | `E:\sd-webui-aki-v4.10\models\RealESRGAN\RealESRGAN_x2plus.pth` | `models/comfyui/upscale_models/` | 64M |
| 9 | `E:\ComfyUI\ComfyUI\models\ipadapter\ip-adapter-faceid-plusv2_sdxl.bin` | `models/comfyui/ipadapter/` | 1.4G |
| 10 | `E:\ComfyUI\ComfyUI\models\loras\ip-adapter-faceid-plusv2_sdxl_lora.safetensors` | `models/comfyui/loras/` | 355M |
| 11 | `E:\sd-webui-aki-v4.10\models\CLIP_vision\CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors` | `models/comfyui/clip_vision/` | 3.7G |
| 12 | `E:\ComfyUI\ComfyUI\models\insightface\models\buffalo_l\*.onnx` | `models/comfyui/insightface/models/buffalo_l/` | ~320M |
| 13 | `E:\sd-webui-aki-v4.10\models\GFPGAN\GFPGANv1.4.pth` | `models/GFPGAN/` | 332M |

**小计 ≈ 37 GB**

## 2. LatentSync 权重（按需）

| # | 本机路径 | 云端目标 | 大小 | 说明 |
|---|---|---|---|---|
| 14 | `E:\AI\engines\LatentSync\checkpoints\latentsync_unet.pt` | `models/LatentSync/` | 4.8G | 这是 **1.5**（256）。上传作降级备份 |
| 15 | `E:\AI\engines\LatentSync\checkpoints\whisper\tiny.pt` | `models/LatentSync/whisper/` | 72M | 必需 |

> **1.6（512，根治嘴糊）本地没有**，需在云端下载（约 5G）：
> `python deploy/fetch_models.py --group latentsync16 --root /mnt/workspace/models`

## 3. 项目素材（小，建议传）

| # | 本机路径 | 云端目标 | 说明 |
|---|---|---|---|
| 16 | `E:\AI\projects\shortdrama\jiuqu-tequ\series.json` | `data/projects/shortdrama/jiuqu-tequ/` | 角色/场景定义（含 voice/seed） |
| 17 | `E:\AI\projects\shortdrama\jiuqu-tequ\ref\` | 同上 `ref/` | FaceID 参考人脸 |
| 18 | `E:\AI\projects\shortdrama\jiuqu-tequ\ep02\shots.json` | 同上 `ep02/` | 已验证的剧本模板 |
| 19 | `E:\AI\assets\sfx\` | `assets/sfx/` | 音效素材 |
| 20 | `E:\whiteboard\tools\voice-presets.json` | `whiteboard/tools/` | 音色预设（如存在） |

## 4. 不用传

| 内容 | 原因 |
|---|---|
| `tools/*.py`、`src/`、`package.json` | `git clone` 拉最新 |
| `node_modules/`、`.venv/` | 云端各自安装 |
| `public/images`、`clips`、`out` | 产物，云端重跑生成 |
| `__pycache__`、`_tmp` | 临时垃圾 |

---

## 5. 传完在云端做的三件事

```bash
# ① 校验大小（对照上表，差 >20% 视为损坏）
du -sh /mnt/workspace/models/*

# ② 建路径映射（让 ComfyUI 认 /mnt/workspace/models/comfyui）
cat > /mnt/workspace/ComfyUI/ComfyUI/extra_model_paths.yaml <<'EOF'
av:
  base_path: /mnt/workspace/models/comfyui
  checkpoints: checkpoints
  diffusion_models: diffusion_models
  text_encoders: text_encoders
  clip_vision: clip_vision
  vae: vae
  loras: loras
  upscale_models: upscale_models
  ipadapter: ipadapter
EOF

# ③ 确认文件名与代码一致（这几处改名会直接报错）
ls /mnt/workspace/models/comfyui/loras/Lightx2v/
ls /mnt/workspace/models/comfyui/diffusion_models/
```

**必须完全一致的 4 个文件名**：
- `Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors`
- `Wan2_1-I2V-14B-480P_fp8_e4m3fn.safetensors`
- `umt5_xxl_fp8_e4m3fn_scaled.safetensors`
- `wan_2.1_vae.safetensors`
- `lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors`（在 `loras/Lightx2v/` 下）

---

## 6. 流量与费用提醒

| 方式 | 费用 | 耗时（40G） |
|---|---|---|
| 本机 → OSS（上传） | **免费**（入方向） | 家宽 20Mbps ≈ 4.5h |
| OSS → DSW（内网） | **免费** | 几分钟 |
| DSW 直接公网下载 | **¥0.8/GB ≈ ¥32** | ~1h |

**建议**：只传一次 → 放 OSS 或 `/mnt/workspace`（持久盘）→ 以后开机直接复用，别再下。
