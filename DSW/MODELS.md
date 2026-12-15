# DSW 模型总清单（33 文件 / 82,279,096,985 B = 76.6 GiB）

> 唯一真源：`deploy/models.manifest`（格式 `rel|bytes|sha256|url|note`，每行一个文件）。
> 下载/续传/校验脚本：`deploy/fetch_models_ms.sh`（`WORK=/mnt/workspace`，默认落盘到 `$WORK/models`）。
> 环境与一键部署流程见 [README.md](README.md)；工具与参数见 [PIPELINE_AND_PARAMS.md](PIPELINE_AND_PARAMS.md)。
>
> 说明：
> - 下表「相对路径」均相对 `$AV_MODELS`（DSW 默认 `/mnt/workspace/models`）。
> - 下载后**不改清单里的文件名**：`fetch_models_ms.sh` 直接以 `rel` 为落盘路径，清单内的 `rel` 已是 ComfyUI / 流水线期望的最终名（与云端原始文件名不同者已在备注标「下载后改名」）。
> - 下载脚本用 `stat -Lc%s` 跟随软链后校验大小，并用 `sha256sum` 校验内容；坏文件改名为 `*.bad.<ts>` 保留，不删除。
> - `AV_MODELS` 下 `comfyui/` 由 ComfyUI 的 `extra_model_paths.yaml` 挂载；`depth/`、`GFPGAN/`、`LatentSync/`、`insightface/` 由工具直接读取或软链。

## 1. ComfyUI 模型（21 个文件）

| 相对路径 | 大小 | 来源 | 用途 / 备注 |
|---|---|---|---|
| `comfyui/checkpoints/Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors` | 6.62 GiB | ModelScope | SDXL 写实底模（P4/cinema-v2 静帧） |
| `comfyui/checkpoints/Illustrious-XL-v2.0.safetensors` | 6.46 GiB | ModelScope | SDXL 动漫底模（P5/P6 关键帧） |
| `comfyui/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors` | 9.31 GiB | ModelScope | Wan2.2 TI2V-5B fp16（A14B 缺失/显存不足时降级） |
| `comfyui/diffusion_models/wan2.2_i2v_high_noise_14B_fp8_e4m3fn.safetensors` | 13.97 GiB | ModelScope | Wan2.2 A14B I2V high fp8；原名 `I2V/Wan2_2-I2V-A14B-HIGH_fp8_e4m3fn_scaled_KJ.safetensors`，下载后改名 |
| `comfyui/diffusion_models/wan2.2_i2v_low_noise_14B_fp8_e4m3fn.safetensors` | 13.97 GiB | ModelScope | Wan2.2 A14B I2V low fp8；原名 `...-LOW_..._KJ.safetensors`，下载后改名 |
| `comfyui/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors` | 6.27 GiB | ModelScope | Wan umt5 文本编码器 |
| `comfyui/clip_vision/clip_vision_h.safetensors` | 1.18 GiB | ModelScope | Wan2.2 A14B CLIP Vision H |
| `comfyui/vae/wan2.2_vae.safetensors` | 1.31 GiB | ModelScope | Wan2.2 VAE |
| `comfyui/loras/Wan22-Turbo/Wan22_TI2V_5B_Turbo_lora_rank_64_fp16.safetensors` | 0.31 GiB | hf-mirror | Wan2.2 5B 4 步 Turbo LoRA |
| `comfyui/loras/Wan22-A14B/lightx2v_high_noise_4step.safetensors` | 0.59 GiB | hf-mirror | Wan2.2 A14B 4 步 LoRA high；原名 `wan2.2_i2v_A14b_high_noise_lora_rank64_lightx2v_4step_1022.safetensors`，下载后改名 |
| `comfyui/loras/Wan22-A14B/lightx2v_low_noise_4step.safetensors` | 0.69 GiB | hf-mirror | Wan2.2 A14B 4 步 LoRA low；原名 `..._low_noise_..._1022.safetensors`，下载后改名 |
| `comfyui/loras/GuoFengChaHua_sdxl.safetensors` | 0.32 GiB | hf-mirror | 国风插画 SDXL 风格 LoRA；原名 `国风插画SDXL.safetensors`，下载后改名 |
| `comfyui/ipadapter/ip-adapter-plus_sdxl_vit-h.safetensors` | 0.79 GiB | hf-mirror | IP-Adapter Plus SDXL（P5 关键帧角色参考，权重默认 0.28） |
| `comfyui/ipadapter/ip-adapter-faceid-plusv2_sdxl.bin` | 1.39 GiB | ModelScope | FaceID plusv2 主体 |
| `comfyui/loras/ip-adapter-faceid-plusv2_sdxl_lora.safetensors` | 0.35 GiB | ModelScope | FaceID plusv2 LoRA |
| `comfyui/clip_vision/CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors` | 2.35 GiB | ModelScope | IP-Adapter 图像编码器 |
| `comfyui/controlnet/controlnet-depth-sdxl-1.0-fp16.safetensors` | 2.33 GiB | hf-mirror | ControlNet SDXL depth；原名 `diffusion_pytorch_model.fp16.safetensors`，下载后改名 |
| `comfyui/controlnet/controlnet-openpose-sdxl-1.0.safetensors` | 2.33 GiB | hf-mirror | ControlNet SDXL openpose；原名 `diffusion_pytorch_model.safetensors`，下载后改名 |
| `comfyui/background_removal/BiRefNet_lite.safetensors` | 0.17 GiB | hf-mirror | BiRefNet_lite 抠像（cinema-v2 FLF）；原名 `model.safetensors`，下载后改名；**需运行 `deploy/patch_comfy_birefnet.py`** |
| `comfyui/upscale_models/RealESRGAN_x4plus.pth` | 0.06 GiB | ModelScope | RealESRGAN 超分 x4 |
| `comfyui/upscale_models/RealESRGAN_x2plus.pth` | 0.06 GiB | ModelScope | RealESRGAN 超分 x2 |

