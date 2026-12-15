# DSW 独立安装流程（从空实例到 P4 / P5 / P6 成片）

> 适用环境：阿里云 PAI-DSW（推荐 **A10 24G**，Ubuntu 22.04 + PyTorch 2.x + Python 3.10），**无 sudo / 无 apt / 无 Docker**。
> 本文是独立完整的 DSW 部署手册；配套：
> - [MODELS.md](MODELS.md)：33 个模型文件（76.6 GiB）总清单、来源、改名、软链与 sha 校验
> - [PIPELINE_AND_PARAMS.md](PIPELINE_AND_PARAMS.md)：P6 改造内容、P5/cinema-v2 工具链、全部详细参数与阈值
>
> 历史最短手册仍保留在 `deploy/DSW.md`、`deploy/QUICKSTART_DSW.md`，其中旧模型清单已被本文与 `deploy/models.manifest` 取代。

---

## 0. 实例与目录准备

| 项目 | 建议 |
|---|---|
| GPU | A10 24G（LatentSync 1.6 512 / Wan2.2 A14B 需 ≥18G；8G 仅 P4 逐镜流程） |
| 系统盘 | ≥100 GB |
| 数据盘/持久目录 | `/mnt/workspace` 剩余 **≥120 GB**（模型 76.6 GiB + 产物与临时余量） |
| 镜像 | PyTorch 2.x + Python 3.10 + CUDA 12.1 兼容驱动 |
| 网络 | 可访问 GitHub / ModelScope / hf-mirror / 阿里云 PyPI 镜像 / edge-tts |

> **只在 `/mnt/workspace` 下持久化**：代码、venv、ComfyUI、LatentSync、模型、数据、日志、Node 都放这里；`/root`、`/tmp` 可能不保留。
> 部署/调试遵守仓库 `deploy/CLAUDE_DEPLOY_RUNBOOK.md`：不 sudo / 不 apt / 不 `rm -rf` / 不 `curl|bash`；中断后可重跑脚本（均支持跳过已完成项 / 断点续传 / 坏文件改名保留）。

## 1. 拉代码

```bash
mkdir -p /mnt/workspace && cd /mnt/workspace
git clone https://github.com/gyl1041/video-pipelines.git av
cd av
git log -1 --oneline
```

## 2. 一键部署（推荐）

```bash
cd /mnt/workspace/av
bash deploy/install_cloud_all.sh
```

按顺序完成：
1. **预检**：GPU/显存、按 `models.manifest` 计算缺失体积 + 15 GB 余量校验磁盘。
2. **环境 `deploy/install_dsw.sh`**（约 15–20 分钟）：
   - 建持久 venv `/mnt/workspace/venvs/av`（Python 3.10；优先 uv pypi 前端）
   - 装 `torch==2.5.1+cu121 / torchvision==0.20.1+cu121 / torchaudio==2.5.1+cu121`
   - 装通用依赖：`requests pillow numpy opencv-python-headless soundfile librosa fastapi uvicorn python-multipart edge-tts tqdm einops omegaconf PyYAML gfpgan`
   - 补 ffmpeg/ffprobe（缺失时 conda 或静态包到 `/mnt/workspace/bin`）
   - 克隆 ComfyUI + `ComfyUI-Manager` + `ComfyUI_IPAdapter_plus`，装 requirements；打 `fix_comfy_kitchen.sh`（comfy_kitchen 0.2.x + torch 2.5.1 兼容）与 `patch_comfy_birefnet.py`（BiRefNet_lite）
   - 写 `extra_model_paths.yaml`（11 项模型映射）
   - 独立 venv 克隆 LatentSync 1.6（跳过 mediapipe/onnx/torch 行，`av==13.1.0`、`mediapipe==0.10.20`）
   - 装 Node 20 + `app` 的 npm 依赖 + 预热 Remotion 浏览器
   - 写 `.env`（A10 24G 预设：LatentSync 1.6/512、P5/P6 默认参数）
   - 安装 skills 到 `~/.claude/skills`
