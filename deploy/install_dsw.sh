#!/usr/bin/env bash
# ============================================================
# 阿里云 PAI-DSW 专用安装（无 sudo、无 apt、无 Docker）
# 适用：A10 24G / A100 80G 实例；镜像建议 PyTorch 2.x + Ubuntu 22.04
#
#   bash deploy/install_dsw.sh              # 装在 /mnt/workspace（推荐，持久）
#   bash deploy/install_dsw.sh --dir /mnt/workspace
#   bash deploy/install_dsw.sh --no-latentsync   # 只做出图/i2v
#
# 一键全流程（环境+模型+ComfyUI+冒烟）：bash deploy/install_cloud_all.sh
# 完整安装/参数记录：DSW/README.md、DSW/MODELS.md、DSW/PIPELINE_AND_PARAMS.md
# 装完：python deploy/check_env.py 全绿 → 起 ComfyUI → 跑一集
# ============================================================
set -euo pipefail

WORK="${WORK:-/mnt/workspace}"
WITH_LAT=1
for a in "$@"; do
  case "$a" in
    --dir=*) WORK="${a#*=}" ;;
    --dir) shift; WORK="$1" ;;
    --no-latentsync) WITH_LAT=0 ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
  esac
done

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$DEPLOY_DIR/.." && pwd)"
log(){ echo -e "\n\033[1;36m==== $* ====\033[0m"; }
ok(){ echo -e "\033[1;32m[ok] $*\033[0m"; }
warn(){ echo -e "\033[1;33m[warn] $*\033[0m"; }

log "0/8 环境探测"
echo "GPU: $(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader | head -1)"
echo "工作目录: $WORK"
mkdir -p "$WORK"/{models,data,bin,logs}
df -h "$WORK" | tail -1 || true

PY="$(command -v python3.10 || command -v python3.11 || command -v python3)"
ok "python: $PY ($($PY -V 2>&1))"

# 该网络对 HTTP/1.1 限速严重（~80KB/s），curl/uv 走 HTTP/2 才快。
# 因此统一用 uv 作为 pip 前端；uv 缺失时回退 python -m pip。
export UV_LINK_MODE=copy
uv_ensure(){
  [ -x "$WORK/bin/uv" ] && return 0
  mkdir -p "$WORK/bin"
  local url="https://mirrors.aliyun.com/pypi/packages/4c/4a/d5357825bb47ff73762d247b1a553a966fef6802e3ab829fe60934cbf339/uv-0.9.9-py3-none-manylinux_2_17_x86_64.manylinux2014_x86_64.whl"
  curl -fsSL --http2 --retry 3 --max-time 300 -o "$WORK/bin/uv.whl" "$url" \
    && unzip -q -o "$WORK/bin/uv.whl" -d "$WORK/bin/uvx" \
    && cp -f "$WORK/bin/uvx/uv-0.9.9.data/scripts/uv" "$WORK/bin/uv" \
    && chmod +x "$WORK/bin/uv" \
    || warn "uv 下载失败，回退到 pip（会慢）"
}

# 部分镜像的 python3.10 没有 ensurepip，`python3.10 -m venv` 会失败。
# 兜底：先用 --without-pip 建 venv，再从阿里云镜像解压 pip wheel 引导出 pip。
PIP_BOOT_WHEEL_URL="https://mirrors.aliyun.com/pypi/packages/44/3c/d717024885424591d5376220b5e836c2d5293ce2011523c9de23ff7bf068/pip-25.3-py3-none-any.whl"
make_venv(){
  local dir="$1"
  if [ ! -d "$dir" ]; then
    if ! "$PY" -m venv "$dir" 2>/dev/null; then
      warn "ensurepip 不可用，用 bootstrap 方式创建 $dir"
      mkdir -p "$WORK/bin"
      local whl="$WORK/bin/pip-25.3-py3-none-any.whl" sp
      if [ ! -f "$whl" ]; then
        curl -fsSL --http2 --retry 3 --max-time 180 -o "$whl" "$PIP_BOOT_WHEEL_URL" \
          || { echo "pip wheel 下载失败：$PIP_BOOT_WHEEL_URL"; return 1; }
      fi
      "$PY" -m venv --without-pip "$dir"
      sp="$("$dir/bin/python" -c 'import sysconfig;print(sysconfig.get_paths()["purelib"])')"
      unzip -q -o "$whl" -d "$sp"
    fi
  fi
  # 每个 venv 的 bin/pip 都指向 uv（或回退 python -m pip）
  cat > "$dir/bin/pip" <<EOF
#!/bin/sh
set -- "\$@" --python "$dir/bin/python"
[ -n "\${PIP_INDEX_URL:-}" ] && set -- "\$@" --index-url "\$PIP_INDEX_URL"
[ -n "\${PIP_TRUSTED_HOST:-}" ] && set -- "\$@" --trusted-host "\$PIP_TRUSTED_HOST"
if [ -x "$WORK/bin/uv" ]; then exec "$WORK/bin/uv" pip "\$@"; fi
exec "$dir/bin/python" -m pip "\$@"
EOF
  chmod +x "$dir/bin/pip"
}
uv_ensure

