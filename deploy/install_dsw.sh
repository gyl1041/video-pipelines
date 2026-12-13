#!/usr/bin/env bash
# ============================================================
# 阿里云 PAI-DSW 专用安装（无 sudo、无 apt、无 Docker）
# 适用：A10 24G / A100 80G 实例；镜像建议 PyTorch 2.x + Ubuntu 22.04
#
#   bash deploy/install_dsw.sh              # 装在 /mnt/workspace（推荐，持久）
#   bash deploy/install_dsw.sh --dir /mnt/workspace
#   bash deploy/install_dsw.sh --no-latentsync   # 只做出图/i2v
#
# 装完：python deploy/check_env.py 全绿 → 起 ComfyUI → 跑一集
# ============================================================
set -euo pipefail

WORK="/mnt/workspace"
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

log "1/8 虚拟环境（持久化到 $WORK/venvs/av）"
VENV="$WORK/venvs/av"
[ -d "$VENV" ] || "$PY" -m venv "$VENV"
PIP="$VENV/bin/pip"
export PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
export PIP_TRUSTED_HOST=pypi.tuna.tsinghua.edu.cn
"$PIP" install -q -U pip wheel setuptools

log "2/8 PyTorch cu121（A10/A100 通用）"
"$PIP" install -q torch==2.5.1 torchvision==0.20.1 torchaudio==2.5.1 \
  --index-url https://download.pytorch.org/whl/cu121
"$PIP" install -q requests pillow numpy opencv-python-headless soundfile librosa \
  fastapi uvicorn python-multipart edge-tts tqdm einops omegaconf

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
  [ -d "$LV" ] || "$PY" -m venv "$LV"
  LP="$LV/bin/pip"
  export PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
  "$LP" install -q -U pip wheel
  "$LP" install -q torch==2.5.1 torchvision==0.20.1 torchaudio==2.5.1 \
    --index-url https://download.pytorch.org/whl/cu121
  grep -v -e '^mediapipe' -e '^onnx==' -e '^onnxruntime' "$LAT/requirements.txt" > /tmp/lat_req.txt || true
  "$LP" install -q -r /tmp/lat_req.txt
  "$LP" install -q "onnx==1.16.2" onnxruntime-gpu insightface==0.7.3 DeepCache diffusers transformers accelerate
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
( cd "$REPO_DIR" && npm install --no-audit --no-fund )
( cd "$REPO_DIR" && npx --yes remotion browser ensure ) || warn "remotion browser 预热失败"

log "7/8 配置 + Skills"
cp -n "$DEPLOY_DIR/env.example" "$REPO_DIR/.env" 2>/dev/null || true
cat > "$REPO_DIR/.env" <<EOF
# DSW 自动生成（$(date +%F)）—— A10 24G 预设
AUTOVIDEO_ROOT=$REPO_DIR
AV_DATA=$WORK/data
AV_SCRATCH=$WORK/data/_scratch
AV_MODELS=$WORK/models
COMFY_DIR=$COMFY/ComfyUI
COMFY_ROOT=$COMFY
COMFY_URL=http://127.0.0.1:8188
COMFY_PY=$VENV/bin/python
LAT_ROOT=$LAT
LAT_PY=$LAT/.venv/bin/python
LAT_WORK=$WORK/data/_scratch/ls_work
LAT_CONFIG=configs/unet/stage2_512.yaml
LAT_CKPT=checkpoints/latentsync_unet_1.6.pt
LAT_RESOLUTION=512
WHITEBOARD_ROOT=$WORK/whiteboard
AI_TOOLS=$REPO_DIR/tools
LLM_BASE=http://127.0.0.1:8000/v1
LLM_MODEL=Qwen3-30B-A3B-Instruct-AWQ
LLM_KEY=sk-local-0000
GFPGAN_PATH=$WORK/models/GFPGAN/GFPGANv1.4.pth
GPU_RATE=8.6
SHUTDOWN_CMD=
EOF
mkdir -p "$WORK/whiteboard"
cp -f "$DEPLOY_DIR/vendor/make_whiteboard.py" "$WORK/whiteboard/" 2>/dev/null || true
cp -f "$DEPLOY_DIR/vendor/asset_route.py" "$REPO_DIR/tools/" 2>/dev/null || true

mkdir -p "$HOME/.claude/skills"
for d in "$DEPLOY_DIR"/skills/*/; do
  n="$(basename "$d")"; rm -rf "$HOME/.claude/skills/$n"; cp -r "$d" "$HOME/.claude/skills/$n"
done
[ -f "$REPO_DIR/CLAUDE.md" ] && cp -f "$REPO_DIR/CLAUDE.md" "$HOME/.claude/CLAUDE.md"

log "8/8 自检"
"$VENV/bin/python" "$DEPLOY_DIR/check_env.py" || true

cat <<EOF

\033[1;32m================ DSW 安装完成 ================\033[0m

1) 下模型（约 40G，放 $WORK/models）
   $VENV/bin/python deploy/fetch_models.py --list
   $VENV/bin/python deploy/fetch_models.py --group core --root $WORK/models
   $VENV/bin/python deploy/fetch_models.py --group latentsync16 --root $WORK/models

2) 起 ComfyUI（后台）
   nohup $VENV/bin/python $COMFY/ComfyUI/main.py --listen 127.0.0.1 --port 8188 > $WORK/logs/comfy.log 2>&1 &
   curl -s http://127.0.0.1:8188/system_stats | head -c 200

3) 装/登录 Claude Code
   npm i -g @anthropic-ai/claude-code
   export ANTHROPIC_BASE_URL=https://api.deepseek.com/anthropic
   export ANTHROPIC_AUTH_TOKEN=sk-xxx
   cd $REPO_DIR && claude

4) 跑一集（24G 建议 --keep-servers，不用每镜重启）
   source $REPO_DIR/.env
   $VENV/bin/python tools/short_drama.py <shots.json> --stage all --keep-servers

⚠️ 用完务必在控制台【停止实例】，否则一直扣计算时！

EOF