3. **下载模型**：`JOBS=4 bash deploy/fetch_models_ms.sh`，按清单 33 文件、精确大小 + sha256 校验、断点续传、双源失败自动重试；日志 `/mnt/workspace/logs/models_ms.log`。
4. **LatentSync/insightface 软链 + `.env` 校正**、ComfyUI 路径映射/补丁/启动。
5. **ComfyUI 模型识别检查**（`/object_info` 查 Juggernaut / Illustrious / Wan 5B / A14B high-low / GuoFeng / lightx2v high-low / depth / openpose / IP-Adapter Plus / BiRefNet_lite）。
6. **冒烟测试**（默认 2 镜空镜 demo：stills → i2v；可 `--no-smoke` 跳过）。
7. 汇总并提示下一步。

可选参数：

```bash
bash deploy/install_cloud_all.sh --no-models   # 只装环境
bash deploy/install_cloud_all.sh --no-smoke    # 跳过冒烟
bash deploy/install_cloud_all.sh --only-models # 只补模型/软链/ComfyUI/启动
```

只装环境（不分步下模型）：

```bash
bash deploy/install_dsw.sh                 # 默认可加 --dir /mnt/workspace；--no-latentsync 跳过口型
```

### 2.1 分步执行（可控版）

```bash
# 1) 环境
bash deploy/install_dsw.sh
# 2) 模型（33 files / 76.6 GiB；可反复跑，只补缺）
WORK=/mnt/workspace JOBS=4 bash deploy/fetch_models_ms.sh
# 3) LatentSync + insightface 软链 / .env / ComfyUI 补丁与启动
bash deploy/install_cloud_all.sh --only-models --no-smoke
# 4) 自检
source /mnt/workspace/av/.env
/mnt/workspace/venvs/av/bin/python deploy/check_env.py
```

> 日志：`/mnt/workspace/logs/install.log`、`models_ms.log`、`comfy.log`；坏模型改名保留为 `*.bad.<ts>`，不会删除。

## 3. 环境变量（`.env`，安装脚本自动生成）

完整模板见 `deploy/env.example`。DSW A10 关键项：

```bash
AUTOVIDEO_ROOT=<repo>/app
AV_DATA=/mnt/workspace/data
AV_SCRATCH=/mnt/workspace/data/_scratch
AV_MODELS=/mnt/workspace/models
COMFY_DIR=/mnt/workspace/ComfyUI/ComfyUI
COMFY_ROOT=/mnt/workspace/ComfyUI/ComfyUI
COMFY_URL=http://127.0.0.1:8188
COMFY_PY=/mnt/workspace/venvs/av/bin/python
SD_PY=/mnt/workspace/venvs/av/bin/python
DEPTH_ONNX=/mnt/workspace/models/depth/dav2_small/model_fp16.onnx
LAT_ROOT=/mnt/workspace/LatentSync
LAT_PY=/mnt/workspace/LatentSync/.venv/bin/python
LAT_WORK=/mnt/workspace/data/_scratch/ls_work
LAT_CONFIG=configs/unet/stage2_512.yaml
LAT_CKPT=checkpoints/latentsync_unet.pt
LAT_RESOLUTION=512
LAT_VAE=/mnt/workspace/models/LatentSync/sd-vae-ft-mse
GFPGAN_PATH=/mnt/workspace/models/GFPGAN/GFPGANv1.4.pth
# P4 默认 / P5 / P6
PIPELINE_MODE=short_drama
SD_CKPT=illustrious_xl
SD_STYLE_LORA=
WAN_ENGINE=wan22_a14b
WAN_STEPS=4
WAN_CFG=1.0
WAN_CANDIDATES=2
NARRATION_MAX=0.20
PRO_ASPECT=9:16
PRO_FPS=25
PRO_TARGET_DURATION=90
PRO_MAX_LINE_CHARS=15
PRO_QC_STAB_MEDIAN_MAX=26
PRO_QC_STAB_P95_MAX=62
```