## 2. 深度 / 修脸 / 口型 / 人脸识别（12 个文件）

| 相对路径 | 大小 | 来源 | 用途 / 备注 |
|---|---|---|---|
| `depth/dav2_small/model_fp16.onnx` | 0.05 GiB | hf-mirror | Depth Anything V2 Small ONNX（`DEPTH_ONNX`） |
| `depth/dav2_small/preprocessor_config.json` | 461 B | hf-mirror | Depth Anything V2 预处理配置 |
| `GFPGAN/GFPGANv1.4.pth` | 0.32 GiB | ModelScope | GFPGAN v1.4 修脸（`GFPGAN_PATH`） |
| `LatentSync/latentsync_unet.pt` | 4.72 GiB | ModelScope | LatentSync 1.6 UNet（512 配置） |
| `LatentSync/whisper/tiny.pt` | 0.07 GiB | ModelScope | LatentSync 音频编码 whisper tiny |
| `LatentSync/sd-vae-ft-mse/diffusion_pytorch_model.safetensors` | 0.31 GiB | ModelScope | LatentSync VAE 权重（`LAT_VAE`） |
| `LatentSync/sd-vae-ft-mse/config.json` | 547 B | ModelScope | LatentSync VAE 配置 |
| `insightface/buffalo_l/det_10g.onnx` | 0.02 GiB | ModelScope | buffalo_l 人脸检测 |
| `insightface/buffalo_l/2d106det.onnx` | 5.0 MB | ModelScope | buffalo_l 106 关键点 |
| `insightface/buffalo_l/genderage.onnx` | 1.3 MB | ModelScope | buffalo_l 性别年龄 |
| `insightface/buffalo_l/w600k_r50.onnx` | 0.16 GiB | ModelScope | buffalo_l 识别特征（身份卡口） |
| `insightface/buffalo_l/1k3d68.onnx` | 0.13 GiB | ModelScope | buffalo_l 3D68 关键点 |

## 3. 完整 SHA256 与下载地址

