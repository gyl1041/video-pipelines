# AutoVideo 云上部署（短剧 / 白板 / 科普 / 小说推文）

> 📘 **DSW 独立安装流程（推荐先看）**：[`DSW/README.md`](../DSW/README.md)（一键部署 / 环境 / 模型 / ComfyUI / `.env` / 验收 / 排错）。
> 配套：[`DSW/MODELS.md`](../DSW/MODELS.md)（33 文件 76.6 GiB 模型总清单）· [`DSW/PIPELINE_AND_PARAMS.md`](../DSW/PIPELINE_AND_PARAMS.md)（P6 改造 + P5/cinema-v2 工具与全参数）。

目标：把现在跑在 Windows 4060 8G 上的流水线，搬到云 GPU（24G 起），
同时用 **LatentSync 1.6（512）** 根治嘴部模糊、用 **vLLM + Qwen3** 替代外部 API。

---

## ⚡ 一键安装（推荐：用 Claude Code 直接做视频）

```bash
git clone git@github.com:gyl1041/video-pipelines.git /opt/autovideo
cd /opt/autovideo

sudo bash deploy/install_all.sh              # 标准：系统+ComfyUI+LatentSync+Node+Claude Code+Skills
# 可选：
#   --with-llm      再加 vLLM + Qwen3-30B（自己出剧本，不花 token 钱）
#   --with-models   顺带下模型（约 40G，慢）
```

装完三步：

```bash
# 1) 起 ComfyUI（另一个终端/或 nohup）
python /opt/ComfyUI/ComfyUI/main.py --listen 127.0.0.1 --port 8188 &

# 2) 登录 Claude（三选一）
claude                 # 浏览器授权
claude setup-token     # 长期 token
export ANTHROPIC_API_KEY=sk-xxx          # 或中转：ANTHROPIC_BASE_URL=...

# 3) 开工
cd /opt/autovideo && claude
# 然后对它说：做一条短剧，题材：第九特区，30 秒
```

Claude 会自动读到：
- 仓库根 `CLAUDE.md`（项目规则、命令、排查顺序）
- `~/.claude/skills/video-{intro,science,novel,shortdrama}/SKILL.md`（四条流水线）

> 用 DeepSeek/其它中转跑 Claude Code：
> `export ANTHROPIC_BASE_URL=https://api.deepseek.com/anthropic ANTHROPIC_AUTH_TOKEN=sk-xxx`

---

## 0. 目录说明

```
deploy/
  install_all.sh       ★ 一键装（系统 + Claude Code + Skills + 可选模型）
  avconf.py           统一配置（环境变量优先，禁止硬编码路径）
  port_to_linux.py    Windows→Linux 代码补丁（幂等，带 --check）
  check_env.py        环境自检（缺什么一目了然）
  cost_log.py         成本记账（按集记录 GPU 时长）
  run_episode.sh      跑一集：记账 + 日志 + 可选自动关机
  CLAUDE_DRAMA_ANIME_UPGRADE.md  ★ P5 动漫短剧升级任务书（交给 DSW 上的 Claude 执行；设计见 docs/guides/drama-anime-upgrade.md）
  bootstrap.sh        裸机一键安装（不用 Docker，install_all 会调用它）
  fetch_models.py     按分组下载模型（ModelScope）
  Dockerfile.comfyui / Dockerfile.latentsync / Dockerfile.pipeline
  docker-compose.yml  core / llm / run 三种 profile
  env.example         环境变量模板
  models.manifest     模型清单（路径 + 大小 + 来源）
  skills/             Claude Code 技能：video-intro/science/novel/shortdrama
  vendor/             随仓库携带：make_whiteboard.py（TTS）、asset_route.py
```

---

## 1. 选哪条路？

| 场景 | 方案 | 命令 |
|---|---|---|
| 先零成本验证 | **阿里云 PAI-DSW**（A10 24G 免费额度） | 用 `bootstrap.sh` |
| 量产、最省钱 | **AutoDL / 恒源云 4090 24G** | 用 `bootstrap.sh` |
| 长期正规、要发票 | 阿里云 ECS / 腾讯云 | 用 `docker compose` |
| 已经有 Docker 环境 | 任意 GPU 云 | 用 `docker compose` |

显存建议：**24G 起步**（LatentSync 1.6 + SDXL + i2v）；
要同机跑 72B LLM 或 720p 视频 → **48G / 80G**。

---

## 2. 方案 A：裸机（DSW / AutoDL）

```bash
# 1) 传代码
git clone <你的仓库> /opt/autovideo     # 或 scp -r 上传
cd /opt/autovideo

# 2) 一键装（约 15–25 分钟，看网速）
sudo bash deploy/bootstrap.sh            # 不装 LLM：加 --no-llm

# 3) 放模型（按清单）
less deploy/models.manifest

# 4) 自检
/opt/venvs/av/bin/python deploy/check_env.py

# 5) 代码补丁（先看再改）
/opt/venvs/av/bin/python deploy/port_to_linux.py --check
/opt/venvs/av/bin/python deploy/port_to_linux.py --apply

# 6) 起 ComfyUI
nohup /opt/venvs/av/bin/python /opt/ComfyUI/ComfyUI/main.py \
      --listen 127.0.0.1 --port 8188 > /tmp/comfy.log 2>&1 &

# 7) 跑一集（含成本记账）
chmod +x deploy/*.sh
./deploy/run_episode.sh /data/projects/shortdrama/jiuqu-tequ/ep02/shots.json --rate 2.0
```

