#!/usr/bin/env bash
# ============================================================
# 一键安装：GPU 云服务器 + Claude Code + 视频流水线 + Skills
#
#   sudo bash deploy/install_all.sh                 # 标准（24G 卡，不装 LLM）
#   sudo bash deploy/install_all.sh --with-llm      # 加 vLLM + Qwen3-30B
#   sudo bash deploy/install_all.sh --with-models   # 顺带下模型（约 40G，耗时长）
#   sudo bash deploy/install_all.sh --with-llm --with-models
#
# 装完你只需要：claude 登录 → 说"做一条短剧"
# ============================================================
set -euo pipefail

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$DEPLOY_DIR/.." && pwd)"
INSTALL_ROOT="/opt"
WITH_LLM=0
WITH_MODELS=0
SKIP_CLAUDE=0
for a in "$@"; do
  case "$a" in
    --with-llm) WITH_LLM=1 ;;
    --with-models) WITH_MODELS=1 ;;
    --no-claude) SKIP_CLAUDE=1 ;;
    --dir=*) INSTALL_ROOT="${a#*=}" ;;
    -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
    *) echo "未知参数: $a"; exit 2 ;;
  esac
done

log()  { echo -e "\n\033[1;36m==== $* ====\033[0m"; }
ok()   { echo -e "\033[1;32m[ok] $*\033[0m"; }
warn() { echo -e "\033[1;33m[warn] $*\033[0m"; }

command -v nvidia-smi >/dev/null || { echo "没有 nvidia-smi：请确认是 GPU 实例"; exit 1; }
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader

# ---------- 1. 基础环境（复用 bootstrap.sh）----------
log "1/6 系统 + ComfyUI + LatentSync + Node/Remotion"
BOOT_ARGS=(--dir "$INSTALL_ROOT")
[ "$WITH_LLM" -eq 1 ] || BOOT_ARGS+=(--no-llm)
bash "$DEPLOY_DIR/bootstrap.sh" "${BOOT_ARGS[@]}"

PY="$INSTALL_ROOT/venvs/av/bin/python"
[ -x "$PY" ] || PY="$(command -v python3)"

# ---------- 2. 单仓路径补丁 ----------
log "2/6 代码路径补丁（env 驱动）"
"$PY" "$DEPLOY_DIR/port_to_linux.py" --apply || warn "补丁跳过（可能已打过）"

# ---------- 3. Claude Code ----------
if [ "$SKIP_CLAUDE" -eq 0 ]; then
  log "3/6 Claude Code CLI"
  if command -v claude >/dev/null; then
    ok "已安装: $(claude --version 2>/dev/null || echo unknown)"
  else
    npm config set registry https://registry.npmmirror.com
    npm install -g @anthropic-ai/claude-code || {
      warn "npm 装失败，改用官方脚本"
      curl -fsSL https://claude.ai/install.sh | bash || warn "Claude Code 安装失败，可手动: npm i -g @anthropic-ai/claude-code"
    }
    command -v claude >/dev/null && ok "Claude Code: $(claude --version 2>/dev/null || echo ok)" || warn "claude 不在 PATH"
  fi

  # ---------- 4. Skills ----------
  log "4/6 安装 video skills 到 ~/.claude/skills"
  mkdir -p "$HOME/.claude/skills"
  for d in "$DEPLOY_DIR"/skills/*/; do
    name="$(basename "$d")"
    rm -rf "$HOME/.claude/skills/$name"
    cp -r "$d" "$HOME/.claude/skills/$name"
    ok "skill: $name"
  done
  # 项目须知（全局 + 仓库内）
  [ -f "$REPO_DIR/CLAUDE.md" ] && cp -f "$REPO_DIR/CLAUDE.md" "$HOME/.claude/CLAUDE.md" && ok "CLAUDE.md 已就位"
else
  log "3-4/6 跳过 Claude Code"
fi

# ---------- 5. 模型 ----------
log "5/6 模型"
if [ "$WITH_MODELS" -eq 1 ]; then
  "$PY" -m pip install -q modelscope || warn "modelscope 安装失败"
  "$PY" "$DEPLOY_DIR/fetch_models.py" --group core --root "${AV_MODELS:-/models}" || warn "部分模型下载失败，见 deploy/models.manifest"
  if [ "${LAT_RESOLUTION:-512}" = "512" ]; then
    "$PY" "$DEPLOY_DIR/fetch_models.py" --group latentsync16 --root "${AV_MODELS:-/models}" || true
  fi
  [ "$WITH_LLM" -eq 1 ] && { "$PY" "$DEPLOY_DIR/fetch_models.py" --group llm --root "${AV_MODELS:-/models}" || true; }
else
  echo "跳过下载。稍后可执行："
  echo "  $PY deploy/fetch_models.py --list"
  echo "  $PY deploy/fetch_models.py --group core"
fi

# ---------- 6. 自检 ----------
log "6/6 环境自检"
"$PY" "$DEPLOY_DIR/check_env.py" || true

cat <<EOF

\033[1;32m================ 安装完成 ================\033[0m

下一步（三件事）：

1) 起服务（两个终端，或 nohup）
   $PY $INSTALL_ROOT/ComfyUI/ComfyUI/main.py --listen 127.0.0.1 --port 8188
$( [ "$WITH_LLM" -eq 1 ] && echo "   $PY -m vllm.entrypoints.openai.api_server --model /models/llm/Qwen3-30B-A3B-Instruct-AWQ --served-model-name Qwen3-30B-A3B-Instruct-AWQ --port 8000" )

2) 登录 Claude（三选一）
   a. 交互登录：claude        （浏览器打开链接授权）
   b. 长期 token：claude setup-token
   c. 用 API/中转：export ANTHROPIC_API_KEY=sk-xxx
                    # 或 export ANTHROPIC_BASE_URL=https://api.deepseek.com/anthropic
                    #    export ANTHROPIC_AUTH_TOKEN=sk-xxx

3) 进目录开工
   cd $REPO_DIR && claude
   然后说：「做一条短剧，题材：第九特区，30 秒」

成本提醒：跑完记得关机
   ./deploy/run_episode.sh <shots.json> --rate 2.0 --shutdown

EOF
