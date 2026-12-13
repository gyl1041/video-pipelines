# CLAUDE RUNBOOK · 视频流水线安装与调试

> **你是执行者。** 本文档是唯一权威流程。按 STEP 顺序执行，不许跳步、不许合并。
> 每完成一个 STEP，必须输出一行状态：`STEP <n>: OK` 或 `STEP <n>: FAIL — <原因>`，
> 并把该行追加到状态文件 `/mnt/workspace/av/.install_state`。
> 若上下文丢失或会话中断：**先读 `.install_state`**，从第一个未 OK 的 STEP 继续。

---

## 0. 全局硬性规则（违反即停止）

**允许**：pip 安装到 venv、git clone/pull、curl 下载、软链、写 `.env`、启动/停止自己启动的进程、读日志。

**禁止**：
1. `sudo`、`apt-get`、`yum`（本机是容器，无权限）
2. `rm -rf` 任何用户目录；清理只能删 `_tmp/`、`__pycache__`、已确认的临时文件
3. 修改系统 python、卸载已有包
4. 未经用户确认，下载单文件 >20G 或总下载 >80G
5. 用 `curl ... | bash` 安装未知脚本
6. 跳过失败步骤继续往下（FAIL 必须解决或明确记录并等用户决定）
7. 在 8G/16G 卡上强开 LatentSync 1.6（显存不够，必须先问）

**遇到未知错误的标准动作**（不要猜、不要反复试）：
1. 收集三项证据：完整报错原文、相关日志尾部 30 行、当时执行的命令
2. 给用户 **2 个候选方案**（各附风险）
3. 停下等选择

**环境基线**（下文简称）：
```
REPO=/mnt/workspace/av
VENV=/mnt/workspace/venvs/av
PY=$VENV/bin/python
MODELS=/mnt/workspace/models
COMFY=/mnt/workspace/ComfyUI/ComfyUI
LAT=/mnt/workspace/LatentSync
DATA=/mnt/workspace/data
LOGS=/mnt/workspace/logs
```

---

## STEP 1 · 预检（不装任何东西）

执行并记录结果：

```bash
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv,noheader
python3 -V
df -h /mnt/workspace
command -v git curl ffmpeg ffprobe node npm
ls -d $REPO 2>/dev/null || echo "NO_REPO"
```

**判定表**：

| 检查 | 通过标准 | 不通过时 |
|---|---|---|
| GPU | 有卡且显存 ≥20000 MiB | **停止**，报告"需要 24G 以上实例" |
| 显存 20000–23000 | 可跑，但 1.6 只能串行 | 记录，STEP 7 用保守参数 |
| 显存 <20000 | 不能用 1.6 | **停止**，问用户是否接受 1.5 |
| Python | ≥3.10 | **停止**，报告需换镜像 |
| 磁盘 | 剩余 ≥150G | **停止**，问是否扩盘 |
| ffmpeg/ffprobe | 有 | 记录缺失，STEP 3 补 |
| node | ≥18 | 记录，STEP 3 装 |

输出：`STEP 1: OK`（或 FAIL + 具体哪项）。

---

## STEP 2 · 代码与环境变量

```bash
mkdir -p $LOGS $DATA
cd /mnt/workspace
[ -d $REPO ] || git clone https://github.com/gyl1041/video-pipelines.git av
cd $REPO && git pull --ff-only
ls deploy/QUICKSTART_DSW.md deploy/env_checklist.md  # 必须存在
```

**判定**：两个文件存在 → OK。否则 FAIL（仓库不对/分支不对）。

同时确认 Claude 的 LLM 配置（只检查，不改）：
```bash
grep -q ANTHROPIC_BASE_URL ~/.claude/settings.json && echo CLAUDE_LLM_OK || echo CLAUDE_LLM_MISSING
```
`MISSING` 时**询问用户**要 DeepSeek key，然后写入 `~/.claude/settings.json`（见 `deploy/DSW.md` 第 4 节），不要自行编造。

输出：`STEP 2: OK`

---

## STEP 3 · 安装（一条命令，15–20 分钟）

```bash
cd $REPO
bash deploy/install_dsw.sh 2>&1 | tee $LOGS/install.log
echo "EXIT=$?"
```

**必须从 `install.log` 中确认以下 6 行出现**（用 grep 逐个验证）：

```bash
grep -c "torch 安装完成\|torch" $LOGS/install.log      >/dev/null
ls $PY                                                 # venv 存在
ls $COMFY/main.py                                      # ComfyUI 存在
ls $LAT/batch_infer.py                                 # LatentSync 存在
command -v node >/dev/null && node -v                  # node 可用
ls $REPO/.env                                          # 配置已生成
```