> DSW 里没有 sudo 也别慌：`bootstrap.sh` 的 apt 步骤会失败但 pip/npm 部分仍能继续，
> Debian 包（ffmpeg 等）在 DSW 基础镜像里通常已带。装完跑 `check_env.py` 确认。

---

## 3. 方案 B：Docker（ECS / 自有 GPU 机器）

```bash
# 前提：nvidia 驱动 + nvidia-container-toolkit
nvidia-smi && nvidia-ctk --version

cp deploy/env.example .env && vi .env          # 改路径/单价
mkdir -p models/comfyui models/LatentSync models/llm data

docker compose --profile core up -d             # ComfyUI
docker compose --profile llm up -d              # vLLM（可选）

docker compose run --rm pipeline \
  python tools/short_drama.py /data/projects/shortdrama/x/ep01/shots.json --stage all
```

容器内路径已经设好（`AUTOVIDEO_ROOT=/opt/autovideo`、`COMFY_URL=http://comfyui:8188`），
**不需要**再跑 `port_to_linux.py`（镜像里跑也行，幂等）。

---

## 4. 启用 LatentSync 1.6（根治嘴部模糊）

```bash
# .env 里改三行
LAT_CONFIG=configs/unet/stage2_512.yaml
LAT_CKPT=checkpoints/latentsync_unet_1.6.pt
LAT_RESOLUTION=512
```
然后照常跑 `--stage lipsync`。验证：
```bash
ffprobe 成片.mp4                          # 分辨率与帧率不变
# 对比 1.5：嘴部/牙齿明显更清晰，代价是每镜慢 ~1.5×
```
> 1.6 需要 ≥18G 显存。24G 卡可跑；8G 卡请保持 1.5。

---

## 5. 用自建 LLM 取代外部 API

```bash
docker compose --profile llm up -d
curl http://127.0.0.1:8000/v1/models -H "Authorization: Bearer sk-local-0000"
```
把 `LLM_BASE / LLM_MODEL / LLM_KEY` 写进 `.env` 即可。
Qwen3-30B-A3B（MoE）在 24G 上 ~17G 权重，吞吐高，写剧本/分镜足够。

---

## 6. 成本控制

```bash
# 跑一集自动记账
./deploy/run_episode.sh <shots.json> --rate 2.0

# 跑完关机（防忘记关机烧钱）
./deploy/run_episode.sh <shots.json> --rate 2.0 --shutdown

# 月底报告
python deploy/cost_log.py report --month 2026-12
```
参考：4090 ¥2/h，8 镜短剧约 15 分钟 → **单集 ¥0.5**。

---

## 7. 验收清单（部署完逐条过）

- [ ] `check_env.py` 全绿（`!` 可接受）
- [ ] `curl 127.0.0.1:8188/system_stats` 有返回
- [ ] `python -c "import torch;print(torch.cuda.is_available())"` → True
- [ ] 能出 1 张 SDXL 静帧（`--stage stills --only 1`）
- [ ] 能跑 1 镜 i2v（`--stage i2v --only 1`）
- [ ] 能跑 1 镜口型（`--stage lipsync --only 2`）
- [ ] Remotion 能渲染（`--stage render`）
- [ ] `cost_log.py report` 有记录

---

## 8. 已知坑（部署时会遇到）

| 现象 | 原因 | 处理 |
|---|---|---|
| `torch.cuda.is_available()` False | 驱动/容器没挂 GPU | 装 nvidia-container-toolkit；`--gpus all` |
| ComfyUI 启动报 CUDA 版本不符 | torch cu121 vs 驱动太老 | 升级驱动，或换 cu118 版 torch |
| i2v 报 `access violation` | 显存不足（T5+CLIPVision 同时驻留） | 24G+ 正常；8G 按镜重启 |
| LatentSync 中文路径失败 | 内部 `shell=True` 拼 ffmpeg | 工作目录必须是纯 ASCII（已默认 `/data/_scratch/ls_work`） |
| `mediapipe` 装不上 | PyPI 已下架 | 推理不需要，已从依赖剔除 |
| `insightface` 编译失败 | 缺 build-essential | `apt install build-essential` |
| Remotion 渲染黑屏 | 缺 chromium / 字体 | `npx remotion browser ensure` + `fonts-noto-cjk` |
| 磁盘爆 | 模型 + 中间帧 | 数据盘独立挂载；`cleanup_disk.py` 定期清 |
| 忘记关机 | — | 用 `--shutdown` 或云厂商"定时关机" |

---

## 9. 从 Windows 迁移时还要带的三样东西

1. **`series.json` + `ref/` 角色参考图**（FaceID 用）
2. **`voice-presets.json` / `sfx.json` / `prompt_templates.json`**（在 tools/ 下，随仓库走）
3. **历史项目**（可选）：`projects/shortdrama/<剧名>/` 整个目录，含 `shots.json`

> `public/` 下的图片是软链到项目目录的，迁移后跑一次
> `python tools/sd_gen.py <video.json>` 即可重建软链（asset_route 会自动处理）。