- `LAT_CKPT` 指向 `$LAT_ROOT/checkpoints/latentsync_unet.pt`，该文件是下载清单 `LatentSync/latentsync_unet.pt` 的软链。
- 默认模式仍是 P4 `short_drama`；**P5 用 `--mode drama_anime`，P6 用 `--mode jimeng_pro` 或 `PIPELINE_MODE=jimeng_pro`**，默认不改变旧流程。
- `LAT_PY` 默认 LatentSync 独立 venv；各工具通过 `deploy/avconf.py` 读配置。

## 4. 启动 / 验收服务与模型

```bash
source /mnt/workspace/av/.env
P=/mnt/workspace/venvs/av/bin/python

# 起 ComfyUI（已起则跳过）
curl -sf http://127.0.0.1:8188/system_stats >/dev/null || \
nohup /mnt/workspace/venvs/av/bin/python /mnt/workspace/ComfyUI/ComfyUI/main.py \
  --listen 127.0.0.1 --port 8188 > /mnt/workspace/logs/comfy.log 2>&1 &

# 环境自检（检查运行包/CUDA/ffmpeg/字体/目录/LatentSync/33 模型大小/extra_model_paths/BiRefNet 补丁/服务/磁盘/P5-P6 参数）
$P deploy/check_env.py

# 单独确认关键模型被 ComfyUI 识别
for n in CheckpointLoaderSimple UNETLoader LoraLoader ControlNetLoader IPAdapterModelLoader; do
  echo "== $n"; curl -s http://127.0.0.1:8188/object_info/$n | grep -oE 'Juggernaut|Illustrious|wan2\.2_[a-zA-Z0-9._-]+|lightx2v[a-zA-Z0-9._-]+|GuoFengChaHua_sdxl|ip-adapter-plus_sdxl_vit-h|controlnet-(depth|openpose)-sdxl[^"\\]*' | sort -u
done
```

可选：在 DSW 控制台自定义服务开放 `8188` 查看 ComfyUI 界面。
`check_env.py` 只做模型**存在 + 精确大小**校验以节省时间；需要完整 sha256 时重跑 `fetch_models_ms.sh`（已通过文件会快速重新校验）。

## 5. 跑第一集（遵守“先确认再量产 / 先试一镜”）

每个新终端先加载环境：

```bash
source /mnt/workspace/av/.env
cd /mnt/workspace/av/app
P=/mnt/workspace/venvs/av/bin/python
```

### 5.1 P6 专业竖屏短剧（`jimeng_pro`，推荐新项目）

