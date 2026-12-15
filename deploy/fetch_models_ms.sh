#!/usr/bin/env bash
# ============================================================
# 高速模型下载（ModelScope API 端点，实测 ~75MB/s）
#   清单: /mnt/workspace/bin/models.manifest  (rel|bytes|sha256|url|note)
#   特性: 单实例锁 / 断点续传 / 大小+sha256 双重校验 / 坏文件改名保留
#   用法: JOBS=4 bash fetch_models_ms.sh
# 不 sudo / 不 apt / 不删除任何文件（坏文件改名为 *.bad.<ts> 保留）
# ============================================================
set -uo pipefail

WORK="${WORK:-/mnt/workspace}"
M=$WORK/models
MANIFEST=${MANIFEST:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/models.manifest}
[ -f "$MANIFEST" ] || MANIFEST=$WORK/bin/models.manifest
JOBS=${JOBS:-4}
LOG=$WORK/logs/models_ms.log
FAILED=$WORK/logs/models_ms.failed
mkdir -p "$WORK/logs" "$M"
exec >>"$LOG" 2>&1

LOCK=$WORK/logs/.fetch_models_ms.lock
exec 9>"$LOCK"
if ! flock -n 9; then
  echo "$(date '+%F %T') [skip] 已有 fetch_models_ms 在跑"
  exit 0
fi

log(){ echo "$(date '+%F %T') $*"; }
sizemb(){ echo $(( $(stat -Lc%s "$1" 2>/dev/null || echo 0) / 1048576 )); }

sha_ok(){ [ "$(sha256sum "$1" 2>/dev/null | cut -d' ' -f1)" = "$2" ]; }

one(){
  local rel="$1" size="$2" sha="$3" url="$4" note="$5"
  local dest="$M/$rel" cur attempt
  mkdir -p "$(dirname "$dest")"

  if [ -f "$dest" ]; then
    cur=$(stat -Lc%s "$dest" 2>/dev/null || echo 0)
    if [ "$cur" -eq "$size" ]; then
      if sha_ok "$dest" "$sha"; then
        log "[ok] $note 已完成且校验通过 ($(sizemb "$dest")MB)"
        return 0
      fi
      log "[warn] $note 大小对但 sha256 不符 → 改名保留并重新下载"
      mv -f "$dest" "$dest.bad.$(date +%s)"
    elif [ "$cur" -gt "$size" ]; then
      log "[warn] $note 文件大于预期 ($cur > $size) → 改名保留"
      mv -f "$dest" "$dest.bad.$(date +%s)"
    else
      log "[resume] $note 从 $(sizemb "$dest")MB / $((size/1048576))MB 续传"
    fi
  else
    log "[start] $note ($((size/1048576))MB)"
  fi

  for attempt in 1 2 3 4 5; do
    cur=$(stat -Lc%s "$dest" 2>/dev/null || echo 0)
    if [ "$cur" -gt 0 ] && [ "$cur" -lt "$size" ]; then
      curl -fL --retry 5 --retry-delay 3 --retry-all-errors -C - \
        --connect-timeout 30 --speed-limit 4096 --speed-time 90 -sS \
        -o "$dest" "$url"
    elif [ "$cur" -eq 0 ]; then
      curl -fL --retry 5 --retry-delay 3 --retry-all-errors \
        --connect-timeout 30 --speed-limit 4096 --speed-time 90 -sS \
        -o "$dest" "$url"
    fi

    cur=$(stat -Lc%s "$dest" 2>/dev/null || echo 0)
    if [ "$cur" -eq "$size" ] && sha_ok "$dest" "$sha"; then
      log "[ok] $note 完成 ($(sizemb "$dest")MB) attempt=$attempt"
      return 0
    fi
    log "[warn] $note attempt=$attempt 校验失败 cur=$cur exp=$size"
    if [ "$cur" -eq "$size" ] || [ "$cur" -gt "$size" ]; then
      mv -f "$dest" "$dest.bad.$(date +%s)"
    fi
    sleep 3
  done

  log "[FAIL] $note $rel ($(sizemb "$dest")/$((size/1048576))MB)"
  echo "$rel" >>"$FAILED"
  return 1
}

log "==== fetch_models_ms 开始 JOBS=$JOBS $(grep -vcE '^#|^$' "$MANIFEST") 个文件 ===="
: >"$FAILED"

while IFS='|' read -r rel size sha url note; do
  case "$rel" in ''|'#'*) continue ;; esac
  case "$size" in ''|*[!0-9]*)
    log "[skip] 清单行格式错误（size 非数字）：$rel"
    continue ;;
  esac
  while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do wait -n; done
  one "$rel" "$size" "$sha" "$url" "$note" &
done <"$MANIFEST"
wait

n_fail=$(wc -l <"$FAILED" 2>/dev/null || echo 0)
total=$(du -sb "$M" 2>/dev/null | cut -f1)
log "==== 结束：失败 ${n_fail} 个；models 目录 $(numfmt --to=iec "$total" 2>/dev/null || echo "$total") ===="
[ "$n_fail" -eq 0 ] || { log "失败清单："; sed 's/^/  - /' "$FAILED"; exit 1; }
exit 0
