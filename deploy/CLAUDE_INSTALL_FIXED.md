# CLAUDE_INSTALL_FIXED.md — 云端全新实例安装 Runbook（避坑版）

> ⚠️ **本页为 2026-12-14 旧版避坑记录（含 Wan2.1 等旧模型名）；当前版本请以 `DSW/README.md`、`DSW/MODELS.md`、`DSW/PIPELINE_AND_PARAMS.md` 与 `deploy/models.manifest` 为准。**

> **给接手的 Claude**：在一台**全新**的阿里云 PAI-DSW 实例
> （Ubuntu 22.04 / Python 3.10 / A10 24G，**无 sudo、无 apt、无 Docker**）上，
> 按本文从上到下执行，装好整条短剧视频流水线：
> ComfyUI + SDXL(Juggernaut) + IPAdapter-FaceID + Wan2.1 I2V 14B + LatentSync 1.6 + Remotion。
>
> 文中所有 URL、文件名、字节数、sha256 前缀均于 **2026-12-14** 在真实 DSW 实例上实测。
> 每一步都给了「验证命令」；**验证不过，不要进入下一步**。

---

## 0. 执行规则（Claude 必须遵守）

1. **禁止** `sudo` / `apt` / `rm -rf` / `curl | bash`。
2. 每完成一个 `====` 阶段，向用户报告：**阶段名 + 成功/失败 + 关键数据**。
3. 任何一步失败：贴**报错原文** + **日志路径** + **2 个修复方案**，等用户选。
4. 模型下载失败**不要重跑全量**——脚本支持断点续传，直接重跑脚本即可。
5. 删除任何已有文件前必须确认；坏文件只改名（`*.bad.<ts>`），不删除。
6. 视频/模型**不外发**；用完停 ComfyUI / TTS / vLLM，别留进程吃显存。
7. 长任务必须脱离会话：`setsid nohup ... </dev/null >>log 2>&1 &`，
   否则关掉终端/Claude 会话任务就断了。

---

## 1. 机器基线（先测，别假设）

| 项 | 要求 | 检查命令 |
|---|---|---|
| GPU | A10 24G / A100 40G+，驱动支持 CUDA 12.1 | `nvidia-smi` |
| 磁盘 | `/mnt/workspace` 剩余 **≥ 75 GB** | `df -Pm /mnt/workspace \| tail -1` |
| Python | 3.10.x | `python3 -V` |
| 系统工具 | `git unzip curl tar xz` | `command -v git unzip curl tar xz` |
| 出网 | aliyun、modelscope.cn、npmmirror.com、ghfast.top | 见 STEP 0 |

**体积账**（实测）：

| 部分 | 大小 |
|---|---|
| 21 个模型文件 | **43,190,221,584 B = 40.2 GiB** |
| Python 环境（两个 venv + node_modules） | ~12 GiB |
| 剧集产物（每集） | 0.3–1.5 GiB |

**速度事实**：不要用「整机带宽」估算。同一台机器上，
ModelScope 的 `resolve` 端点只有 **~200–400 KB/s**，
而 `api/v1/.../repo` 端点可达 **19.5–75 MB/s**（见坑 5）。
走对端点，40 GiB 模型 **10–20 分钟**下完；走错端点要 6–9 小时。

---

## 2. TL;DR（4 条命令）

```bash
# 0) 代码（本仓库已含全部脚本与清单）
cd /mnt/workspace && git clone <你的仓库地址> av && cd av

# 1) 环境（首次 1.5–3 h；幂等，失败可直接重跑）
mkdir -p /mnt/workspace/logs
bash deploy/install_dsw.sh 2>&1 | tee -a /mnt/workspace/logs/install.log

# 2) 模型（断点续传 + 精确大小 + sha256；失败重跑只补缺）
cd /mnt/workspace/av && JOBS=4 bash deploy/fetch_models_ms.sh

# 3) 收尾（软链权重 / 写 .env / extra_model_paths / 起 ComfyUI）
bash deploy/install_cloud_all.sh --only-models --no-models --no-smoke
```

