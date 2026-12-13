# PAI-DSW 部署手册（最快跑通一条短剧）

> 适用：阿里云 PAI-DSW，**A10 24G**（推荐）或 A100 80G。
> 不需要 sudo、不需要 Docker。

---

## 0. 开实例时怎么选

| 选项 | 选什么 |
|---|---|
| 镜像 | **PyTorch 2.x + Python 3.10**（Ubuntu 22.04 基础） |
| 机型 | A10 24G（`ecs.gn7i-c8g1.2xlarge`） |
| 磁盘 | 系统盘 ≥100G，**数据盘 ≥200G**（模型 40–60G + 中间帧） |
| 挂载 | 有 NAS 就挂，路径 `/mnt/workspace` |

启动后打开 **JupyterLab → Terminal**。

> ⚠️ **只在 `/mnt/workspace` 下放东西**。`/root`、`/tmp` 可能不保留。

---

## 1. 装流水线（约 15–20 分钟）

```bash
cd /mnt/workspace
git clone git@github.com:gyl1041/video-pipelines.git av
cd av
bash deploy/install_dsw.sh
```

脚本做这些事（无 sudo）：
1. 建 venv（`/mnt/workspace/venvs/av`，持久）
2. 装 torch cu121 + 通用依赖
3. ffmpeg 缺失时用 conda 或静态包补上
4. 装 ComfyUI + Manager + IPAdapter_plus
5. 装 LatentSync（独立 venv）
6. 装 Node 20 + `npm install` + 预热 Remotion 浏览器
7. 写 `.env`（A10 24G 预设：LatentSync **1.6/512**）
8. 装 Claude Code skills 到 `~/.claude/skills`
9. 跑 `check_env.py` 自检

---

## 2. 下模型（约 40G，一次就够）

```bash
P=/mnt/workspace/venvs/av/bin/python
$P deploy/fetch_models.py --list                 # 看分组
$P deploy/fetch_models.py --group core --root /mnt/workspace/models          # 约 35G
$P deploy/fetch_models.py --group latentsync16 --root /mnt/workspace/models  # 1.6 权重 5G
```

下完按 `deploy/models.manifest` 核对目录（ModelScope 的目录名可能和 ComfyUI 期望不同）：

```
/mnt/workspace/models/
  comfyui/checkpoints/Juggernaut-XL_v9_*.safetensors
  comfyui/diffusion_models/wan2.1_i2v_480p_14B_fp8_e4m3fn.safetensors
  comfyui/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors
  comfyui/clip_vision/clip_vision_h.safetensors
  comfyui/vae/wan_2.1_vae.safetensors
  comfyui/loras/lightx2v_I2V_14B_480p_*.safetensors
  comfyui/upscale_models/RealESRGAN_x4plus.pth
  comfyui/ipadapter/ip-adapter-faceid-plusv2_sdxl.bin
  LatentSync/latentsync_unet_1.6.pt
  LatentSync/whisper/tiny.pt
  GFPGAN/GFPGANv1.4.pth
```

ComfyUI 通过 `extra_model_paths` 认路径：在 `$COMFY_DIR/extra_model_paths.yaml` 写
```yaml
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
```

---

## 3. 起 ComfyUI

```bash
source /mnt/workspace/av/.env
nohup /mnt/workspace/venvs/av/bin/python \
      /mnt/workspace/ComfyUI/ComfyUI/main.py --listen 127.0.0.1 --port 8188 \
      > /mnt/workspace/logs/comfy.log 2>&1 &

# 验收
curl -s http://127.0.0.1:8188/system_stats | head -c 300
```

想在自己电脑上看界面：DSW 实例详情 → **自定义服务** → 添加端口 `8188` → 得到一个带鉴权的 URL。

---

## 4. 装 Claude Code 并登录

```bash
npm i -g @anthropic-ai/claude-code

# 方式一：DeepSeek 中转（推荐，便宜）
export ANTHROPIC_BASE_URL=https://api.deepseek.com/anthropic
export ANTHROPIC_AUTH_TOKEN=sk-你的key

# 方式二：官方账号
claude          # 打开打印的链接授权
```

---

## 5. 跑第一集

```bash
cd /mnt/workspace/av
source .env
P=/mnt/workspace/venvs/av/bin/python

# 5.1 先只出 1 张静帧，确认画风（省钱）
$P tools/short_drama.py /mnt/workspace/data/projects/shortdrama/demo/ep01/shots.json --stage stills --only 1

# 5.2 确认后跑全流程（24G 用 --keep-servers，不用每镜重启 ComfyUI）
$P tools/short_drama.py <shots.json> --stage all --keep-servers

# 5.3 或者让 Claude 来干
claude
# 对它说：做一条短剧，题材：第九特区，30 秒
```

---

## 6. A10 24G 的关键参数（已写进 .env）

| 参数 | 值 | 原因 |
|---|---|---|
| `LAT_RESOLUTION` | 512 | 1.6 根治嘴糊 |
| `LAT_CONFIG` | stage2_512.yaml | 同上 |
| i2v 重启 | **不要**每镜重启 | 24G 够，重启白费时间 |
| 空镜超分 | `--engine ffmpeg` | 秒级，省 20 分钟/集 |

---

## 7. 收工前必做（不然一直扣额度）

1. **保存镜像**（实例详情 → 保存镜像）：下次开机选它，免装 20 分钟
2. **停止实例**：DSW 开着不动也扣计算时
3. 模型放 `/mnt/workspace/models`，停止后仍在（若挂 NAS 更稳）

---

## 8. 常见问题

| 现象 | 处理 |
|---|---|
| `apt-get` 报没权限 | 正常，DSW 不用 apt，脚本已绕过 |
| pip 很慢 | 脚本已设清华源；仍慢就 `export PIP_INDEX_URL=https://mirrors.huaweicloud.com/repository/pypi/simple` |
| ComfyUI 起不来 | 看 `/mnt/workspace/logs/comfy.log`，常见是缺 custom_nodes 依赖 |
| `torch.cuda.is_available()` False | 镜像选错（选了 CPU 镜像），重开实例选 PyTorch GPU 镜像 |
| 渲染黑屏 | `npx remotion browser ensure` 重跑；缺字体装 `fonts-noto-cjk`（如有 apt） |
| 显存不足 | 确认是 A10 24G；先跑 1.5（改 `LAT_*` 三个变量为 1.5 参数） |
| 计算时用太快 | 检查是否忘了停 ComfyUI / 实例 |
