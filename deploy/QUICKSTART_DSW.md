# DSW 从零到出片（含 LatentSync 1.6 嘴部根治）

> ⚠️ **当前版本完整安装流程、33 个模型清单、P6 改造与全部详细参数请以 `DSW/` 目录为准**：
> [`DSW/README.md`](../DSW/README.md) · [`DSW/MODELS.md`](../DSW/MODELS.md) · [`DSW/PIPELINE_AND_PARAMS.md`](../DSW/PIPELINE_AND_PARAMS.md)
> 一键：`bash deploy/install_cloud_all.sh`。本页为较早的最短跑通记录，其中旧模型名/体积/3 镜 demo 可能已过时（以 `deploy/models.manifest` 为准）。

> 前提：PAI-DSW 实例已启动（**A10 24G**，镜像 PyTorch 2.x / Ubuntu 22.04），已装好 Claude Code。
> 全程不需要 sudo。

---

## 0. 先做三项检查

```bash
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
python3 -V
df -h /mnt/workspace
```
期望：A10 / 23xxx MiB；Python 3.10+；/mnt/workspace 剩余 ≥ 150G。

---

## 1. 拉代码

```bash
cd /mnt/workspace
git clone https://github.com/gyl1041/video-pipelines.git av
cd av
```

---

## 2. 配 DeepSeek（给 Claude 用）

```bash
mkdir -p ~/.claude
cat > ~/.claude/settings.json <<'EOF'
{
  "env": {
    "ANTHROPIC_BASE_URL": "https://api.deepseek.com/anthropic",
    "ANTHROPIC_AUTH_TOKEN": "sk-替换成你的key",
    "ANTHROPIC_MODEL": "deepseek-chat",
    "ANTHROPIC_SMALL_FAST_MODEL": "deepseek-chat",
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    "API_TIMEOUT_MS": "600000"
  }
}
EOF
claude -p "只回答两个字：正常"
```

---

## 3. 一键安装（约 15–20 分钟）

```bash
bash deploy/install_dsw.sh
```

装完自检：
```bash
/mnt/workspace/venvs/av/bin/python deploy/check_env.py
```

**必须通过的三项：**
- `torch … available=True`
- `ffmpeg` / `ffprobe` 有路径
- `LatentSync 配置` / `LatentSync 权重` 存在（此时权重还没下，允许 FAIL）

---

## 4. 下模型（含 1.6）

```bash
P=/mnt/workspace/venvs/av/bin/python
$P deploy/fetch_models.py --group core --root /mnt/workspace/models            # 约 35G
$P deploy/fetch_models.py --group latentsync16 --root /mnt/workspace/models    # 1.6 权重 ≈5G
```

核对 1.6 权重真实文件名（**很重要**）：
```bash
ls -lh /mnt/workspace/LatentSync/checkpoints/
ls /mnt/workspace/LatentSync/configs/unet/
```
- 若权重叫 `latentsync_unet.pt`，把 `.env` 里 `LAT_CKPT` 改成这个名字
- 若没有 `stage2_512.yaml`，说明拿的是 1.5 仓库，需要 `git -C /mnt/workspace/LatentSync pull` 或重新 clone 1.6 分支

---

## 5. 让 ComfyUI 认得模型

```bash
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
```

---

## 6. 起 ComfyUI

```bash
mkdir -p /mnt/workspace/logs
nohup /mnt/workspace/venvs/av/bin/python \
      /mnt/workspace/ComfyUI/ComfyUI/main.py \
      --listen 127.0.0.1 --port 8188 \
      > /mnt/workspace/logs/comfy.log 2>&1 &

for i in $(seq 1 24); do
  curl -sf http://127.0.0.1:8188/system_stats >/dev/null && { echo READY; break; }
  sleep 5
done
curl -s http://127.0.0.1:8188/system_stats | head -c 300
```

---

## 7. 每开一个新终端，先加载环境

```bash
set -a; . /mnt/workspace/av/.env; set +a
```
（想省事就写进 `~/.bashrc`）

**1.6 必须确认这三个变量生效：**
```bash
echo $LAT_CONFIG $LAT_CKPT $LAT_RESOLUTION
# 期望：configs/unet/stage2_512.yaml  checkpoints/latentsync_unet_1.6.pt  512
```

---

## 8. 跑一个最小 demo（3 镜 / 12 秒）