```bash
# 1) 生成 8 镜/90s 古风模板样片（仅生成文件，不调用模型）
$P tools/pro_template.py init /mnt/workspace/data/projects/shortdrama/<剧>/ep01_pilot \
    --template gufeng_zhaidou --episode 1 --title <片名>

# 2) 改剧本/设定并经用户确认；严格编译门禁（台词≤15字/角色/场景/转场）
$P tools/pro_script.py /mnt/workspace/data/projects/shortdrama/<剧>/ep01_pilot --compile --strict

# 3) 音频先行（TTS → 0.25s 节拍重定时 → 反向分镜 → 古风 SFX/BGM/-14 LUFS）
$P tools/pro_audio.py /mnt/workspace/data/projects/shortdrama/<剧>/ep01_pilot/storyboard.json

# 4) 场景板（1920x1080 wide → 竖屏 A/B/OTS 608x1080）
$P tools/scene_plates.py /mnt/workspace/data/projects/shortdrama/<剧>/ep01_pilot/storyboard.json

# 5) 先只做 hero shot 1 镜关键帧，让用户确认后再全量
$P tools/make_keyframes.py /mnt/workspace/data/projects/shortdrama/<剧>/ep01_pilot/storyboard.json --only 1
$P tools/make_keyframes.py /mnt/workspace/data/projects/shortdrama/<剧>/ep01_pilot/storyboard.json

# 6) 视频 / 口型（24G 可连跑；8G 需逐镜重启 ComfyUI）
$P tools/drama_i2v.py /mnt/workspace/data/projects/shortdrama/<剧>/ep01_pilot/storyboard.json --only 1
$P tools/drama_i2v.py /mnt/workspace/data/projects/shortdrama/<剧>/ep01_pilot/storyboard.json
$P tools/lipsync.py  /mnt/workspace/data/projects/shortdrama/<剧>/ep01_pilot/storyboard.json --mode drama_anime

# 7) 剪辑（转场/调色/ASS 字幕/pro 混音/分镜归档）+ 16 项 QC
$P tools/edit.py   /mnt/workspace/data/projects/shortdrama/<剧>/ep01_pilot/storyboard.json
$P tools/pro_qc.py /mnt/workspace/data/projects/shortdrama/<剧>/ep01_pilot/storyboard.json --strict
# 产物：out/final.mp4、out/archive/NN_<名>.mp4 + index.json、out/edit_report.json、out/pro_qc_report.md
```

确认阶段可用的总入口 / 续跑：

```bash
$P tools/short_drama.py <ep>/storyboard.json --mode jimeng_pro --stage all
$P tools/short_drama.py <ep>/storyboard.json --mode jimeng_pro --from edit
$P tools/short_drama.py <ep> --mode jimeng_pro --stage stills --only 1,3
# 模板批量（样片验收 + 用户确认后再用）
$P tools/pro_template.py batch <pilot_dir> /mnt/workspace/data/projects/shortdrama/<剧>/series --episodes 10 --start 2
```

### 5.2 P5 动漫短剧（`drama_anime`）

```bash
# 阶段：bible / tts / plates / stills / i2v / dc / lipsync / edit / qc ...
$P tools/short_drama.py <shots.json> --mode drama_anime --stage all --keep-servers
$P tools/short_drama.py <shots.json> --mode drama_anime --stage stills --only 1
$P tools/short_drama.py <shots.json> --mode drama_anime --stage i2v --only 1
```

设计文档：`docs/guides/drama-anime-upgrade.md`；本地 8G 经验：`local/p5/README.md`、`docs/pipelines/P5-drama-anime-local.md`。
注意：`local/p5/` 是本地 Windows 8G 版本脚本与经验，**DSW 版工具在 `app/tools/`**（Wan2.2 A14B / LatentSync 1.6 / IP-Adapter Plus / ControlNet / 身份卡口）。

### 5.3 P4 旧短剧 / cinema-v2 / 其它流水线

```bash
# P4 默认（shots.json）
$P tools/short_drama.py <shots.json> --stage all --keep-servers
# cinema-v2（screenplay.json → prep → stills/plates → ...）
$P tools/cinema_prep.py <ep_dir> --compile --strict
$P tools/cinema_stills.py <ep_dir> --plates-only        # 每场一张空景 plate
$P tools/cinema_stills.py <ep_dir> --hero 1             # 先试 1 镜
# 其它流水线
cd /mnt/workspace/av/app && $P tools/make_video.py <video.json>
```

成本记账 + 关机：`cd /mnt/workspace/av && ./deploy/run_episode.sh <shots.json> --rate <元/小时> --shutdown`

## 6. 验收清单（部署完成逐项过）

