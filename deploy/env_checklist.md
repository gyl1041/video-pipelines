# 环境部署清单（逐项打勾，DSW / A10 24G）

> 📘 **最新完整流程与 33 模型清单见 [`DSW/README.md`](../DSW/README.md) / [`DSW/MODELS.md`](../DSW/MODELS.md) / [`DSW/PIPELINE_AND_PARAMS.md`](../DSW/PIPELINE_AND_PARAMS.md)**。
> 一键：`bash deploy/install_cloud_all.sh`；验收首选 `source .env && /mnt/workspace/venvs/av/bin/python deploy/check_env.py`。
> 下方旧模型与 LatentSync 权重名（1.6 现为 `latentsync_unet.pt`，非 `_1.6.pt`）已过时，以 `deploy/models.manifest` 为准。

> 用法：从上往下，每项执行「验证」命令，符合「通过标准」就打勾；不符合看「修复」。
> 一条命令：`bash deploy/install_dsw.sh` 会把 1–9 全做掉，这份清单用来**验收**。

## A. 系统与算力

| # | 项目 | 验证命令 | 通过标准 | 不符合怎么办 |
|---|---|---|---|---|
| 1 | GPU | `nvidia-smi --query-gpu=name,memory.total --format=csv,noheader` | A10 / ≥23000 MiB | 重开实例选 GPU 镜像 |
| 2 | CUDA 驱动 | `nvidia-smi \| head -4` | Driver ≥525 | 换镜像 |
| 3 | Python | `python3 -V` | 3.10.x | 用镜像自带 |
| 4 | 磁盘 | `df -h /mnt/workspace` | 剩余 ≥150G | 扩数据盘 |
| 5 | 持久目录 | `ls -d /mnt/workspace/{models,data,logs,bin}` | 都存在 | `mkdir -p …` |

## B. Python 环境

| # | 项目 | 验证命令 | 通过标准 |
|---|---|---|---|
| 6 | venv | `ls /mnt/workspace/venvs/av/bin/python` | 存在 |
| 7 | torch+CUDA | `/mnt/workspace/venvs/av/bin/python -c "import torch;print(torch.__version__,torch.cuda.is_available())"` | `2.5.1 True` |
| 8 | 依赖 | 同上 `-c "import requests,PIL,numpy,cv2,librosa"` | 无报错 |
| 9 | ffmpeg/ffprobe | `command -v ffmpeg ffprobe` | 两个都有路径 |

## C. ComfyUI（出图 / i2v / 超分）

| # | 项目 | 验证命令 | 通过标准 |
|---|---|---|---|
| 10 | 代码 | `ls /mnt/workspace/ComfyUI/ComfyUI/main.py` | 存在 |
| 11 | 节点 | `ls /mnt/workspace/ComfyUI/ComfyUI/custom_nodes/` | 有 `ComfyUI-Manager`、`ComfyUI_IPAdapter_plus` |
| 12 | insightface/onnx | `/mnt/workspace/venvs/av/bin/python -c "import insightface,onnx;print(onnx.__version__)"` | `1.16.2` |
| 13 | 模型路径配置 | `ls /mnt/workspace/ComfyUI/ComfyUI/extra_model_paths.yaml` | 存在且指向 /mnt/workspace/models/comfyui |
| 14 | 服务可用 | `curl -s http://127.0.0.1:8188/system_stats \| head -c 80` | 返回 JSON |

## D. 模型（放 /mnt/workspace/models）

| # | 文件 | 期望大小 | 验证 |
|---|---|---|---|
| 15 | `comfyui/checkpoints/Juggernaut-XL_v9_*.safetensors` | ~7G | `ls -lh` |
| 16 | `comfyui/diffusion_models/wan2.1_i2v_480p_14B_fp8_e4m3fn.safetensors` | ~15G | 同上 |
| 17 | `comfyui/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors` | ~6.4G | 同上 |
| 18 | `comfyui/clip_vision/clip_vision_h.safetensors` | ~1.2G | 同上 |
| 19 | `comfyui/vae/wan_2.1_vae.safetensors` | ~250M | 同上 |
| 20 | `comfyui/loras/lightx2v_I2V_14B_480p_*.safetensors` | ~600M | 同上 |
| 21 | `comfyui/upscale_models/RealESRGAN_x4plus.pth` | 64M | 同上 |
| 22 | `comfyui/ipadapter/ip-adapter-faceid-plusv2_sdxl.bin` | ~1G | 同上 |
| 23 | `GFPGAN/GFPGANv1.4.pth` | 332M | 同上 |

> 一键：`python deploy/fetch_models.py --group core --root /mnt/workspace/models`

## E. LatentSync 1.6（嘴部根治）

| # | 项目 | 验证命令 | 通过标准 |
|---|---|---|---|
| 24 | 代码 | `ls /mnt/workspace/LatentSync/batch_infer.py` | 存在 |
| 25 | 512 配置 | `ls /mnt/workspace/LatentSync/configs/unet/stage2_512.yaml` | 存在 |
| 26 | 1.6 权重 | `ls -lh /mnt/workspace/LatentSync/checkpoints/*.pt` | ≥4G（1.6） |
| 27 | whisper | `ls /mnt/workspace/LatentSync/checkpoints/whisper/tiny.pt` | 75M |
| 28 | 独立 venv | `ls /mnt/workspace/LatentSync/.venv/bin/python` | 存在 |
| 29 | 依赖 | `.venv/bin/python -c "import diffusers,DeepCache;print('ok')"` | ok |

> 一键：`python deploy/fetch_models.py --group latentsync16 --root /mnt/workspace/models`

## F. Remotion（渲染）

| # | 项目 | 验证命令 | 通过标准 |
|---|---|---|---|
| 30 | Node | `node -v` | v20.x |
| 31 | 依赖 | `ls /mnt/workspace/av/node_modules/remotion` | 存在 |
| 32 | 浏览器 | `ls ~/.cache/remotion` 或 `npx remotion browser ensure` | 成功 |

## G. Claude Code

| # | 项目 | 验证命令 | 通过标准 |
|---|---|---|---|
| 33 | CLI | `claude --version` | 有版本号 |
| 34 | DeepSeek 配置 | `cat ~/.claude/settings.json` | 有 ANTHROPIC_BASE_URL 指向 deepseek |
| 35 | 连通 | `claude -p "回答：ok"` | 输出 ok |
| 36 | Skills | `ls ~/.claude/skills` | 4 个：video-intro/science/novel/shortdrama |

## H. 运行配置（.env）

| # | 项目 | 验证命令 | 通过标准 |
|---|---|---|---|
| 37 | .env 加载 | `set -a; . /mnt/workspace/av/.env; set +a; echo $AV_MODELS` | `/mnt/workspace/models` |
| 38 | 1.6 生效 | `echo $LAT_CONFIG $LAT_CKPT $LAT_RESOLUTION` | `stage2_512.yaml`、`*.pt`、`512` |
| 39 | 目录 | `echo $AV_DATA $AV_SCRATCH` | 指向 /mnt/workspace/data |

## I. 验收（跑一次最小链路）

| # | 项目 | 验证命令 | 通过标准 |
|---|---|---|---|
| 40 | 出图 | `python tools/short_drama.py <shots> --stage stills --only 1` | 生成 png |
| 41 | 渲染 | `--stage render` | 生成 raw.mp4 |
| 42 | 口型 1.6 | `--stage lipsync` 后看 `_tmp/lipsync/latentsync.log` | 含 `res=512` |

---

**全部打勾 = 可以正式出片。**