```bash
mkdir -p /mnt/workspace/data/projects/shortdrama/demo/ep01
cat > /mnt/workspace/data/projects/shortdrama/demo/ep01/shots.json <<'EOF'
{
  "series": "演示",
  "episode": 1,
  "shots": [
    {"speaker": "旁白", "cast": [], "scene": "loc",
     "text": "深夜的办公室，只剩一盏灯还亮着。",
     "visual": "dim empty office at night, one desk lamp glowing, rain on the window, cinematic, semi-realistic 2.5d render, no face",
     "camera": "push_in_slow", "i2v_prompt": "台灯光晕轻轻晃动，窗外雨点划过玻璃",
     "shot_size": "medium", "lip": false},
    {"speaker": "旁白", "cast": [], "scene": "loc",
     "text": "桌上的电话突然响了。",
     "visual": "extreme close-up of a black telephone on a metal desk ringing, cold light, no face, cinematic",
     "camera": "push_in_quick", "i2v_prompt": "电话震动，听筒旁的纸张被气流吹动",
     "shot_size": "extreme_close", "lip": false},
    {"speaker": "旁白", "cast": [], "scene": "loc",
     "text": "这一刻，很多事情开始改变。",
     "visual": "wide night city street in rain, empty, cold blue grey tone, cinematic, no face",
     "camera": "pan_right", "i2v_prompt": "雨夜街道，远处车灯缓缓划过",
     "shot_size": "wide", "lip": false}
  ]
}
EOF
```

> 这个 demo 全是空镜，**不涉及口型和角色**，用来验证链路（出图→i2v→超分→渲染）。

跑：
```bash
cd /mnt/workspace/av
set -a; . .env; set +a
P=/mnt/workspace/venvs/av/bin/python
$P tools/short_drama.py /mnt/workspace/data/projects/shortdrama/demo/ep01/shots.json \
   --stage all --keep-servers
```
成片：`/mnt/workspace/data/projects/shortdrama/demo/ep01/out/final.mp4`

---

## 9. 启用 1.6 口型（嘴部根治）

只要 `.env` 里三个变量对，跑口型阶段时自动用 1.6：

```
LAT_CONFIG=configs/unet/stage2_512.yaml
LAT_CKPT=checkpoints/latentsync_unet_1.6.pt
LAT_RESOLUTION=512
```

**注意 A10 24G 的内存纪律**（脚本已自动处理，但你要知道）：
- 口型开始前会 `pkill ComfyUI`，否则 20G+6G 必 OOM
- 口型跑完要重新起 ComfyUI（超分阶段需要）
- `short_drama.py --stage lipsync` 已内置 kill，无需手动

验证 1.6 真的生效（看日志这两行）：
```bash
grep -E "res=|ckpt=" /mnt/workspace/data/projects/<项目>/<集>/_tmp/lipsync/latentsync.log | head
# 期望看到 res=512
```

---

## 10. 正式跑你要的剧

```bash
$P tools/short_drama.py /mnt/workspace/data/projects/shortdrama/<剧名>/ep01/shots.json \
   --stage all --keep-servers --ls-steps 20 --ls-guidance 1.5
```

分阶段更省钱：
```bash
$P tools/short_drama.py <shots.json> --stage stills   --only 1,3,5   # 先看画风
$P tools/short_drama.py <shots.json> --stage i2v      --only 1,3,5
$P tools/short_drama.py <shots.json> --stage lipsync                # 1.6 在这
$P tools/short_drama.py <shots.json> --stage face
$P tools/short_drama.py <shots.json> --stage upscale --engine ffmpeg --only <空镜号>
$P tools/short_drama.py <shots.json> --stage render && \
$P tools/short_drama.py <shots.json> --stage sfx    && \
$P tools/short_drama.py <shots.json> --stage qc
```

---

## 11. 验收

```bash
F=/mnt/workspace/data/projects/shortdrama/<剧>/ep01/out/final.mp4
ffprobe -v error -show_entries format=duration,size:stream=width,height,r_frame_rate -of default=nw=1 "$F"
# 看嘴部：抽 3 帧放大
ffmpeg -y -v error -ss 3 -i "$F" -frames:v 1 /tmp/a.png
```

---

## 12. 收工（必做，否则一直扣额度）

1. 实例详情 → **保存镜像**（下次免装 20 分钟）
2. **停止实例**
3. `/mnt/workspace` 内容保留（挂 NAS 更稳）

---

## 13. 出问题时的降级方案

| 症状 | 处理 |
|---|---|
| 口型 OOM（显存不足） | 改回 1.5：`LAT_CONFIG=configs/unet/stage2.yaml`、`LAT_CKPT=checkpoints/latentsync_unet.pt`、`LAT_RESOLUTION=256` |
| 1.6 重量级但太慢 | `--ls-steps 16 --ls-guidance 1.2`（质量略降，速度 +30%） |
| i2v 崩 ComfyUI | 24G 一般不会；若崩，改成分镜跑（`--only N` 逐镜） |
| 超分太慢 | 空镜全用 `--engine ffmpeg`；有脸镜才用 esrgan |
| 模型目录名不对 | 看 `deploy/models.manifest` 一一对照 |