全部满足 → OK。任一缺失 → **不要重跑整个脚本**，定位到 `install.log` 中对应段落，只补那一步。

输出：`STEP 3: OK`

---

## STEP 4 · 环境自检与修复（循环直到全绿）

```bash
cd $REPO && $PY deploy/check_env.py
```

规则：**一次只修一项**，修完重新跑 `check_env.py`，直到不再有 `[FAIL]`。

常见 FAIL → 修复映射（按顺序试，每次只做一个）：

| FAIL 项 | 第一条修法 | 第二条修法 |
|---|---|---|
| `torch` 导入失败 | `$VENV/bin/pip install torch==2.5.1 torchvision==0.20.1 --index-url https://download.pytorch.org/whl/cu121` | 换 `mirrors.huaweicloud.com/repository/pypi/simple` 源重装 |
| `torch … available=False` | 确认实例是 GPU 镜像；`python -c "import torch;print(torch.version.cuda)"` | 报告用户"镜像不对，需重开实例" |
| `ffmpeg`/`ffprobe` 缺失 | `conda install -y -c conda-forge ffmpeg` | 下载静态包到 `/mnt/workspace/bin` 并加 PATH |
| `python 包 cv2` | `pip install opencv-python-headless` | 同 huaweicloud 源 |
| `LatentSync 配置` | `ls $LAT/configs/unet/`；若无 `stage2_512.yaml` → `cd $LAT && git pull` | 重新 clone 1.6 版本 |
| `LatentSync 权重` | STEP 5 下载（此时允许 FAIL，记录"待 STEP 5"） | — |
| `ComfyUI` 未就绪 | 允许 FAIL（STEP 6 启动） | — |
| 磁盘不足 | 停止并报告 | — |

**注意**：`LatentSync 权重`、`ComfyUI 未就绪`、`vLLM 未就绪` 这三项在 STEP 5/6 之前 FAIL 属于正常，不算失败。

输出：`STEP 4: OK（剩余允许项：<列出>）`

---

## STEP 5 · 模型下载与校验

### 5.1 下载

```bash
cd $REPO
$PY deploy/fetch_models.py --group core --root $MODELS 2>&1 | tee -a $LOGS/models.log
$PY deploy/fetch_models.py --group latentsync16 --root $MODELS 2>&1 | tee -a $LOGS/models.log
```

失败处理：ModelScope 报错 → 改用 HF 镜像
```bash
HF_ENDPOINT=https://hf-mirror.com $VENV/bin/huggingface-cli download <repo_id> --local-dir <目标目录>
```
若 `huggingface-cli` 不存在：`pip install -U huggingface_hub`。

### 5.2 校验（关键：文件名/目录必须对）

```bash
ls -lh $MODELS/comfyui/checkpoints/ $MODELS/comfyui/diffusion_models/ \
       $MODELS/comfyui/text_encoders/ $MODELS/comfyui/clip_vision/ \
       $MODELS/comfyui/vae/ $MODELS/comfyui/loras/ \
       $MODELS/comfyui/upscale_models/ $MODELS/comfyui/ipadapter/ \
       $MODELS/GFPGAN/ $LAT/checkpoints/
```

对照 `deploy/models.manifest` 的大小表，**实际大小差异 >20% 视为失败**（多半是 LFS 指针文件或下载中断）。

若 ModelScope 下载成了 `xxx/.cache/...` 嵌套结构，把真实文件移到 manifest 指定路径（用 `mv`，不要复制，省磁盘）。

### 5.3 LatentSync 权重名对齐（1.6 关键）

```bash
ls $LAT/checkpoints/*.pt
```
- 若文件名与 `.env` 的 `LAT_CKPT` 不一致 → **改 `.env` 里的 `LAT_CKPT` 为该实际文件名**（不要重命名权重，避免与其他工具冲突）
- 若只有 1.5 的 `latentsync_unet.pt`（~4.7G）而你下的是 1.6 → 确认下载是否成功

输出：`STEP 5: OK（1.6 权重=<文件名>, 大小=<x>G）`

---

## STEP 6 · ComfyUI 启动与连通

### 6.1 写模型路径映射

```bash
cat > $COMFY/extra_model_paths.yaml <<'EOF'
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

### 6.2 启动（幂等：已在跑就复用）

```bash
curl -sf http://127.0.0.1:8188/system_stats >/dev/null \
  && echo "ALREADY_RUNNING" \
  || nohup $PY $COMFY/main.py --listen 127.0.0.1 --port 8188 > $LOGS/comfy.log 2>&1 &

for i in $(seq 1 36); do
  curl -sf http://127.0.0.1:8188/system_stats >/dev/null && { echo COMFY_READY; break; }
  sleep 5