> 也可以直接 `bash deploy/install_cloud_all.sh` 一键跑完 1–3；
> 但**长任务建议按上面拆开**，每段单独看日志，失败好定位。

---

## 3. 分步执行

### STEP 0 — 预检

```bash
mkdir -p /mnt/workspace/{models,data,bin,logs}
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
df -Pm /mnt/workspace | tail -1
python3 -V
curl -sI --max-time 8 https://modelscope.cn | head -1
curl -sI --max-time 8 https://mirrors.aliyun.com | head -1
```

预期：A10 23028 MiB；剩余 ≥ 75 GB；Python 3.10.x；两个站点返回 `HTTP/2 200`。
不满足 → 停下报告。**磁盘不足时不要删用户文件**，让用户扩盘或清理。

### STEP 1 — 环境：`deploy/install_dsw.sh`

```bash
cd /mnt/workspace/av
bash deploy/install_dsw.sh 2>&1 | tee -a /mnt/workspace/logs/install.log
```

脚本做的事（8 个 `====` 阶段）：

1. 探测 GPU / 磁盘 / Python
2. venv 引导（`ensurepip` 缺失时用 `--without-pip` + pip wheel）→ 装 **uv 0.9.9**
3. torch 2.5.1+cu121（阿里云 `pytorch-wheels/cu121` 扁平索引）
4. ffmpeg（conda 或 johnvansickle 静态包）
5. ComfyUI（ghfast 代理克隆）+ Manager + IPAdapter_plus + insightface/onnxruntime-gpu
6. LatentSync（独立 venv；剔除 mediapipe/gradio/av 的坑，见坑 12）
7. Node 20 + Remotion（npm 超时参数见坑 10；浏览器下载慢见坑 11）
8. 写 `.env` + 安装 `~/.claude/skills` + `deploy/check_env.py`

**验证（必须全绿）**：

```bash
/mnt/workspace/venvs/av/bin/python -c "import torch;print(torch.__version__, torch.cuda.is_available())"
# 期望：2.5.1+cu121 True
/mnt/workspace/venvs/av/bin/python deploy/check_env.py
ls ~/.claude/skills/          # 应看到 video-intro video-science video-novel video-shortdrama
```

> 如果只在 `6/8 Node + Remotion` 卡在 `Downloading Chrome Headless Shell`：
> 这是**正常慢**（107,515,885 B，实测 ~190 KB/s，约 10 分钟）。
> 该步失败**不致命**（`|| warn`），不要因为浏览器没下完就重跑整个安装。

### STEP 2 — 模型：`deploy/fetch_models_ms.sh`

**唯一真源**是 `deploy/models.manifest`（同文件已同步到 `/mnt/workspace/bin/`）：

```
# 每行：相对 models/ 的路径|精确字节数|sha256|下载 URL|备注
comfyui/checkpoints/Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors|7105348188|c9e3e6...|https://modelscope.cn/api/v1/models/RunDiffusion/Juggernaut-XL-v9/repo?Revision=master&FilePath=...|SDXL写实底模
...
```

```bash
cd /mnt/workspace/av
JOBS=4 bash deploy/fetch_models_ms.sh
tail -f /mnt/workspace/logs/models_ms.log
```

脚本保证：

- `flock` 单实例——**绝不会有两个下载器同时写同一个文件**（坑 15 的根因）；
- 逐文件 `curl -C -` 断点续传，`--retry 5 --retry-all-errors`；
- **精确字节数 + sha256 双重校验**；大小对但 sha 不对 → 改名 `*.bad.<ts>` 后重下；
- 日志里每个文件最终是 `[ok]`；失败清单落在 `/mnt/workspace/logs/models_ms.failed`；
- 重跑 = 只补缺（已通过校验的文件秒过）。

**验证**：

