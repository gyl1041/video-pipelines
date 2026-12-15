#!/usr/bin/env bash
# ============================================================================
# comfy_kitchen × torch 2.5.1 兼容补丁（幂等）
#
# 现象：ComfyUI 启动即崩：
#   ValueError: infer_schema(func): Parameter stride has unsupported type list[int].
# 原因：comfy_kitchen 0.2.x 在 @torch.library.custom_op 签名里用了 Python 3.9+
#       的内建泛型 `list[int]`；torch 2.5.1 的 infer_schema 只认 `typing.List[int]`。
# 处理：只改 eager backend 里 5 个文件的注解，`list[` → `typing.List[`；已导入
#       typing 则跳过。不动任何权重/数据。
#
# 用法：
#   bash deploy/fix_comfy_kitchen.sh /mnt/workspace/venvs/av/bin/python
# ============================================================================
set -uo pipefail

PY="${1:-python3}"
[ -x "$PY" ] || PY="$(command -v python3)"

# 不 import 包就能定位目录（包本身此时可能 import 失败）
DIR=$("$PY" - <<'PY' 2>/dev/null
import importlib.util, os
spec = importlib.util.find_spec("comfy_kitchen")
print(os.path.dirname(spec.origin) if spec and spec.origin else "")
PY
)
[ -n "$DIR" ] || { echo "[fix] 未安装 comfy_kitchen，跳过"; exit 0; }

# 已能正常 import 就不用改
if "$PY" -c 'import comfy_kitchen' >/dev/null 2>&1; then
  echo "[fix] comfy_kitchen import OK，无需修改"
  exit 0
fi

echo "[fix] 检测到 comfy_kitchen 与当前 torch 不兼容，修补 $DIR"
FILES="backends/eager/conv3d.py backends/eager/group_norm_pad3d.py backends/eager/na.py backends/eager/sol_attn.py backends/eager/vsa2_attn.py"
for f in $FILES; do
  p="$DIR/$f"
  [ -f "$p" ] || continue
  grep -q '^import typing' "$p" || sed -i '0,/^import /s|^import |import typing\nimport |' "$p"
  sed -i 's/list\[/typing.List[/g' "$p"
done

if "$PY" -c 'import comfy_kitchen' >/dev/null 2>&1; then
  echo "[fix] 完成，comfy_kitchen import OK"
else
  echo "[fix] 修补后仍无法 import，请检查 comfy_kitchen 版本与 torch 版本"
  exit 1
fi