done
```

### 6.3 判定与诊断

- 成功：打印 `COMFY_READY` 且 `curl ... | head -c 200` 返回 JSON
- 失败：`tail -40 $LOGS/comfy.log`

| 日志关键词 | 原因 | 修复 |
|---|---|---|
| `ModuleNotFoundError` | 缺依赖 | 在 venv 里装该包，重启 |
| `Address already in use` | 端口占用 | `pkill -f "main.py --listen"` 后重启 |
| `CUDA out of memory` | 有别的进程占显存 | `nvidia-smi` 查进程，问用户是否可杀 |
| `No module named 'custom_nodes...'` | 节点依赖缺失 | `cd custom_nodes/<节点> && pip install -r requirements.txt` |

再确认模型被识别：
```bash
curl -s http://127.0.0.1:8188/object_info/CheckpointLoaderSimple | head -c 400
```
返回里应出现 `Juggernaut` 字样。没有 → 路径映射错。

输出：`STEP 6: OK`

---

## STEP 7 · 最小链路验证（省钱，先不碰口型）

### 7.1 生成 demo 剧本

```bash
mkdir -p $DATA/projects/shortdrama/demo/ep01
cat > $DATA/projects/shortdrama/demo/ep01/shots.json <<'EOF'
{
  "series": "演示", "episode": 1,
  "shots": [
    {"speaker":"旁白","cast":[],"scene":"loc","text":"深夜的办公室，只剩一盏灯还亮着。",
     "visual":"dim empty office at night, one desk lamp glowing, rain on window, cinematic, semi-realistic 2.5d render, no face",
     "camera":"push_in_slow","i2v_prompt":"台灯光晕轻轻晃动，窗外雨点划过玻璃",
     "shot_size":"medium","lip":false},
    {"speaker":"旁白","cast":[],"scene":"loc","text":"桌上的电话突然响了。",
     "visual":"extreme close-up of a black telephone ringing on a metal desk, cold light, no face, cinematic",
     "camera":"push_in_quick","i2v_prompt":"电话震动，旁边纸张被气流吹动",
     "shot_size":"extreme_close","lip":false}
  ]
}
EOF
```

### 7.2 单镜静帧

```bash
cd $REPO && set -a && . .env && set +a
$PY tools/short_drama.py $DATA/projects/shortdrama/demo/ep01/shots.json --stage stills --only 1
```
判定：`stills/` 或 `public/images/demo-ep01/` 下出现 png，且 `ffprobe` 尺寸 ≥1024。

### 7.3 单镜 i2v

```bash
$PY tools/short_drama.py .../shots.json --stage i2v --only 1
```
判定：`clips/scene-01.mp4` 存在且时长 ≥2s。失败看 STEP 6 表 + `$LOGS/comfy.log`。

### 7.4 渲染

```bash
$PY tools/short_drama.py .../shots.json --stage render --only 1
```
判定：`out/final.mp4` 或 `out/raw.mp4` 生成，`ffprobe` 可读。

输出：`STEP 7: OK（静帧/i2v/渲染 三项通过）`

---

## STEP 8 · 启用 LatentSync 1.6 并验证（嘴部根治）

### 8.1 确认环境变量

```bash
cd $REPO && set -a && . .env && set +a
echo "LAT_CONFIG=$LAT_CONFIG"; echo "LAT_CKPT=$LAT_CKPT"; echo "LAT_RESOLUTION=$LAT_RESOLUTION"
```
必须是 `stage2_512.yaml` / 实际权重名 / `512`。不符 → 改 `.env` 后重新 source。

### 8.2 造一个"说话镜头"的小样本

用带 `lip: true` 的 2 镜 shots.json（或用户提供的成片剧本的说话镜），执行：

```bash
$PY tools/short_drama.py <shots_with_lip> --stage tts
$PY tools/short_drama.py <shots_with_lip> --stage stills --only <说话镜号>
$PY tools/short_drama.py <shots_with_lip> --stage i2v    --only <说话镜号>
$PY tools/short_drama.py <shots_with_lip> --stage lipsync --only <说话镜号> --ls-steps 20 --ls-guidance 1.5
```

> 说明：`lipsync` 阶段会自动 `pkill ComfyUI`（24G 不够同时驻留），跑完你需要重新启动 ComfyUI。

### 8.3 验证 1.6 真的生效（两项都要满足）

```bash
grep -E "res=|ckpt=|guidance=" $DATA/projects/<项目>/<集>/_tmp/lipsync/latentsync.log | head
```
1. 出现 `res=512`
2. `ckpt` 指向 1.6 权重

再验输出：
```bash
ffprobe -v error -show_entries stream=width,height,r_frame_rate -of default=nw=1 <clip>
```
判定：分辨率未被降级、帧率 25、时长 ≥ 台词时长×0.88。

### 8.4 OOM 降级路径（按顺序，每步验证）

1. `--ls-steps 16`
2. `--ls-no-deepcache`（更省显存，更慢）
3. 关闭一切占用显存的进程（问用户）
4. 退回 1.5：`.env` 三项改 `stage2.yaml` / `latentsync_unet.pt` / `256`，并**告知用户"1.6 跑不动，已降级 1.5"**

输出：`STEP 8: OK（res=512 已确认）`

---

## STEP 9 · 全流程一集 + 验收

```bash
cd $REPO && set -a && . .env && set +a
$PY tools/short_drama.py <shots.json> --stage all --keep-servers 2>&1 | tee $LOGS/run_ep01.log
```

每完成一个 stage 输出一行进度：`STAGE <name> done in <t>s`。

### 验收标准（全部满足才算完成）

| 项 | 命令 | 标准 |
|---|---|---|
| 成片存在 | `ls -lh <ep>/out/final.mp4` | 存在 |
| 分辨率 | `ffprobe -show_entries stream=width,height` | 1920x1080 |
| 时长 | `ffprobe -show_entries format=duration` | 与剧本估算差 <15% |
| 音频 | `ffprobe -show_entries stream=codec_type` | 有 audio |
| 字幕 | 抽 2 帧目检 | 有字幕且不溢出 |
| 口型 | 抽说话镜 2 帧 | 嘴部清晰、无重影 |
| QC | `tools/qc.py <final>` | 输出 PASS |

不达标 → 按项定位（分辨率→超分；时长→TTS/字幕；口型→STEP 8）。

输出：`STEP 9: OK（final.mp4 <时长>/<大小>）`

---

## STEP 10 · 收尾

1. 再次运行 `$PY deploy/check_env.py`，保存输出到 `$LOGS/final_check.log`
2. 汇总本次改动（新建/修改的文件清单）
3. 明确提醒用户：
   - **实例详情 → 保存镜像**（下次免装）
   - **停止实例**（不停会持续扣计算时）
4. 给出"下次开机最快恢复"命令清单：
```bash
set -a; . /mnt/workspace/av/.env; set +a
nohup /mnt/workspace/venvs/av/bin/python /mnt/workspace/ComfyUI/ComfyUI/main.py --listen 127.0.0.1 --port 8188 > /mnt/workspace/logs/comfy.log 2>&1 &
cd /mnt/workspace/av && claude
```

输出：`STEP 10: OK`

---

## 附录 A · 错误码速查

| 现象 | 根因 | 处理 |
|---|---|---|
| `401` (DeepSeek) | key 错/用了 API_KEY | 用 `ANTHROPIC_AUTH_TOKEN` |
| `404` `/v1/messages` | Base URL 缺 `/anthropic` | 补全 |
| `model not found` | 模型名写成 claude-* | 用 `deepseek-chat` |
| `access violation` (ComfyUI) | 显存不足同时加载 T5+CLIPVision | 24G 正常；8/16G 需逐镜重启 |
| `onnx` 导入崩溃 | onnx 2.x 配 numpy1 | `pip install onnx==1.16.2` |
| `mediapipe` 装不上 | PyPI 已下架 | 推理不需要，剔除 |
| 中文路径失败 (LatentSync) | 内部 `shell=True` | 工作目录必须 ASCII |
| 渲染黑屏 | 缺 chromium | `npx remotion browser ensure` |
| 字幕溢出 | 单行过长 | 用内置切分，不要手改 SRT |
| `final.mp4` 被占用 | 上次进程未退 | 写 `final.tmp.mp4` 再 `os.replace` |

---

## 附录 B · 关键路径速查

```
项目产物    $DATA/projects/<pipeline>/<项目>/<epXX>/
中间文件    <ep>/_tmp/{lipsync,upscale,face_still}/
日志        $LOGS/*.log, <ep>/_tmp/lipsync/latentsync.log
成片        <ep>/out/final.mp4
配置        $REPO/.env
skills      ~/.claude/skills/video-{intro,science,novel,shortdrama}/SKILL.md
```

---

## 附录 C · 状态文件格式

`.install_state` 每行一条，顺序追加：

```
2026-12-13T16:30:00 STEP 1: OK  (A10 23028MiB / py3.10 / 剩余 180G)
2026-12-13T16:31:10 STEP 2: OK
2026-12-13T16:52:00 STEP 3: OK  (install.log 无 error)
2026-12-13T16:55:00 STEP 4: OK  (允许项：LatentSync 权重、ComfyUI)
```

**会话恢复规则**：读该文件 → 找第一个未 OK 的 STEP → 从它继续；已 OK 的步骤不重做（除非用户要求）。