```bash
# 逐项对比字节数；输出必须全部相等
while IFS='|' read -r rel size sha url note; do
  case "$rel" in ''|'#'*) continue;; esac
  cur=$(stat -c%s "/mnt/workspace/models/$rel" 2>/dev/null || echo 0)
  [ "$cur" = "$size" ] || echo "MISMATCH $rel $cur/$size"
done < deploy/models.manifest
du -sh /mnt/workspace/models        # 期望 ≈ 40 GiB
grep -c '\[ok\]' /mnt/workspace/logs/models_ms.log   # 期望 21
```

### STEP 3 — 收尾：权重归位 + `.env` + ComfyUI

```bash
cd /mnt/workspace/av
bash deploy/install_cloud_all.sh --only-models --no-models --no-smoke
```

（该组合 = 跳过环境、跳过下载，只做：LatentSync 软链、buffalo_l 软链、写 `.env`、
写 `extra_model_paths.yaml`、启动 ComfyUI、检查模型识别。）

> 若 ComfyUI 没起来，且 `logs/comfy.log` 里有 `unsupported type list[int]`，
> 先跑 `bash deploy/fix_comfy_kitchen.sh /mnt/workspace/venvs/av/bin/python`
> 再重跑本节命令（详见坑 23）。

**验证**：

```bash
# 1. LatentSync 1.6 权重（软链）
ls -l /mnt/workspace/LatentSync/checkpoints/latentsync_unet.pt
ls -l /mnt/workspace/LatentSync/checkpoints/whisper/tiny.pt

# 2. buffalo_l（两个位置都要有）
ls /mnt/workspace/models/insightface/buffalo_l/*.onnx        # 5 个
ls -ld ~/.insightface/models/buffalo_l
ls -ld /mnt/workspace/ComfyUI/ComfyUI/models/insightface/models/buffalo_l

# 3. .env 关键项
grep -E '^(AV_MODELS|LAT_CKPT|LAT_CONFIG|LAT_RESOLUTION|LAT_VAE|GFPGAN_PATH)=' .env
# LAT_CKPT=checkpoints/latentsync_unet.pt
# LAT_CONFIG=configs/unet/stage2_512.yaml
# LAT_RESOLUTION=512
# LAT_VAE=/mnt/workspace/models/LatentSync/sd-vae-ft-mse

# 4. ComfyUI READY + 模型识别
curl -s http://127.0.0.1:8188/system_stats | head -c 200; echo
curl -s http://127.0.0.1:8188/object_info/CheckpointLoaderSimple | grep -o 'Juggernaut[^"]*' | head -1
curl -s http://127.0.0.1:8188/object_info/UNETLoader | grep -o 'Wan2_1-I2V[^"]*' | head -1
```

### STEP 4 — 冒烟测试

```bash
cd /mnt/workspace/av
bash deploy/install_cloud_all.sh --only-models --no-models
```

生成 2 镜 demo：静帧 → i2v。成功标志：
`/mnt/workspace/data/projects/shortdrama/demo/ep01/stills/*.png`、
`.../clips/*.mp4`。**第一次 i2v 要加载 16 GB 权重，2–5 分钟属正常。**

> 冒烟会占用显存；它和后面的正式剧集不要同时跑。

### STEP 5 — 跑正式剧集（24G 显存）

```bash
cd /mnt/workspace/av/app
set -a; . ../.env; set +a
/mnt/workspace/venvs/av/bin/python tools/short_drama.py \
  /mnt/workspace/data/projects/shortdrama/<剧名>/ep01/shots.json \
  --stage all --keep-servers
```

- 24G 显存可连跑，不用每镜重启；8G 才需要每镜重启 ComfyUI。
- 产物：`/mnt/workspace/data/projects/shortdrama/<剧名>/ep01/`（`stills/`、`clips/`、`final/`）。
- 分阶段省钱：先 `--stage stills --only 1,3` 给用户确认，再全量。

---

## 4. 模型清单（全部实测可用，见 `deploy/models.manifest`）

