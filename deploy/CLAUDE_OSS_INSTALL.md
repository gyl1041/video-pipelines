# CLAUDE RUNBOOK · 从 OSS 恢复文件并完成安装

> **你是执行者。** 本文件用于：用户已把模型/素材上传到 OSS，你要把它们拉到本机、
> 校验、安装代码、配置路径、跑通一镜。
> 每步输出 `STEP n: OK|FAIL — <原因>`，并追加到 `/mnt/workspace/av/.install_state`。
> 中断后先读 `.install_state`，从第一个未 OK 的 STEP 继续。

---

## 0. 硬性规则

**禁止**：`sudo`、`apt-get`、`rm -rf` 用户目录、`curl|bash` 未知脚本、跳过校验直接跑。
**必须先问用户**：AccessKey（你**不能**编造、也不要让用户把密钥贴进聊天——让他在终端里自己 `ossutil config`）。
**遇到未知错误**：收证据（报错原文 + 日志 30 行 + 命令）→ 给 2 个方案 → 停下等选择。

**已知参数**（沿用用户提供，若不符以用户为准）：
```
BUCKET=oss-pai-jacieqpkkcv878cc2s-cn-hangzhou
PREFIX=av/
WORK=/mnt/workspace
REPO=$WORK/av
MODELS=$WORK/models
VENV=$WORK/venvs/av
```

---

## STEP 1 · 探测环境与地域（决定用哪个 endpoint）

```bash
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
df -h /mnt/workspace | tail -1
# 实例所在地域（ECS 元数据，DSW 通常可用）
curl -s --max-time 3 http://100.100.100.200/latest/meta-data/region-id || echo "META_UNAVAILABLE"
command -v ossutil || echo "NO_OSSUTIL"
```

**判定**：

| 情况 | 动作 |
|---|---|
| region-id = `cn-hangzhou` | 用 **内网** endpoint `oss-cn-hangzhou-internal.aliyuncs.com`（免费） |
| region-id ≠ 杭州 或取不到 | **停下来问用户**：① 是否接受公网下载（约 ¥0.8/GB，41G≈¥33）；② 或把 bucket 换到实例同地域 |
| 磁盘剩余 < 80G | 停止，报告需要扩盘 |
| 无 ossutil | 执行 STEP 2 安装 |

输出：`STEP 1: OK（region=<x>, endpoint=<y>, 剩余<z>G）`

---

## STEP 2 · 安装并配置 ossutil（仅在缺失时）

```bash
cd /tmp
curl -fsSL -o ossutil.zip https://gosspublic.alicdn.com/ossutil/1.7.19/ossutil-v1.7.19-linux-amd64.zip
unzip -o -q ossutil.zip && chmod +x ossutil64 && mv -f ossutil64 /usr/local/bin/ossutil
ossutil --version
```

**配置**：不要替用户填密钥。输出以下提示给用户，让他在终端自行执行：

```
请在终端执行（密钥只写进本机配置文件，不要贴给我）：
  ossutil config
    Endpoint: <STEP 1 决定的 endpoint>
    AccessKeyId / AccessKeySecret: 你的 RAM 子账号
    stsToken: 回车
配好后回复我"已配置"。
```

然后验证：
```bash
ossutil ls oss://$BUCKET/$PREFIX -e <endpoint> | tail -5
```
能列出对象 → OK；报 `AccessDenied` → 让用户检查该子账号是否授权了该 bucket。

输出：`STEP 2: OK（ossutil v..., 可列目录）`

---

## STEP 3 · 下载到临时目录（避免与代码目录冲突）

> ⚠️ OSS 里的结构是 `av/models/...`、`av/data/...`。
> **不要**直接下载到 `/mnt/workspace/`（会生成 `/mnt/workspace/av/models`，和代码目录 `/mnt/workspace/av` 冲突）。

```bash
mkdir -p /mnt/workspace/_oss
ossutil cp -r oss://$BUCKET/$PREFIX /mnt/workspace/_oss/ \
  --jobs 4 --checkpoint-dir /mnt/workspace/_oss/.ckp -e <endpoint>
```

断点续传：命令中断后**重复执行同一条**即可（checkpoint 会跳过已完成分片）。

下载后确认结构：
```bash
find /mnt/workspace/_oss -maxdepth 3 -type d | sort | head -20
du -sh /mnt/workspace/_oss
```

输出：`STEP 3: OK（下载 <x>G, 文件 <n> 个）`

---

## STEP 4 · 校验完整性（不合格就停）

