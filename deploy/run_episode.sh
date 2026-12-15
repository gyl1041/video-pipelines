#!/usr/bin/env bash
# 跑一集短剧：成本记账 + 日志 + 可选跑完自动关机
#
# 用法：
#   ./deploy/run_episode.sh /data/projects/shortdrama/xxx/ep02/shots.json
#   ./deploy/run_episode.sh <shots.json> --stage all --rate 2.0 --shutdown
#   ./deploy/run_episode.sh <shots.json> --stage all --final --shutdown   # 1080p 成片（默认 720p 预览）
#   ./deploy/run_episode.sh <shots.json> --stage lipsync --only 3,5
#   ./deploy/run_episode.sh <ep>/storyboard.json --mode jimeng_pro --stage all  # P6 竖屏专业短剧（script/audio/plates/stills/i2v/dc/lipsync/edit/qc）
set -euo pipefail

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$DEPLOY_DIR/.." && pwd)"

# ---- 加载环境 ----
if [ -f "$REPO_DIR/.env" ]; then
  set -a; . "$REPO_DIR/.env"; set +a
elif [ -f "$DEPLOY_DIR/env.example" ]; then
  echo "[warn] 未找到 .env，使用 env.example 默认值"; set -a; . "$DEPLOY_DIR/env.example"; set +a
fi
export AUTOVIDEO_ROOT="${AUTOVIDEO_ROOT:-$REPO_DIR}"
export PYTHONIOENCODING=utf-8
# 工具目录：.env 的 AUTOVIDEO_ROOT 指向 app/；找不到 tools/ 时退回仓库根
APP_DIR="${AUTOVIDEO_ROOT:-$REPO_DIR}"
[ -d "$APP_DIR/tools" ] || APP_DIR="$REPO_DIR"

SHOTS="${1:-}"; shift || true
STAGE="all"; ONLY=""; RATE="${GPU_RATE:-0}"; DO_SHUTDOWN=0; EXTRA=()
while [ $# -gt 0 ]; do
  case "$1" in
    --stage) STAGE="$2"; shift 2 ;;
    --only)  ONLY="$2"; shift 2 ;;
    --rate)  RATE="$2"; shift 2 ;;
    --mode)  EXTRA+=(--mode "$2"); shift 2 ;;
    --from)  EXTRA+=(--from "$2"); shift 2 ;;
    --shutdown) DO_SHUTDOWN=1; shift ;;
    *) EXTRA+=("$1"); shift ;;
  esac
done

if [ -z "$SHOTS" ] || [ ! -f "$SHOTS" ]; then
  echo "用法: $0 <shots.json|storyboard.json> [--stage all|...] [--mode short_drama|drama_anime|jimeng_pro] [--from stage] [--only 1,2] [--rate 2.0] [--shutdown]"
  exit 2
fi

EP_DIR="$(dirname "$SHOTS")"
EP_NAME="$(basename "$EP_DIR")"
PROJ_NAME="$(basename "$(dirname "$EP_DIR")")"
LOG_DIR="${AV_DATA:-$REPO_DIR/projects}/_logs"
mkdir -p "$LOG_DIR" "${AV_SCRATCH:-/tmp/_scratch}"
LOG="$LOG_DIR/${PROJ_NAME}-${EP_NAME}-$(date +%Y%m%d-%H%M%S).log"

PY="${PY:-python3}"
[ -x "$APP_DIR/.venv/bin/python" ] && PY="$APP_DIR/.venv/bin/python"
[ -x "$REPO_DIR/.venv/bin/python" ] && [ "$PY" = "python3" ] && PY="$REPO_DIR/.venv/bin/python"

echo "==> 集: $PROJ_NAME/$EP_NAME  stage=$STAGE  rate=¥$RATE/h"
echo "==> 日志: $LOG"

"$PY" "$DEPLOY_DIR/cost_log.py" start --episode "$EP_NAME" --rate "$RATE" || true

set +e
ARGS=("$SHOTS" "--stage" "$STAGE")
[ -n "$ONLY" ] && ARGS+=("--only" "$ONLY")
( cd "$APP_DIR" && "$PY" tools/short_drama.py "${ARGS[@]}" "${EXTRA[@]}" ) 2>&1 | tee "$LOG"
RC=${PIPESTATUS[0]}
set -e

if [ "$RC" -eq 0 ]; then
  "$PY" "$DEPLOY_DIR/cost_log.py" end --episode "$EP_NAME" --status ok || true
  echo "==> 完成。成片目录: $EP_DIR/out"
else
  "$PY" "$DEPLOY_DIR/cost_log.py" end --episode "$EP_NAME" --status fail || true
  echo "==> 失败（rc=$RC），日志: $LOG"
fi

if [ "$DO_SHUTDOWN" -eq 1 ] && [ -n "${SHUTDOWN_CMD:-}" ]; then
  echo "==> 5 秒后执行关机: $SHUTDOWN_CMD"
  sleep 5
  eval "$SHUTDOWN_CMD" || true
fi

exit "$RC"