| # | 目标路径（相对 `models/`） | 字节数 | ModelScope 仓库 / 文件 | 备注 |
|---|---|---|---|---|
| 1 | `comfyui/checkpoints/Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors` | 7,105,348,188 | `RunDiffusion/Juggernaut-XL-v9` | SDXL 写实底模 |
| 2 | `comfyui/diffusion_models/Wan2_1-I2V-14B-480P_fp8_e4m3fn.safetensors` | 16,397,245,448 | `Comfy-Org/Wan_2.1_ComfyUI_repackaged` → `split_files/diffusion_models/wan2.1_i2v_480p_14B_fp8_e4m3fn.safetensors` | **改名** |
| 3 | `comfyui/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors` | 6,735,906,897 | 同上 → `split_files/text_encoders/...` | |
| 4 | `comfyui/vae/wan_2.1_vae.safetensors` | 253,815,318 | 同上 → `split_files/vae/...` | |
| 5 | `comfyui/clip_vision/clip_vision_h.safetensors` | 1,264,219,396 | 同上 → `split_files/clip_vision/...` | |
| 6 | `comfyui/loras/Lightx2v/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors` | 739,472,104 | `lightx2v/Wan2.1-I2V-14B-480P-StepDistill-CfgDistill-Lightx2v` → `loras/Wan21_I2V_14B_lightx2v_cfg_step_distill_lora_rank64.safetensors` | **改名** |
| 7 | `comfyui/upscale_models/RealESRGAN_x4plus.pth` | 67,040,989 | `ai-forever/Real-ESRGAN` → `RealESRGAN_x4.pth` | **改名** |
| 8 | `comfyui/upscale_models/RealESRGAN_x2plus.pth` | 67,061,725 | 同上 → `RealESRGAN_x2.pth` | **改名** |
| 9 | `comfyui/ipadapter/ip-adapter-faceid-plusv2_sdxl.bin` | 1,487,555,181 | `guaidao/IP-Adapter-FaceID` | |
| 10 | `comfyui/loras/ip-adapter-faceid-plusv2_sdxl_lora.safetensors` | 371,842,896 | 同上 | |
| 11 | `comfyui/clip_vision/CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors` | 2,528,373,448 | `AI-ModelScope/IP-Adapter` → `models/image_encoder/model.safetensors` | **改名** |
| 12 | `GFPGAN/GFPGANv1.4.pth` | 348,632,874 | `muse/GFPGANv1.4` | |
| 13 | `LatentSync/latentsync_unet.pt` | 5,072,222,488 | `bytedance-community/LatentSync-1.6` | **1.6 权重** |
| 14 | `LatentSync/whisper/tiny.pt` | 75,572,083 | 同上 → `whisper/tiny.pt` | |
| 15 | `LatentSync/sd-vae-ft-mse/diffusion_pytorch_model.safetensors` | 334,643,276 | `stabilityai/sd-vae-ft-mse` | `LAT_VAE` |
| 16 | `LatentSync/sd-vae-ft-mse/config.json` | 547 | 同上 | |
| 17–21 | `insightface/buffalo_l/{det_10g,2d106det,genderage,w600k_r50,1k3d68}.onnx` | 16,923,827 / 5,030,888 / 1,322,532 / 174,383,860 / 143,607,619 | `fireicewolf/buffalo_l` | 必须**目录**形式 |

> URL 模板（**注意不是 resolve**）：
> `https://modelscope.cn/api/v1/models/<repo>/repo?Revision=master&FilePath=<完整仓库相对路径>`
> `FilePath` 必须包含 `split_files/...` 这样的完整路径，并做 URL 编码。
> 列出文件与 sha256：
> `https://modelscope.cn/api/v1/models/<repo>/repo/files?Revision=master&Root=<目录>`

---

## 5. 踩过的坑（按严重程度排序，全部已在脚本中修复）

### 坑 1：`python3 -m venv` 失败 — `ensurepip is not available`
镜像裁掉了 `ensurepip`，又不能 apt。
**修复**：`make_venv()` 用 `python3 -m venv --without-pip`，下载 pip 25.3 wheel
解压到 venv 的 `purelib`。不要用 `--system-site-packages`，不要 sudo。