| 检查 | 命令 | 通过标准 |
|---|---|---|
| 环境全检 | `source .env && $P deploy/check_env.py` | 退出码 0，无 `[FAIL]` |
| 模型 | 同上第 4 节 | manifest 33/33 存在且精确大小一致 |
| ComfyUI | `curl -s 127.0.0.1:8188/system_stats` | 返回 JSON；关键模型 `[是]` |
| LatentSync | `$P deploy/check_env.py` 第 4 节 | `stage2_512.yaml` 存在、权重 >3 GB、VAE 存在 |
| GPU | 同上第 2 节 | `torch.cuda.is_available() == True`，显存 ≥18/22 GB |
| 冒烟 | `$P tools/short_drama.py ... --stage stills --only 1` | 产出静帧 png |
| P6 | 模板 init + `pro_script --compile --strict` | 8 镜 / 90s / 9:16 / 台词≤15 编译 PASS |

## 7. 常见问题排查

| 现象 | 处理 |
|---|---|
| `apt-get` 无权限 | 正常；脚本已无 sudo/apt 路径 |
| pip 慢 | 脚本用阿里云镜像 + uv；可 `export PIP_INDEX_URL=...` 换源 |
| 模型下载慢/校验失败 | 看 `/mnt/workspace/logs/models_ms.log`；重跑只补缺；坏文件已改名 `*.bad.*` 保留 |
| 磁盘不足 | `install_cloud_all.sh` 预检会按缺失体积 + 15 GB 拒绝；清理旧产物或扩盘 |
| ComfyUI 起不来 | 看 `/mnt/workspace/logs/comfy.log`；确认 `fix_comfy_kitchen.sh` 与 custom_nodes 依赖 |
| ComfyUI 认不到模型 | 检查 `extra_model_paths.yaml` 11 项键与 `base_path`；重启 ComfyUI；`check_env.py` |
| BiRefNet_lite 报错 | 跑 `$P deploy/patch_comfy_birefnet.py --comfy-dir $COMFY_DIR`；需 ComfyUI 源码匹配，退出码 2 说明上游架构变了 |
| A14B 缺失/显存不足 | 自动降级 Wan2.2 5B 并打印 `[warn] fallback wan22_5b`；看日志确认 |
| LatentSync 无输出 | 多为侧脸/遮挡/二次元脸；`lipsync.py` 会记录 skip_reason；抽检 `LAT_CONFIG=stage2_512.yaml`、`LAT_RESOLUTION=512` |
| 字幕方块/字体不对 | 装 LXGW WenKai 或 Noto Serif CJK；否则回落系统文泉驿 |
| 渲染黑屏 | `npx remotion browser ensure`；检查 Remotion/Chromium 依赖 |
| 显存不足（8G） | 需每镜重启 ComfyUI；LatentSync 改 1.5/256 或在 24G 机器跑 |

## 8. 收工与成本控制

1. **停止服务进程**：ComfyUI / vLLM / TTS 用完停掉，别留显存占用。
2. **保存镜像**（DSW 控制台）：下次开机免装 15–20 分钟，选择该自定义镜像即可。
3. **停止实例**：DSW 实例不跑任务也持续计费；离开前务必停止。
4. 产物持久化在 `/mnt/workspace/data`，模型在 `/mnt/workspace/models`；有 NAS 时优先挂载。
5. 遵守“先确认再量产”：剧本/分镜/音色/角色经用户确认后再批量 TTS 和出图；出图先做 1 个 hero shot；视频只给本地路径不通过聊天外发。

## 9. 相关文档

- [MODELS.md](MODELS.md) · [PIPELINE_AND_PARAMS.md](PIPELINE_AND_PARAMS.md)
- `deploy/CLAUDE_DEPLOY_RUNBOOK.md`（部署/调试硬约束，从 STEP 1 执行）
- `docs/guides/pro-short-video-pipeline.md`（P6 改造记录与验证）· `docs/pipelines/P6-jimeng-pro.md`
- `docs/guides/drama-anime-upgrade.md`（P5 设计）· `docs/pipelines/P5-drama-anime-local.md`
- `docs/models/MODELS.md`（P4/P5 模型参数账本）· `deploy/env_checklist.md`
