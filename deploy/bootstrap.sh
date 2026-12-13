#!/usr/bin/env bash
# 裸机一键安装（AutoDL / 阿里云 DSW / 阿里云 ECS / 腾讯云 HAI 通用）
# 不需要 Docker。装完直接跑 deploy/check_env.py 验收。
#
# 用法：
#   sudo bash deploy/bootstrap.sh                # 全装（推荐 24G+ 显存）
#   bash deploy/bootstrap.sh --no-llm            # 不装 vLLM（LLM 用 API）
#   bash deploy/bootstrap.sh --dir /opt          # 指定安装根目录
#
# 说明：
#   * 国内机器自动设置 pip / HF 镜像，模型走 ModelScope
#   * 模型文件不自动下（太大），装完按 deploy/models.manifest 的清单下
set -euo pipefail

INSTALL_ROOT="/opt"
WITH_LLM=1
while [ $# -gt 0 ]; do
  case "$1" in
    --dir) INSTALL_ROOT="$2"; shift 2 ;;
    --no-llm) WITH_LLM=0; shift ;;
    *) echo "未知参数: $1"; exit 2 ;;
  esac
done

log() { echo -e "\n\033[1;32m==> $*\033[0m"; }
die() { echo -e "\033[1;31m[err] $*\033[0m"; exit 1; }

[ "$(id -u)" -eq 0 ] || SUDO="sudo"
SUDO="${SUDO:-}"

log "1/8 系统依赖"
export DEBIAN_FRONTEND=noninteractive
$SUDO apt-get update -y
$SUDO apt-get install -y --no-install-recommends \
  git curl wget unzip ca-certificates build-essential pkg-config \
  ffmpeg libgl1 libglib2.0-0 libsm6 libxext6 libxrender1 \
  python3.10 python3.10-venv python3.10-dev python3-pip

log "2/8 pip 镜像"
mkdir -p ~/.pip
cat > ~/.pip/pip.conf <<'EOF'
[global]
index-url = https://pypi.tuna.tsinghua.edu.cn/simple
trusted-host = pypi.tuna.tsinghua.edu.cn
EOF

log "3/8 Python 虚拟环境"
VENV="$INSTALL_ROOT/venvs/av"
$SUDO mkdir -p "$INSTALL_ROOT/venvs"
[ -d "$VENV" ] || python3.10 -m venv "$VENV"
PIP="$VENV/bin/pip"
$PIP install -U pip wheel setuptools

log "4/8 PyTorch (cu121) + 通用依赖"
$PIP install torch==2.5.1 torchvision==0.20.1 torchaudio==2.5.1 \
  --index-url https://download.pytorch.org/whl/cu121
$PIP install requests pillow numpy opencv-python-headless soundfile librosa \
  fastapi uvicorn python-multipart edge-tts tqdm einops omegaconf

log "5/8 Node 20 + Remotion 依赖"
if ! command -v node >/dev/null || [ "$(node -v | cut -d. -f1 | tr -d v)" -lt 18 ]; then
  curl -fsSL https://deb.nodesource.com/setup_20.x | $SUDO bash -
  $SUDO apt-get install -y nodejs
fi
npm config set registry https://registry.npmmirror.com
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
( cd "$REPO_DIR" && npm install )
( cd "$REPO_DIR" && npx --yes remotion browser ensure ) || echo "[warn] remotion browser 预热失败，首次渲染会重试"

log "6/8 ComfyUI"
COMFY="$INSTALL_ROOT/ComfyUI"
if [ ! -d "$COMFY/ComfyUI" ]; then
  $SUDO mkdir -p "$COMFY"
  git clone --depth 1 https://ghfast.top/https://github.com/comfyanonymous/ComfyUI.git "$COMFY/ComfyUI" \
    || git clone --depth 1 https://github.com/comfyanonymous/ComfyUI.git "$COMFY/ComfyUI"