### 坑 2：venv「看起来存在」但其实是坏的
`[ -x venv/bin/python ]` 通过，后续 pip 全错，父脚本误报成功。
**修复**：用 `venv/bin/python -c "import pip"` / `pip --version` 判断可用性；
坏 venv **移走**（`mv av av.broken-<ts>`），不删。

### 坑 3：清华 PyPI 403
**修复**：全部换阿里云
`PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/`、
`PIP_TRUSTED_HOST=mirrors.aliyun.com`。

### 坑 4：pip 只有 ~80 KB/s（HTTP/1.1 被限速）
同一网络里 HTTP/2 明显更快。
**修复**：装 **uv 0.9.9**（Rust，HTTP/2），把每个 venv 的 `bin/pip` 包一层
指向 `uv pip --python <venv>/bin/python`；`UV_LINK_MODE=copy`。
uv 本体也从 wheel 解包，无需 rust 工具链。

### 坑 5：ModelScope 的 `resolve` 端点被限到 ~200–400 KB/s ⚠️ 最费时间
**症状**：40 GiB 模型下 6–9 小时也下不完；4 路并发总吞吐几乎不变。
**根因**：`https://modelscope.cn/models/<repo>/resolve/master/<path>` 被限速。
**修复**：改用 **API repo 端点**：

```bash
# 慢（不要用）
https://modelscope.cn/models/ORG/REPO/resolve/master/split_files/xxx.safetensors

# 快 ~100 倍（实测 19.5–75 MB/s）
https://modelscope.cn/api/v1/models/ORG/REPO/repo?Revision=master&FilePath=split_files%2Fxxx.safetensors
```

- `FilePath` 是**完整仓库相对路径**（含 `split_files/`），并做 URL 编码；
- 支持 `curl -C -` 断点续传与 `Range`；
- 列文件/拿 sha256：`.../repo/files?Revision=master&Root=split_files/diffusion_models`；
- 搜仓库：`https://modelscope.cn/openapi/v1/models?search=<q>&page_size=20`。

### 坑 6：大轮子下载超时 / 半截 zip
`nvidia-cudnn` 664 MB、`cublas` 410 MB 等，600 s 默认超时 + 并发抢带宽必然失败。
**修复**：**先装环境、后下模型**（从根上错峰）；`UV_HTTP_TIMEOUT=3600
UV_CONCURRENT_DOWNLOADS=2 UV_RETRIES=10`；坏包 `uv cache clean` 后重试。

### 坑 7：`torch==2.5.1+cu121` 装不上
PEP 503 索引里没有 `+cu121` 本地版本。
**修复**：用扁平文件列表并显式写 `+cu121`：

```bash
pip install "torch==2.5.1+cu121" "torchvision==0.20.1+cu121" "torchaudio==2.5.1+cu121" \
  --find-links https://mirrors.aliyun.com/pytorch-wheels/cu121/ \
  --trusted-host mirrors.aliyun.com
```

### 坑 8：**绝不 `kill -STOP` 正在写的 curl** ⚠️ 实测事故
暂停 40 分钟后恢复，4 个文件分别从 4.9/3.8/4.4/1.4 GB 跌回 1.0 GB/34 MB/31 MB/15 MB，
**累计丢失约 13.5 GB**。长时间 STOP 让服务端断连，curl 重连时 `-C -` 偏移失效，
从头写并截断。
**规则**：要让带宽就 `kill` 整个下载任务，稍后**重新启动脚本**（新进程续传可靠）。
恢复后第一件事：`stat -c%s` 对比暂停前大小。

### 坑 9：多个下载器同时写同一个文件
之前同时跑了 3 个下载脚本，文件互相截断/覆盖，sha 永远对不上。
**修复**：`flock -n` 单实例锁 + 下载前 `pgrep -f fetch_models_ms` 检查。
**只允许一个下载器**；切换源/脚本前先确认旧进程已退出。