每个文件的**完整 sha256、精确字节数与下载 URL**见 `deploy/models.manifest`（本表不重复长串，避免手工抄写出错）。
下载命令：

```bash
WORK=/mnt/workspace JOBS=4 bash deploy/fetch_models_ms.sh
# 或只下模型阶段：
bash deploy/install_cloud_all.sh --only-models
# 重跑只会补缺/续传/校验，不会重复下载已通过校验的文件
```

## 4. 模型软链与额外就位步骤

`install_cloud_all.sh` 会自动完成以下软链（`install_dsw.sh` 只写 `.env` 与路径映射，需单独跑一次 `--only-models` 或手动执行）：

```bash
# LatentSync 1.6：代码期望 $LAT_ROOT/checkpoints/latentsync_unet.pt
mkdir -p /mnt/workspace/LatentSync/checkpoints/whisper
ln -sf /mnt/workspace/models/LatentSync/latentsync_unet.pt \
       /mnt/workspace/LatentSync/checkpoints/latentsync_unet.pt
ln -sf /mnt/workspace/models/LatentSync/whisper/tiny.pt \
       /mnt/workspace/LatentSync/checkpoints/whisper/tiny.pt

# insightface buffalo_l：ComfyUI IPAdapter 节点 + 独立工具
mkdir -p ~/.insightface/models /mnt/workspace/ComfyUI/ComfyUI/models/insightface/models
ln -sfn /mnt/workspace/models/insightface/buffalo_l ~/.insightface/models/buffalo_l
ln -sfn /mnt/workspace/models/insightface/buffalo_l \
        /mnt/workspace/ComfyUI/ComfyUI/models/insightface/models/buffalo_l
```

> 本机（/mnt/workspace）验证时，Wan2.2 A14B 两个 14B 文件与 lightx2v 两个 LoRA
> 是指向 `/tmp` 的软链；下载脚本已使用 `stat -Lc%s`（跟随软链）校验，避免把 69 B 的软链本身当成模型大小。
> 若实例重启导致 `/tmp` 目标丢失，重跑 `fetch_models_ms.sh` 会按清单重新补齐到真实路径。

## 5. 可选组件（不在 33 文件清单内）

| 组件 | 获取方式 | 说明 |
|---|---|---|
| vLLM + Qwen3-30B-A3B-Instruct-AWQ | `python deploy/fetch_models.py --group llm --root /mnt/workspace/models` | 仅需本地 LLM 写剧本时安装；P4/P5/P6 可只用 edge-tts/模板/人工剧本 |
| 角色 LoRA | `app/tools/train_lora.sh`（需额外装 kohya 训练环境） | 当前默认不依赖；P5 用 IP-Adapter Plus + ref 图替代 |
| MuseTalk | 旧 P4 口型回退（`/opt/MuseTalk`） | 云上默认用 LatentSync 1.6，不影响主流程 |
| 古风字体 | 系统包 `LXGW WenKai` / `Noto Serif CJK`（或手动放 `~/.fonts`） | 缺失时 P6 字幕回落文泉驿正黑 |

## 6. ComfyUI 路径映射要求

`$COMFY_DIR/extra_model_paths.yaml` 必须包含以下 11 项（`install_dsw.sh` / `install_cloud_all.sh` 自动生成）：

```yaml
av:
  base_path: /mnt/workspace/models/comfyui
  checkpoints: checkpoints
  diffusion_models: diffusion_models
  text_encoders: text_encoders
  clip_vision: clip_vision
  vae: vae
  loras: loras
  controlnet: controlnet
  upscale_models: upscale_models
  ipadapter: ipadapter
  insightface: insightface
  background_removal: background_removal
```

`BiRefNet_lite.safetensors` 还需要 ComfyUI 源码补丁（`deploy/install_dsw.sh` 与 `install_cloud_all.sh` 会调用）：

```bash
python deploy/patch_comfy_birefnet.py --comfy-dir /mnt/workspace/ComfyUI/ComfyUI
# 幂等；若 ComfyUI 版本变更导致片段不匹配，退出码 2 并提示
```