log "1/8 虚拟环境（持久化到 $WORK/venvs/av）"
VENV="$WORK/venvs/av"
make_venv "$VENV"
PIP="$VENV/bin/pip"
export PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/
export PIP_TRUSTED_HOST=mirrors.aliyun.com
"$PIP" install -q -U wheel setuptools

log "2/8 PyTorch cu121（A10/A100 通用）"
"$PIP" install -q "torch==2.5.1+cu121" "torchvision==0.20.1+cu121" "torchaudio==2.5.1+cu121" \
  --find-links https://mirrors.aliyun.com/pytorch-wheels/cu121/ \
  --trusted-host mirrors.aliyun.com
"$PIP" install -q requests pillow numpy opencv-python-headless soundfile librosa \
  fastapi uvicorn python-multipart edge-tts tqdm einops omegaconf PyYAML gfpgan

log "3/8 ffmpeg / ffprobe"
need_ffmpeg=0
command -v ffmpeg  >/dev/null || need_ffmpeg=1
command -v ffprobe >/dev/null || need_ffmpeg=1
if [ "$need_ffmpeg" -eq 1 ]; then
  warn "镜像里没有 ffmpeg，尝试 conda / 静态包"
  if command -v conda >/dev/null; then
    conda install -y -q -c conda-forge ffmpeg >/dev/null 2>&1 && ok "conda 装好 ffmpeg" || true
  fi
  if ! command -v ffprobe >/dev/null; then
    ( cd "$WORK/bin" && curl -fsSL -o ff.tar.xz https://johnvansickle.com/ffmpeg/releases/ffmpeg-release-amd64-static.tar.xz \
      && tar -xJf ff.tar.xz && mv ffmpeg-*-static/* . && rm -rf ff.tar.xz ffmpeg-*-static && chmod +x ffmpeg ffprobe ) \
      || warn "静态 ffmpeg 下载失败，请手动放 $WORK/bin"
  fi
fi
export PATH="$WORK/bin:$PATH"
command -v ffprobe >/dev/null && ok "ffmpeg: $(ffmpeg -version | head -1)" || warn "仍缺 ffmpeg/ffprobe"

log "4/8 ComfyUI"
COMFY="$WORK/ComfyUI"
if [ ! -d "$COMFY/ComfyUI" ]; then
  mkdir -p "$COMFY"
  git clone --depth 1 https://ghfast.top/https://github.com/comfyanonymous/ComfyUI.git "$COMFY/ComfyUI" \
    || git clone --depth 1 https://github.com/comfyanonymous/ComfyUI.git "$COMFY/ComfyUI"
fi
( cd "$COMFY/ComfyUI" && "$PIP" install -q -r requirements.txt )
# comfy_kitchen 0.2.x + torch 2.5.1：custom_op 签名里的 list[int] 会让启动崩溃
bash "$DEPLOY_DIR/fix_comfy_kitchen.sh" "$VENV/bin/python" || warn "comfy_kitchen 兼容补丁失败（ComfyUI 可能起不来）"
# BiRefNet_lite 架构补丁（cinema-v2 抠像依赖；幂等）
"$VENV/bin/python" "$DEPLOY_DIR/patch_comfy_birefnet.py" --comfy-dir "$COMFY/ComfyUI" \
  || warn "BiRefNet_lite 补丁失败（抠像/FLF 会受影响）"
# 模型路径映射（含 controlnet / background_removal）
cat > "$COMFY/ComfyUI/extra_model_paths.yaml" <<EOF
av:
  base_path: $WORK/models/comfyui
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
EOF
mkdir -p "$COMFY/ComfyUI/custom_nodes"
[ -d "$COMFY/ComfyUI/custom_nodes/ComfyUI-Manager" ] || \
  git clone --depth 1 https://ghfast.top/https://github.com/ltdrdata/ComfyUI-Manager.git "$COMFY/ComfyUI/custom_nodes/ComfyUI-Manager" || true
[ -d "$COMFY/ComfyUI/custom_nodes/ComfyUI_IPAdapter_plus" ] || \
  git clone --depth 1 https://ghfast.top/https://github.com/cubiq/ComfyUI_IPAdapter_plus.git "$COMFY/ComfyUI/custom_nodes/ComfyUI_IPAdapter_plus" || true
"$PIP" install -q insightface "onnx==1.16.2" onnxruntime-gpu || warn "insightface/onnx 安装失败"

log "5/8 LatentSync"
LAT="$WORK/LatentSync"
if [ "$WITH_LAT" -eq 1 ]; then
  if [ ! -d "$LAT" ]; then
    git clone --depth 1 https://ghfast.top/https://github.com/bytedance/LatentSync.git "$LAT" \
      || git clone --depth 1 https://github.com/bytedance/LatentSync.git "$LAT"
  fi
  LV="$LAT/.venv"
  make_venv "$LV"
  LP="$LV/bin/pip"
  export PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/
  export PIP_TRUSTED_HOST=mirrors.aliyun.com
  "$LP" install -q -U wheel setuptools
  "$LP" install -q "torch==2.5.1+cu121" "torchvision==0.20.1+cu121" "torchaudio==2.5.1+cu121" \
    --find-links https://mirrors.aliyun.com/pytorch-wheels/cu121/ \
    --trusted-host mirrors.aliyun.com
  # av==11.0.0 在阿里云镜像只有 sdist，且本机无 libavformat 头文件 → 换 13.1.0 预编译轮子
  # gradio/spaces 只给 HF Space 演示用，推理不需要
  grep -v -e '^mediapipe' -e '^onnx==' -e '^onnxruntime' \
          -e '^torch==' -e '^torchvision==' -e '^triton==' -e '^xformers==' \
          -e '^av==' -e '^gradio' -e '^spaces' \
          -e '^--extra-index-url' "$LAT/requirements.txt" > /tmp/lat_req.txt || true
  "$LP" install -q -r /tmp/lat_req.txt
  "$LP" install -q "av==13.1.0"
  # image_processor.py 顶层 import mediapipe（0.10.11 在镜像上没有 cp310 轮子，用 0.10.20）
  # 不要升级 diffusers/transformers（requirements 已锁版本），1.6 也不用 DeepCache / insightface
  "$LP" install -q "mediapipe==0.10.20"
  ok "LatentSync 依赖完成"
else
  warn "跳过 LatentSync（--no-latentsync）"
fi

log "6/8 Node 20 + Remotion"
if ! command -v node >/dev/null || [ "$(node -v | sed 's/v//;s/\..*//')" -lt 18 ]; then
  NODE_VER=v20.18.0
  mkdir -p "$WORK/node"
  ( cd "$WORK/node" && curl -fsSL -o node.tar.xz "https://npmmirror.com/mirrors/node/${NODE_VER}/node-${NODE_VER}-linux-x64.tar.xz" \
    && tar -xJf node.tar.xz && rm -f node.tar.xz && ln -sfn "$WORK/node/node-${NODE_VER}-linux-x64" "$WORK/node/current" ) \
    || warn "Node 下载失败，请手动装"
fi
export PATH="$WORK/node/current/bin:$PATH"
node -v && npm -v || warn "node 不可用"
npm config set registry https://registry.npmmirror.com
( cd "$REPO_DIR/app" && npm install --no-audit --no-fund )
( cd "$REPO_DIR/app" && npx --yes remotion browser ensure ) || warn "remotion browser 预热失败"

log "7/8 配置 + Skills"
cp -n "$DEPLOY_DIR/env.example" "$REPO_DIR/.env" 2>/dev/null || true
cat > "$REPO_DIR/.env" <<EOF
# DSW 自动生成（$(date +%F)）—— A10 24G 预设
AUTOVIDEO_ROOT=$REPO_DIR/app
AV_DATA=$WORK/data
AV_SCRATCH=$WORK/data/_scratch
AV_MODELS=$WORK/models
COMFY_DIR=$COMFY/ComfyUI
COMFY_ROOT=$COMFY/ComfyUI
COMFY_URL=http://127.0.0.1:8188
COMFY_PY=$VENV/bin/python
SD_PY=$VENV/bin/python
DEPTH_ONNX=$WORK/models/depth/dav2_small/model_fp16.onnx
LAT_ROOT=$LAT
LAT_PY=$LAT/.venv/bin/python
LAT_WORK=$WORK/data/_scratch/ls_work
LAT_CONFIG=configs/unet/stage2_512.yaml
LAT_CKPT=checkpoints/latentsync_unet.pt
LAT_RESOLUTION=512
LAT_VAE=$WORK/models/LatentSync/sd-vae-ft-mse
WHITEBOARD_ROOT=$WORK/whiteboard
AI_TOOLS=$REPO_DIR/app/tools
LLM_BASE=http://127.0.0.1:8000/v1
LLM_MODEL=Qwen3-30B-A3B-Instruct-AWQ
LLM_KEY=sk-local-0000
GFPGAN_PATH=$WORK/models/GFPGAN/GFPGANv1.4.pth
# 短视频固定 P6 jimeng_pro（旧 P4/P5 独立入口已移除）
PIPELINE_MODE=jimeng_pro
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
GPU_RATE=8.6
SHUTDOWN_CMD=
EOF
mkdir -p "$WORK/whiteboard"
cp -f "$DEPLOY_DIR/vendor/make_whiteboard.py" "$WORK/whiteboard/" 2>/dev/null || true
cp -f "$DEPLOY_DIR/vendor/asset_route.py" "$REPO_DIR/app/tools/" 2>/dev/null || true

mkdir -p "$HOME/.claude/skills"
for d in "$DEPLOY_DIR"/skills/*/; do
  n="$(basename "$d")"; rm -rf "$HOME/.claude/skills/$n"; cp -r "$d" "$HOME/.claude/skills/$n"
done
[ -f "$REPO_DIR/CLAUDE.md" ] && cp -f "$REPO_DIR/CLAUDE.md" "$HOME/.claude/CLAUDE.md"

log "8/8 自检"
( set -a; . "$REPO_DIR/.env"; set +a; "$VENV/bin/python" "$DEPLOY_DIR/check_env.py" ) || true

cat <<EOF

\033[1;32m================ DSW 安装完成 ================\033[0m

1) 下模型（33 个文件约 76.6 GiB，放 $WORK/models；清单 deploy/models.manifest）
   WORK=$WORK JOBS=4 bash deploy/fetch_models_ms.sh
   # 或一键：bash deploy/install_cloud_all.sh --only-models
   # 可选 LLM：$VENV/bin/python deploy/fetch_models.py --group llm --root $WORK/models

2) 起 ComfyUI（后台）
   nohup $VENV/bin/python $COMFY/ComfyUI/main.py --listen 127.0.0.1 --port 8188 > $WORK/logs/comfy.log 2>&1 &
   curl -s http://127.0.0.1:8188/system_stats | head -c 200

3) 装/登录 Claude Code
   npm i -g @anthropic-ai/claude-code
   export ANTHROPIC_BASE_URL=https://api.deepseek.com/anthropic
   export ANTHROPIC_AUTH_TOKEN=sk-xxx
   cd $REPO_DIR && claude

4) 跑一集（24G 建议 --keep-servers，不用每镜重启）
   先读 DSW/README.md（完整流程 + 参数）；先试 hero shot 1 镜再全量
   source $REPO_DIR/.env
   $VENV/bin/python tools/pro_template.py init <ep_dir> --template gufeng_zhaidou --episode 1 --title <片名>
   $VENV/bin/python tools/short_drama.py <ep_dir>/storyboard.json --stage all  # P6 jimeng_pro（唯一短视频流程）

⚠️ 用完务必在控制台【停止实例】，否则一直扣计算时！

EOF