### 坑 10：`npm install` 报 `ETIMEDOUT`（exit 146）
npmmirror 的 CDN 偶尔 580–780 s 才吐出 tarball，npm 默认 fetch-timeout 300 s。
**修复**（不要删 `node_modules`，重跑会走缓存）：

```bash
cd /mnt/workspace/av/app
npm install --no-audit --no-fund \
  --fetch-timeout=1800000 --fetch-retries=8 \
  --fetch-retry-mintimeout=15000 --fetch-retry-maxtimeout=180000 --maxsockets=4
```

### 坑 11：Remotion 浏览器下载很慢（但不致命）
`npx remotion browser ensure` 从 `remotion.media` 下
`chromium-headless-shell-linux-x64-158.0.8127.2.zip`（**107,515,885 B**），
实测 ~190 KB/s ≈ 10 分钟；缓存位于
`app/node_modules/.remotion/chrome-headless-shell/<ver>/`。
失败只是 `warn`，不阻塞安装。渲染阶段若仍无浏览器，可用系统 Chrome：

```bash
npx remotion render ... --browser-executable=/path/to/chrome
```

### 坑 12：LatentSync 依赖装不上（av / mediapipe / gradio）
- `av==11.0.0` 只有 sdist，本机无 libavformat 头文件 → 改装预编译 `av==13.1.0`；
- `mediapipe==0.10.11` 无 cp310 轮子 → `mediapipe==0.10.20`；
- `gradio/spaces` 只给 HF Space 演示，推理不需要 → 从 requirements 剔除；
- 不要升级 diffusers/transformers（requirements 已锁版本），1.6 不用 DeepCache/insightface。

### 坑 13：LatentSync 1.6 权重路径与 VAE
**症状**：找不到 `checkpoints/latentsync_unet.pt`，或启动时联网拉 VAE 卡死。
**修复**：

```bash
ln -sf /mnt/workspace/models/LatentSync/latentsync_unet.pt \
       /mnt/workspace/LatentSync/checkpoints/latentsync_unet.pt
ln -sf /mnt/workspace/models/LatentSync/whisper/tiny.pt \
       /mnt/workspace/LatentSync/checkpoints/whisper/tiny.pt
# .env：
LAT_CONFIG=configs/unet/stage2_512.yaml
LAT_CKPT=checkpoints/latentsync_unet.pt
LAT_RESOLUTION=512
LAT_VAE=/mnt/workspace/models/LatentSync/sd-vae-ft-mse   # 本地目录（含 config.json）
```

### 坑 14：insightface `buffalo_l` 布局错（zip 直接解压不行）
`ComfyUI_IPAdapter_plus` 实际调用：
`FaceAnalysis(name='buffalo_l', root=<ComfyUI>/models/insightface)`，
它要求 `<root>/models/buffalo_l/*.onnx`（5 个文件）。
**修复**：模型放 `models/insightface/buffalo_l/`，再软链到**两个**位置：

```bash
mkdir -p ~/.insightface/models <ComfyUI>/models/insightface/models
ln -sfn /mnt/workspace/models/insightface/buffalo_l ~/.insightface/models/buffalo_l
ln -sfn /mnt/workspace/models/insightface/buffalo_l <ComfyUI>/models/insightface/models/buffalo_l
```

### 坑 15：ComfyUI 看不到 `/mnt/workspace/models`
**修复**：写 `<ComfyUI>/extra_model_paths.yaml`，`base_path` 指向
`/mnt/workspace/models/comfyui`，列全
`checkpoints / diffusion_models / text_encoders / clip_vision / vae / loras /
upscale_models / ipadapter / insightface`。写完**重启** ComfyUI，
再用 `object_info` 确认能搜到 `Juggernaut` 和 `Wan2_1-I2V`。

