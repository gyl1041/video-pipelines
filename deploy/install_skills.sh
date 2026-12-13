#!/usr/bin/env bash
# 安装/更新 Claude Code 视频 skills，并校验 frontmatter
#
#   bash deploy/install_skills.sh               # 装到 ~/.claude/skills
#   bash deploy/install_skills.sh --dir ~/.claude/skills
#   bash deploy/install_skills.sh --check       # 只校验不安装
set -euo pipefail

DIR="$HOME/.claude/skills"
CHECK_ONLY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --dir) DIR="$2"; shift 2 ;;
    --dir=*) DIR="${1#*=}"; shift ;;
    --check) CHECK_ONLY=1; shift ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
    *) echo "未知参数: $1"; exit 2 ;;
  esac
done

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$DEPLOY_DIR/skills"
[ -d "$SRC" ] || { echo "[err] 缺少 $SRC"; exit 1; }

if [ "$CHECK_ONLY" -eq 0 ]; then
  mkdir -p "$DIR"
  for d in "$SRC"/*/; do
    n="$(basename "$d")"
    rm -rf "$DIR/$n"
    cp -r "$d" "$DIR/$n"
    echo "[ok] installed: $n"
  done
fi

echo
echo "=== 校验 ==="
fail=0
for d in "$DIR"/*/; do
  n="$(basename "$d")"
  f="$d/SKILL.md"
  if [ ! -f "$f" ]; then echo "  [FAIL] $n 缺 SKILL.md"; fail=1; continue; fi
  name="$(awk -F': *' '/^name:/{print $2; exit}' "$f")"
  desc="$(awk -F': *' '/^description:/{print length($2); exit}' "$f")"
  if [ "$name" != "$n" ]; then
    echo "  [FAIL] $n 的 name 字段是 '$name'（应与目录名一致）"; fail=1
  elif [ -z "$desc" ] || [ "$desc" -lt 20 ]; then
    echo "  [FAIL] $n 的 description 过短（Skill 靠它触发）"; fail=1
  else
    echo "  [OK]   $n  (description ${desc} 字符)"
  fi
done

if [ "$fail" -eq 0 ]; then
  echo
  echo "✅ Skills 就绪：$DIR"
  echo "   在 Claude 里说「做一条短剧」即可触发 video-shortdrama"
else
  echo
  echo "❌ 有 skill 不合格，见上面 FAIL" >&2
  exit 1
fi