```bash
cd /mnt/workspace/_oss/av 2>/dev/null || cd /mnt/workspace/_oss
ls -lh models/comfyui/checkpoints/ models/comfyui/diffusion_models/ \
       models/comfyui/text_encoders/ models/comfyui/clip_vision/ \
       models/comfyui/vae/ models/comfyui/loras/Lightx2v/ \
       models/comfyui/upscale_models/ models/comfyui/ipadapter/ \
       models/GFPGAN/ models/LatentSync/ models/LatentSync/whisper/ \
       models/comfyui/insightface/models/buffalo_l/
find . -type f | wc -l
```

**必须存在且大小接近（±20%）**：

| 文件 | 期望 |
|---|---|
| `Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors` | 6.6G |
| `Wan2_1-I2V-14B-480P_fp8_e4m3fn.safetensors` | 15.8G |
| `umt5_xxl_fp8_e4m3fn_scaled.safetensors` | 6.3G |
| `clip_vision_h.safetensors` | 1.2G |
| `CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors` | 3.7G |
| `wan_2.1_vae.safetensors` | 242M |
| `loras/Lightx2v/lightx2v_I2V_14B_480p_*.safetensors` | 704M |
| `ip-adapter-faceid-plusv2_sdxl.bin` | 1.4G |
| `RealESRGAN_x4plus.pth` / `x2plus.pth` | 64M 各 |
| `GFPGANv1.4.pth` | 332M |
| `LatentSync/latentsync_unet.pt` | 4.8G（1.5，备份） |
| `LatentSync/whisper/tiny.pt` | 72M |

不一致（常见：只有几百字节 = LFS 指针/上传中断）→ **停，让用户重传该文件**。

输出：`STEP 4: OK（<n> 个文件，<x>G）`

---

## STEP 5 · 归位到 /mnt/workspace

```bash
mkdir -p /mnt/workspace/{models,data,assets}
# 用 -n 避免覆盖已有；mv 比重命名快
[ -d /mnt/workspace/_oss/av/models ] && cp -r -n /mnt/workspace/_oss/av/models/. /mnt/workspace/models/
[ -d /mnt/workspace/_oss/av/data ]   && cp -r -n /mnt/workspace/_oss/av/data/.   /mnt/workspace/data/
[ -d /mnt/workspace/_oss/av/assets ] && cp -r -n /mnt/workspace/_oss/av/assets/. /mnt/workspace/assets/
du -sh /mnt/workspace/models /mnt/workspace/data /mnt/workspace/assets
```

确认无误后再删临时目录（**先问用户**）：
```bash
# 待用户确认后执行
rm -rf /mnt/workspace/_oss
```

输出：`STEP 5: OK（models <x>G）`

---

## STEP 6 · 安装代码（不重复下模型）

```bash
cd /mnt/workspace
[ -d av ] || git clone https://github.com/gyl1041/video-pipelines.git av
cd av && git pull --ff-only
bash deploy/install_dsw.sh 2>&1 | tee /mnt/workspace/logs/install.log
```

> `install_dsw.sh` 只装环境与依赖，**不下载模型**（模型已由 OSS 提供）。
> 它会重写 `.env`，确认里面 `AV_MODELS=/mnt/workspace/models`。

```bash
grep -E "^(AV_MODELS|AV_DATA|LAT_)" .env
```

输出：`STEP 6: OK`

---

## STEP 7 · 接通 ComfyUI 模型路径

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
  insightface: insightface
EOF
```

启动（幂等）：
```bash
mkdir -p /mnt/workspace/logs
curl -sf http://127.0.0.1:8188/system_stats >/dev/null && echo ALREADY \
 || nohup /mnt/workspace/venvs/av/bin/python /mnt/workspace/ComfyUI/ComfyUI/main.py \
      --listen 127.0.0.1 --port 8188 > /mnt/workspace/logs/comfy.log 2>&1 &