### 坑 16：下载到 HTML/JSON 错误页（几百字节的“模型”）
hf-mirror 的 HEAD 不可信，高峰期还会返回错误页。
**修复**：每文件**精确字节数 + sha256** 双校验（本仓库 `models.manifest` 已内置）；
不符就改名重下，不要用「±20% 大小」这种模糊判断。

### 坑 17：GitHub 克隆慢/失败
**修复**：`https://ghfast.top/https://github.com/...` 前缀，失败自动回退直连。

### 坑 18：镜像里没有 ffmpeg
**修复**：不用 apt。conda 可用就 conda 装；否则下 johnvansickle 静态包到
`/mnt/workspace/bin`，`PATH` 前置。

### 坑 19：DSW 会话空闲时进程被挂起
`ps` 的 `etime` 与实际等待时间对不上，看起来像卡死。
**判断**：文件在长、`/proc/<pid>/stat` 在推进就不是卡死。
长任务用 `setsid nohup`，并定期看日志。

### 坑 20：代码里的跨平台路径（接手时不要用旧副本覆盖）
本仓库已包含以下修复，缺一个都会在 Linux 上跑挂：

- `app/tools/asset_route.py`：把 Windows junction 改成语义等价的目录 symlink
  （`deploy/vendor/asset_route.py` 安装时复制过去）；
- `app/tools/short_drama.py`：`cast: null` 表示「画面无人」，不能再回退成旁白；
  否则 i2v 会给空镜加人、QC 必挂；
- `app/tools/lipsync.py`：`LAT_VAE` 本地目录；LatentSync 输出 25 fps，
  统一用 `normalize_clips.py` 归一化到 30 fps 再拼接；
- `app/tools/qc_auto.py`：静帧目录 / fps 的回退逻辑；
- `app/tools/_vendor/wan21_i2v.py`：sd_lineart 的 `_vendor` 路径；
- `deploy/vendor/make_whiteboard.py`：无中文字体时的回退。

### 坑 21：`COMFY_ROOT` 必须是内层目录（main.py 所在）
`short_drama.py` 用 `COMFY_DIR`，但 `_vendor/comfy_client.py`、`wan21_i2v.py`、
`sd_lineart` 用 `COMFY_ROOT` 拼 `output/...` 路径。若把 `COMFY_ROOT` 写成外层
`/mnt/workspace/ComfyUI`，i2v 会报「输出文件不存在」。

```bash
COMFY_DIR=/mnt/workspace/ComfyUI/ComfyUI
COMFY_ROOT=/mnt/workspace/ComfyUI/ComfyUI   # 不是父目录！
```

### 坑 22：LoRA 名字里的 Windows 反斜杠
`i2v_gen.py` 的默认 LoRA 曾写 `Lightx2v\xxx.safetensors`。ComfyUI 在 Linux 上按字面量
找文件，节点校验会报 `Value not in list`。
**修复**：统一用 `/`（`Lightx2v/xxx.safetensors`），Windows 也兼容。

### 坑 23：ComfyUI 启动即崩 — `unsupported type list[int]` ⚠️ 阻断级
`torch==2.5.1` 配 `comfy_kitchen 0.2.43` 时，`comfy_kitchen` 在
`@torch.library.custom_op` 签名里用了内建泛型 `list[int]`；torch 2.5.1 的
`infer_schema` 只认 `typing.List[int]`，于是 ComfyUI 在 import 阶段就退出：

```text
ValueError: infer_schema(func): Parameter stride has unsupported type list[int].
  File ".../comfy_kitchen/backends/eager/conv3d.py", line 38, in _op_fp16_conv3d_out
```

这不是模型/路径问题，重装 ComfyUI 或重下模型都没用。
**修复**：`deploy/fix_comfy_kitchen.sh` 只改 5 个 eager backend 文件
（`conv3d.py`、`group_norm_pad3d.py`、`na.py`、`sol_attn.py`、`vsa2_attn.py`）的
注解 `list[` → `typing.List[`，并补 `import typing`；幂等，不动权重。

```bash
bash deploy/fix_comfy_kitchen.sh /mnt/workspace/venvs/av/bin/python
# 期望： [fix] comfy_kitchen import OK
```