fi
( cd "$COMFY/ComfyUI" && "$PIP" install -r requirements.txt )
# 常用自定义节点（IPAdapter FaceID 需要）
NODES="$COMFY/ComfyUI/custom_nodes"
mkdir -p "$NODES"
[ -d "$NODES/ComfyUI-Manager" ] || git clone --depth 1 https://ghfast.top/https://github.com/ltdrdata/ComfyUI-Manager.git "$NODES/ComfyUI-Manager" || true
[ -d "$NODES/ComfyUI_IPAdapter_plus" ] || git clone --depth 1 https://ghfast.top/https://github.com/cubiq/ComfyUI_IPAdapter_plus.git "$NODES/ComfyUI_IPAdapter_plus" || true
$PIP install insightface onnx==1.16.2 onnxruntime-gpu || true

log "7/8 LatentSync"
LAT="$INSTALL_ROOT/LatentSync"
if [ ! -d "$LAT" ]; then
  git clone --depth 1 https://ghfast.top/https://github.com/bytedance/LatentSync.git "$LAT" \
    || git clone --depth 1 https://github.com/bytedance/LatentSync.git "$LAT"
fi
LVENV="$LAT/.venv"
[ -d "$LVENV" ] || python3.10 -m venv "$LVENV"
LPIP="$LVENV/bin/pip"
$LPIP install -U pip wheel
$LPIP install torch==2.5.1 torchvision==0.20.1 torchaudio==2.5.1 \
  --index-url https://download.pytorch.org/whl/cu121
# 注意：排除 mediapipe（仅训练用，PyPI 已下架），onnx 固定 1.16.2
grep -v -e '^mediapipe' -e '^onnx==' -e '^onnxruntime' "$LAT/requirements.txt" > /tmp/lat_req.txt || true
$LPIP install -r /tmp/lat_req.txt
$LPIP install "onnx==1.16.2" onnxruntime-gpu insightface==0.7.3
$LPIP install DeepCache diffusers transformers accelerate

if [ "$WITH_LLM" -eq 1 ]; then
  log "7b/8 vLLM（LLM 服务）"
  $PIP install vllm || echo "[warn] vLLM 安装失败（常见于 CUDA 版本不匹配），可改用 docker 起 vllm"
fi

log "8/8 目录与配置"
$SUDO mkdir -p /data/projects /data/_scratch /models
$SUDO chown -R "$(id -u):$(id -g)" /data /models || true
# 随仓库携带的依赖模块：whiteboard(TTS 用) + asset_route(产物软链)
mkdir -p "$INSTALL_ROOT/whiteboard"
cp -f "$REPO_DIR/deploy/vendor/make_whiteboard.py" "$INSTALL_ROOT/whiteboard/" 2>/dev/null || true
cp -f "$REPO_DIR/deploy/vendor/asset_route.py" "$REPO_DIR/tools/" 2>/dev/null || true
cp -n "$REPO_DIR/deploy/env.example" "$REPO_DIR/.env" || true
sed -i "s#^AUTOVIDEO_ROOT=.*#AUTOVIDEO_ROOT=$REPO_DIR#" "$REPO_DIR/.env"
sed -i "s#^COMFY_DIR=.*#COMFY_DIR=$COMFY/ComfyUI#" "$REPO_DIR/.env"
sed -i "s#^COMFY_ROOT=.*#COMFY_ROOT=$COMFY#" "$REPO_DIR/.env"
sed -i "s#^LAT_ROOT=.*#LAT_ROOT=$LAT#" "$REPO_DIR/.env"
sed -i "s#^LAT_PY=.*#LAT_PY=$LVENV/bin/python#" "$REPO_DIR/.env"
chmod +x "$REPO_DIR/deploy/"*.sh || true

log "完成！接下来："
cat <<EOF

  1) 检查环境：      $VENV/bin/python deploy/check_env.py
  2) 下载模型：      按 deploy/models.manifest 的清单放进 /models
  3) 内容感知补丁：  $VENV/bin/python deploy/port_to_linux.py --check   # 先看
                     $VENV/bin/python deploy/port_to_linux.py --apply   # 再改
  4) 启动 ComfyUI：  $VENV/bin/python $COMFY/ComfyUI/main.py --listen 127.0.0.1 --port 8188
  5) 跑一集：        ./deploy/run_episode.sh <shots.json> --rate 2.0

EOF