for i in $(seq 1 36); do curl -sf http://127.0.0.1:8188/system_stats >/dev/null && { echo READY; break; }; sleep 5; done
```

验证模型被识别：
```bash
curl -s http://127.0.0.1:8188/object_info/CheckpointLoaderSimple | grep -o "Juggernaut[^\"]*" | head -2
curl -s http://127.0.0.1:8188/object_info/UNETLoader | grep -o "Wan2_1-I2V[^\"]*" | head -2
```
两个都能 grep 到 → 路径映射正确。

输出：`STEP 7: OK（ComfyUI ready, 模型可见）`

---

## STEP 8 · 补 1.6 口型权重（唯一需要联网下载的）

> OSS 里只有 1.5。1.6（512，根治嘴糊）需下载约 5G。

```bash
cd /mnt/workspace/av
/mnt/workspace/venvs/av/bin/python deploy/fetch_models.py --group latentsync16 --root /mnt/workspace/models
ls -lh /mnt/workspace/LatentSync/checkpoints/*.pt
```

然后对齐文件名（**以实际文件名为准**，不要让脚本猜）：
```bash
# 若 1.6 文件名不是 latentsync_unet_1.6.pt，改 .env
sed -i "s#^LAT_CKPT=.*#LAT_CKPT=checkpoints/<实际文件名>#" /mnt/workspace/av/.env
grep LAT_ /mnt/workspace/av/.env
```

失败处置：ModelScope 不通 → 用 HF 镜像
```bash
HF_ENDPOINT=https://hf-mirror.com /mnt/workspace/venvs/av/bin/pip install -U huggingface_hub
HF_ENDPOINT=https://hf-mirror.com /mnt/workspace/venvs/av/bin/huggingface-cli download ByteDance/LatentSync-1.6 --local-dir /mnt/workspace/LatentSync
```

输出：`STEP 8: OK（1.6 权重 <文件名>）`

---

## STEP 9 · 冒烟测试（先空镜，再口型）

```bash
cd /mnt/workspace/av && set -a && . .env && set +a
P=/mnt/workspace/venvs/av/bin/python
DEMO=/mnt/workspace/data/projects/shortdrama/demo/ep01/shots.json
```

若 demo 不存在，用 `deploy/QUICKSTART_DSW.md` 第 8 节的 heredoc 生成。

```bash
# 9.1 静帧
$P tools/short_drama.py $DEMO --stage stills --only 1
# 9.2 i2v
$P tools/short_drama.py $DEMO --stage i2v --only 1
# 9.3 验证 1.6：需一个 lip=true 的镜头（问用户要，或用他的 ep02 shots.json）
$P tools/short_drama.py <带口型的 shots.json> --stage lipsync --only <镜号> --ls-steps 20
grep -E "res=|ckpt=" <ep>/_tmp/lipsync/latentsync.log | head
```

判定：`res=512` 且 ckpt 指向 1.6 → OK。OOM 则 `--ls-steps 16` → 再不行降级 1.5 并告知用户。

输出：`STEP 9: OK（静帧/i2v/1.6 口型 全部验证）`

---

## STEP 10 · 收尾报告

1. 汇总：下载字节数、文件数、安装耗时、1.6 是否生效
2. 给出下次开机恢复命令：
```bash
set -a; . /mnt/workspace/av/.env; set +a
nohup /mnt/workspace/venvs/av/bin/python /mnt/workspace/ComfyUI/ComfyUI/main.py --listen 127.0.0.1 --port 8188 > /mnt/workspace/logs/comfy.log 2>&1 &
cd /mnt/workspace/av && claude
```
3. 提醒：**保存镜像**、**停止实例**

输出：`STEP 10: OK`

---

## 附录 · endpoint 选择表

| 实例地域 | bucket 地域 | endpoint | 流量费 |
|---|---|---|---|
| 杭州 | 杭州 | `oss-cn-hangzhou-internal.aliyuncs.com` | 免费 |
| 上海 | 杭州 | 无内网互通 → 用 `oss-cn-hangzhou.aliyuncs.com` | ¥0.8/GB |
| 上海 | 上海 | `oss-cn-shanghai-internal.aliyuncs.com` | 免费 |
| 其他 | 任意 | 公网 endpoint | ¥0.8/GB |

> 结论：**bucket 和实例必须同地域**才能免费。你现在 bucket 在杭州，如果实例在上海，建议二选一：
> ① 把 bucket 换到上海重传（上传免费，但重传耗时）；② 接受约 ¥33 流量费。

## 附录 · 常见问题

| 现象 | 原因 | 处理 |
|---|---|---|
| `AccessDenied` | 子账号未授权 bucket | 加 `AliyunOSSFullAccess` 或 bucket 级策略 |
| 下载后文件只有几百字节 | 上传中断/LFS 指针 | 该文件重传 |
| `NoSuchBucket` | bucket 名/地域写错 | 核对名称与 endpoint |
| 内网 endpoint 超时 | 不同地域 | 换公网 endpoint |
| ComfyUI 看不到模型 | extra_model_paths 路径错 | 检查 base_path 与 `ls` |