`install_dsw.sh` 第 4 步、`install_cloud_all.sh` 第 4 步都会自动调用；
若 ComfyUI 仍崩，先跑这条命令再启动。**别升级/降级 torch 来“修”它**——会连累
insightface / LatentSync / torchvision 的整套版本。

---

## 6. 验收清单（最终报告格式）

```text
[1] 环境      : python 3.10.x / torch 2.5.1+cu121 / cuda True
[2] 模型总占用: du -sh /mnt/workspace/models          → ____ GiB
[3] 模型校验  : 21/21 精确字节 + sha256 通过
[4] ComfyUI   : /system_stats                          → READY
[5] 模型识别  : Juggernaut ✓  Wan2_1-I2V ✓  FaceID ✓  ESRGAN ✓
[6] 1.6 权重  : latentsync_unet.pt  5,072,222,488 B
[7] 冒烟测试  : 静帧 png ✓   i2v mp4 ✓
[8] Skills    : ~/.claude/skills/{video-intro,video-science,video-novel,video-shortdrama}
[9] 遗留进程  : ComfyUI 保持；TTS/vLLM 已停
```

日志路径：`/mnt/workspace/logs/{install,models_ms,comfy}.log`。

---

## 7. 附录：脚本要点（审查/移植用）

### 7.1 `fetch_models_ms.sh`

```bash
# 单实例
exec 9>/mnt/workspace/logs/.fetch_models_ms.lock
flock -n 9 || exit 0

# 精确校验
[ "$(stat -c%s "$dest")" -eq "$size" ] && sha_ok "$dest" "$sha" && skip
# 大小对但 sha 错：改名保留，重下
mv -f "$dest" "$dest.bad.$(date +%s)"

# 续传
curl -fL --retry 5 --retry-delay 3 --retry-all-errors -C - \
     --connect-timeout 30 --speed-limit 4096 --speed-time 90 -sS -o "$dest" "$url"

# 5 次尝试；仍失败写入 models_ms.failed
```

### 7.2 `install_cloud_all.sh` 的阶段

- `1/6` 调 `install_dsw.sh`（或 `--only-models` 跳过）
- `2/6` 调 `fetch_models_ms.sh`（或 `--no-models` 跳过）
- `3/6` LatentSync/buffalo_l 软链 + 写 `.env`
- `4/6` `extra_model_paths.yaml` + 起 ComfyUI + 识别检查
- `5/6` 冒烟（`--no-smoke` 跳过）
- `6/6` 汇总（模型占用 / 1.6 权重 / ComfyUI 状态）

### 7.3 环境变量（`.env`）

```bash
AUTOVIDEO_ROOT=/mnt/workspace/av/app
AV_DATA=/mnt/workspace/data
AV_MODELS=/mnt/workspace/models
COMFY_DIR=/mnt/workspace/ComfyUI/ComfyUI
COMFY_ROOT=/mnt/workspace/ComfyUI/ComfyUI   # 必须是内层（main.py 所在目录）
COMFY_URL=http://127.0.0.1:8188
COMFY_PY=/mnt/workspace/venvs/av/bin/python
LAT_ROOT=/mnt/workspace/LatentSync
LAT_PY=/mnt/workspace/LatentSync/.venv/bin/python
LAT_CKPT=checkpoints/latentsync_unet.pt
LAT_CONFIG=configs/unet/stage2_512.yaml
LAT_RESOLUTION=512
LAT_VAE=/mnt/workspace/models/LatentSync/sd-vae-ft-mse
GFPGAN_PATH=/mnt/workspace/models/GFPGAN/GFPGANv1.4.pth
```

### 7.4 清单重新生成

如果上游仓库改了文件名，用 `deploy/gen_models_manifest.py`（或手工）按
`rel|bytes|sha256|url|note` 更新；**不要**靠肉眼估大小。
生成后必须逐项 `stat` + `sha256sum` 验证，再交给下载脚本。
