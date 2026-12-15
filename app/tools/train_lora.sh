#!/usr/bin/env bash
# T5 角色 LoRA（kohya sd-scripts SDXL）
# 用法: tools/train_lora.sh <ep_dir> <char_id> [dim] [res] [epochs]
#   输入: <ep>/characters/<char_id>/refs/*.png|jpg (20–40 张，动漫底模三视图/表情)
#   输出: <ep>/characters/<char_id>/lora/<trigger>_v1.safetensors
# 依赖: SD_SCRIPTS_DIR (默认 /mnt/workspace/sd-scripts), SDXL_BASE_CKPT (Illustrious-XL-v2.0.safetensors)
set -euo pipefail
EP_DIR="${1:?ep_dir}"; CID="${2:?char_id}"
DIM="${3:-32}"; RES="${4:-1024}"; EPOCHS="${5:-15}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PY="${PY:-/mnt/workspace/venvs/av/bin/python}"
SD_SCRIPTS="${SD_SCRIPTS_DIR:-/mnt/workspace/sd-scripts}"
SDXL="${SDXL_BASE_CKPT:-/mnt/workspace/models/comfyui/checkpoints/Illustrious-XL-v2.0.safetensors}"
for f in "$SDXL"; do [ -f "$f" ] || { echo "[err] 底模不存在: $f"; exit 1; }; done
[ -f "$SD_SCRIPTS/sdxl_train_network.py" ] || {
  echo "[err] 缺 kohya sd-scripts: $SD_SCRIPTS"
  echo "      git clone --depth 1 https://github.com/kohya-ss/sd-scripts $SD_SCRIPTS"
  echo "      uv pip install --python $PY diffusers peft safetensors bitsandbytes 'transformers<5'"
  exit 1
}
REFS="$EP_DIR/characters/$CID/refs"
OUT="$EP_DIR/characters/$CID/lora"
TRAIN="$EP_DIR/characters/$CID/_train"
[ -d "$REFS" ] || { echo "[err] 缺 refs 目录: $REFS"; exit 1; }
N=$(find "$REFS" -maxdepth 1 -type f \( -iname '*.png' -o -iname '*.jpg' -o -iname '*.webp' \) | wc -l)
[ "$N" -ge 10 ] || { echo "[err] refs 只有 $N 张（建议 20–40 张）"; exit 1; }
mkdir -p "$OUT" "$TRAIN/img"
TRIGGER="$("$PY" - "$EP_DIR" "$CID" <<'PY'
import json,sys
ep,cid=sys.argv[1],sys.argv[2]
d=json.load(open(f"{ep}/bible/characters.json"))
arr=d if isinstance(d,list) else d.get("characters",[])
for c in arr:
    if c.get("id")==cid:
        print(c.get("trigger") or cid); break
else: print(cid)
PY
)"
"$PY" - "$EP_DIR" "$CID" "$TRIGGER" "$SD_SCRIPTS" "$DIM" "$RES" "$EPOCHS" "$OUT" "$TRAIN" "$REFS" <<'PY'
import json,sys,hashlib,re,shutil
from pathlib import Path
ep,cid,trig,sd,dim,res,epochs,out,train,refs=sys.argv[1:11]
d=json.load(open(f"{ep}/bible/characters.json")); arr=d if isinstance(d,list) else d.get("characters",[])
c=next((x for x in arr if x.get("id")==cid),{})
cap=f"{trig}, {' '.join(str(c.get(k) or '') for k in ('appearance_en','wardrobe_en')).strip()}, anime style, guoman donghua"
train=Path(train); imgd=train/"img"
for p in sorted(Path(refs).glob("*")):
    if p.suffix.lower() in (".png",".jpg",".jpeg",".webp"):
        (imgd/p.name).write_bytes(p.read_bytes())
        (imgd/(p.stem+".txt")).write_text(cap,encoding="utf-8")
cfg={"dim":int(dim),"res":int(res),"epochs":int(epochs),"trigger":trig}
(train/"config.json").write_text(json.dumps(cfg,ensure_ascii=False,indent=2))
PY
ARGS=(--pretrained_model_name_or_path "$SDXL" --train_data_dir "$TRAIN/img"
      --output_name "${TRIGGER}_v1" --output_dir "$OUT" --save_model_as safetensors
      --network_module networks.lora --network_dim "$DIM" --network_alpha "$((DIM/2))"
      --resolution "${RES},${RES}" --train_batch_size 1 --max_train_epochs "$EPOCHS"
      --learning_rate 1e-4 --optimizer_type AdamW8bit --lr_scheduler cosine
      --gradient_checkpointing --mixed_precision bf16 --save_precision bf16
      --cache_latents --cache_latents_to_disk --max_data_loader_n_workers 2
      --caption_extension .txt --save_every_n_epochs 5)
cd "$SD_SCRIPTS"
"$PY" sdxl_train_network.py "${ARGS[@]}"
echo "[train_lora] OK -> $OUT/${TRIGGER}_v1.safetensors"
