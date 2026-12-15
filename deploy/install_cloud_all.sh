#!/usr/bin/env bash
# ============================================================================
# 云服务器一键全自动安装（模型全部由云端自下，不需要本地上传）
#
#   bash deploy/install_cloud_all.sh                 # 装环境 + 下模型 + 起服务 + 冒烟测试
#   bash deploy/install_cloud_all.sh --no-models     # 只装环境
#   bash deploy/install_cloud_all.sh --no-smoke      # 跳过冒烟测试
#   bash deploy/install_cloud_all.sh --only-models   # 只下模型（环境已装好时）
#
# 特性：断点续传、双源回退、大小+sha256校验、自动改名、自动写 extra_model_paths
# 完整文档：DSW/README.md（安装流程）/ DSW/MODELS.md / DSW/PIPELINE_AND_PARAMS.md
# 日志：/mnt/workspace/logs/{install,models}.log
# ============================================================================
set -uo pipefail

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$DEPLOY_DIR/.." && pwd)"
WORK="${WORK:-/mnt/workspace}"
M="$WORK/models"
LOGS="$WORK/logs"
VENV="$WORK/venvs/av"
LAT="$WORK/LatentSync"
COMFY="$WORK/ComfyUI/ComfyUI"

DO_ENV=1; DO_MODELS=1; DO_SMOKE=1
for a in "$@"; do
  case "$a" in
    --no-models)  DO_MODELS=0 ;;
    --no-smoke)   DO_SMOKE=0 ;;
    --only-models) DO_ENV=0 ;;
    -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
    *) echo "未知参数: $a"; exit 2 ;;
  esac
done

log(){ echo -e "\n\033[1;36m==== $* ====\033[0m"; }
ok(){  echo -e "\033[1;32m[ok] $*\033[0m"; }
warn(){ echo -e "\033[1;33m[warn] $*\033[0m"; }
die(){ echo -e "\033[1;31m[fail] $*\033[0m"; exit 1; }

mkdir -p "$LOGS" "$M" "$WORK/data" "$WORK/assets"

# ---------------------------------------------------------------------------
# 0. 预检
# ---------------------------------------------------------------------------
log "0/6 预检"
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader || die "无 GPU"
VRAM=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits | head -1 | tr -d ' ')
ok "显存 ${VRAM} MiB"
FREE=$(df -Pm "$WORK" | tail -1 | awk '{print $4}')
# 阈值 = 待下载模型体积 + 15G 产物余量（模型已就位时不再要求 70G）
NEED_MB=15000
if [ "$DO_MODELS" -eq 1 ] && [ -f "$DEPLOY_DIR/models.manifest" ]; then
  miss=0
  while IFS='|' read -r rel size _; do
    case "$rel" in ''|'#'*) continue ;; esac
    cur=$(stat -Lc%s "$M/$rel" 2>/dev/null || echo 0)
    [ "$cur" -lt "$size" ] && miss=$(( miss + size - cur ))
  done <"$DEPLOY_DIR/models.manifest"
  NEED_MB=$(( miss / 1048576 + 15000 ))
fi
[ "${FREE:-0}" -gt "$NEED_MB" ] || die "磁盘不足：$WORK 剩余 ${FREE}MB，至少需要 ${NEED_MB}MB"
ok "磁盘剩余 ${FREE}MB（阈值 ${NEED_MB}MB）"
curl -s --max-time 3 http://100.100.100.200/latest/meta-data/region-id 2>/dev/null | sed 's/^/  实例地域: /' || true

# ---------------------------------------------------------------------------
# 1. 环境（复用 install_dsw.sh）
# ---------------------------------------------------------------------------
if [ "$DO_ENV" -eq 1 ]; then
  log "1/6 安装环境（venv/torch/ComfyUI/LatentSync/Node/skills）"
  bash "$DEPLOY_DIR/install_dsw.sh" 2>&1 | tee -a "$LOGS/install.log"
  [ -x "$VENV/bin/python" ] || die "venv 创建失败，见 $LOGS/install.log"
  ok "环境安装完成"
else
  log "1/6 跳过环境安装"
  [ -x "$VENV/bin/python" ] || die "环境未安装，请去掉 --only-models"
fi

# ---------------------------------------------------------------------------
# 2. 下载模型
# ---------------------------------------------------------------------------
if [ "$DO_MODELS" -eq 1 ]; then
  # 唯一真源：deploy/models.manifest（rel|bytes|sha256|url|note）
  # ModelScope API 端点比 resolve 端点快 ~100 倍；按精确大小 + sha256 校验。
  MF_N=$(awk -F'|' '!/^#/&&NF>=5{n++}END{print n+0}' "$DEPLOY_DIR/models.manifest")
  MF_B=$(awk -F'|' '!/^#/&&NF>=5{s+=$2}END{print s+0}' "$DEPLOY_DIR/models.manifest")
  log "2/6 下载模型（models.manifest：${MF_N} 个文件，${MF_B} B ≈ $(awk -v b="$MF_B" 'BEGIN{printf "%.1f", b/1073741824}') GiB）"
  JOBS="${JOBS:-4}" bash "$DEPLOY_DIR/fetch_models_ms.sh" || \
    warn "有文件未通过校验；直接重跑本阶段只会补缺（日志 $LOGS/models_ms.log）"
else
  log "2/6 跳过模型下载"
fi

# ---------------------------------------------------------------------------
# 3. LatentSync 权重就位（代码期望 checkpoints/ 下）
# ---------------------------------------------------------------------------
log "3/6 配置 LatentSync 权重"
if [ -f "$M/LatentSync/latentsync_unet.pt" ]; then
  mkdir -p "$LAT/checkpoints/whisper"
  ln -sf "$M/LatentSync/latentsync_unet.pt" "$LAT/checkpoints/latentsync_unet.pt"
  [ -f "$M/LatentSync/whisper/tiny.pt" ] && ln -sf "$M/LatentSync/whisper/tiny.pt" "$LAT/checkpoints/whisper/tiny.pt"
  ok "已软链到 $LAT/checkpoints"
fi

# insightface buffalo_l：ComfyUI IPAdapter 节点与独立工具都要能读
BUF="$M/insightface/buffalo_l"
if [ -f "$BUF/det_10g.onnx" ]; then
  mkdir -p "$HOME/.insightface/models" "$COMFY/models/insightface/models"
  ln -sfn "$BUF" "$HOME/.insightface/models/buffalo_l"
  ln -sfn "$BUF" "$COMFY/models/insightface/models/buffalo_l"
  ok "buffalo_l 已就位（~/.insightface + ComfyUI models）"
else
  warn "buffalo_l 缺失：FaceID / 人脸检测会失败"
fi

# .env：1.6 配置 + 实际权重名
ENVF="$REPO_DIR/.env"
[ -f "$ENVF" ] || cp "$DEPLOY_DIR/env.example" "$ENVF"
sed -i "s#^AV_MODELS=.*#AV_MODELS=$M#" "$ENVF"
sed -i "s#^AV_DATA=.*#AV_DATA=$WORK/data#" "$ENVF"
sed -i "s#^AV_SCRATCH=.*#AV_SCRATCH=$WORK/data/_scratch#" "$ENVF"
sed -i "s#^COMFY_DIR=.*#COMFY_DIR=$COMFY#" "$ENVF"
sed -i "s#^COMFY_ROOT=.*#COMFY_ROOT=$WORK/ComfyUI/ComfyUI#" "$ENVF"
sed -i "s#^COMFY_PY=.*#COMFY_PY=$VENV/bin/python#" "$ENVF"
sed -i "s#^LAT_ROOT=.*#LAT_ROOT=$LAT#" "$ENVF"
sed -i "s#^LAT_PY=.*#LAT_PY=$LAT/.venv/bin/python#" "$ENVF"
sed -i "s#^LAT_WORK=.*#LAT_WORK=$WORK/data/_scratch/ls_work#" "$ENVF"
sed -i "s#^LAT_CONFIG=.*#LAT_CONFIG=configs/unet/stage2_512.yaml#" "$ENVF"
sed -i "s#^LAT_CKPT=.*#LAT_CKPT=checkpoints/latentsync_unet.pt#" "$ENVF"
sed -i "s#^LAT_RESOLUTION=.*#LAT_RESOLUTION=512#" "$ENVF"
sed -i "s#^LAT_VAE=.*#LAT_VAE=$M/LatentSync/sd-vae-ft-mse#" "$ENVF"
grep -q '^LAT_VAE=' "$ENVF" || echo "LAT_VAE=$M/LatentSync/sd-vae-ft-mse" >>"$ENVF"
sed -i "s#^GFPGAN_PATH=.*#GFPGAN_PATH=$M/GFPGAN/GFPGANv1.4.pth#" "$ENVF"
ensure_env(){ grep -q "^$1=" "$ENVF" || echo "$1=$2" >>"$ENVF"; }
ensure_env SD_PY "$VENV/bin/python"
ensure_env DEPTH_ONNX "$M/depth/dav2_small/model_fp16.onnx"
ensure_env PIPELINE_MODE short_drama
ensure_env SD_CKPT illustrious_xl
ensure_env WAN_ENGINE wan22_a14b
ensure_env WAN_STEPS 4
ensure_env WAN_CFG 1.0
ensure_env WAN_CANDIDATES 2
ensure_env NARRATION_MAX 0.20
ensure_env PRO_ASPECT 9:16
ensure_env PRO_FPS 25
ensure_env PRO_TARGET_DURATION 90
ensure_env PRO_MAX_LINE_CHARS 15
ensure_env PRO_QC_STAB_MEDIAN_MAX 26
ensure_env PRO_QC_STAB_P95_MAX 62
ok ".env 已写入 1.6 / P5 / P6 配置"

# ---------------------------------------------------------------------------
# 4. ComfyUI 路径映射 + 启动
# ---------------------------------------------------------------------------
log "4/6 ComfyUI 模型映射与启动"
cat > "$COMFY/extra_model_paths.yaml" <<EOF
av:
  base_path: $M/comfyui
  checkpoints: checkpoints
  diffusion_models: diffusion_models
  text_encoders: text_encoders
  clip_vision: clip_vision
  vae: vae
  loras: loras
  upscale_models: upscale_models
  ipadapter: ipadapter
  insightface: insightface
  controlnet: controlnet
  background_removal: background_removal
EOF

# comfy_kitchen 0.2.x + torch 2.5.1：custom_op 签名里的 list[int] 会让启动崩溃
if [ -x "$VENV/bin/python" ]; then
  bash "$DEPLOY_DIR/fix_comfy_kitchen.sh" "$VENV/bin/python" \
    || warn "comfy_kitchen 兼容补丁失败，ComfyUI 可能起不来（见 $LOGS/comfy.log）"
  "$VENV/bin/python" "$DEPLOY_DIR/patch_comfy_birefnet.py" --comfy-dir "$COMFY" \
    || warn "BiRefNet_lite 补丁失败（抠像/FLF 会受影响）"
fi

if ! curl -sf --max-time 3 http://127.0.0.1:8188/system_stats >/dev/null; then
  nohup "$VENV/bin/python" "$COMFY/main.py" --listen 127.0.0.1 --port 8188 \
    > "$LOGS/comfy.log" 2>&1 &
  echo "  等待 ComfyUI 启动..."
  for i in $(seq 1 48); do
    curl -sf --max-time 2 http://127.0.0.1:8188/system_stats >/dev/null && break
    sleep 5
  done
fi
if curl -sf --max-time 3 http://127.0.0.1:8188/system_stats >/dev/null; then
  ok "ComfyUI READY"
  OI_GET(){ curl -s --max-time 8 "http://127.0.0.1:8188/object_info/$1" || true; }
  HAVE_CK=$(OI_GET CheckpointLoaderSimple)
  HAVE_UN=$(OI_GET UNETLoader)
  HAVE_LORA=$(OI_GET LoraLoader)
  HAVE_CN=$(OI_GET ControlNetLoader)
  HAVE_IP=$(OI_GET IPAdapterModelLoader)
  HAVE_BR=$(OI_GET RemoveBackground 2>/dev/null || true)
  chk(){ printf '%s' "$2" | grep -q "$1"; }
  miss=0
  for pair in \
    "Juggernaut|$HAVE_CK" "Illustrious|$HAVE_CK" \
    "wan2.2_ti2v_5B|$HAVE_UN" "wan2.2_i2v_high_noise_14B|$HAVE_UN" "wan2.2_i2v_low_noise_14B|$HAVE_UN" \
    "GuoFengChaHua_sdxl|$HAVE_LORA" "lightx2v_high_noise_4step|$HAVE_LORA" "lightx2v_low_noise_4step|$HAVE_LORA" \
    "controlnet-depth-sdxl-1.0-fp16|$HAVE_CN" "controlnet-openpose-sdxl-1.0|$HAVE_CN" \
    "ip-adapter-plus_sdxl_vit-h|$HAVE_IP"; do
    k="${pair%%|*}"; hay="${pair#*|}"
    if chk "$k" "$hay"; then echo "  [是] $k"; else echo "  [缺] $k"; miss=$((miss+1)); fi
  done
  [ -f "$M/comfyui/background_removal/BiRefNet_lite.safetensors" ] && echo "  [是] BiRefNet_lite.safetensors" || { echo "  [缺] BiRefNet_lite.safetensors"; miss=$((miss+1)); }
  [ "$miss" -eq 0 ] || warn "ComfyUI 有 $miss 个模型/节点未识别，检查 extra_model_paths 与日志"
else
  warn "ComfyUI 未就绪，见 $LOGS/comfy.log"
fi

# ---------------------------------------------------------------------------
# 5. 冒烟测试（3 镜空镜 demo）
# ---------------------------------------------------------------------------
if [ "$DO_SMOKE" -eq 1 ]; then
  log "5/6 冒烟测试（静帧 → i2v → 渲染）"
  DEMO_DIR="$WORK/data/projects/shortdrama/demo/ep01"
  mkdir -p "$DEMO_DIR"
  cat > "$DEMO_DIR/shots.json" <<'EOF'
{
  "series": "演示", "episode": 1,
  "shots": [
    {"speaker":"旁白","cast":[],"scene":"loc","text":"深夜的办公室，只剩一盏灯还亮着。",
     "visual":"dim empty office at night, one desk lamp glowing, rain on window, cinematic, semi-realistic 2.5d render, no face",
     "camera":"push_in_slow","i2v_prompt":"台灯光晕轻轻晃动，窗外雨点划过玻璃",
     "shot_size":"medium","lip":false},
    {"speaker":"旁白","cast":[],"scene":"loc","text":"桌上的电话突然响了。",
     "visual":"extreme close-up of a black telephone ringing on a metal desk, cold light, no face, cinematic",
     "camera":"push_in_quick","i2v_prompt":"电话震动，旁边纸张被气流吹动",
     "shot_size":"extreme_close","lip":false}
  ]
}
EOF
  cd "$REPO_DIR/app"
  set -a; . "$REPO_DIR/.env"; set +a
  "$VENV/bin/python" tools/short_drama.py "$DEMO_DIR/shots.json" --stage stills --only 1 2>&1 | tail -5
  if ls "$DEMO_DIR"/stills/*.png >/dev/null 2>&1 || ls "$COMFY/../../public/images/demo-ep01"/*.png >/dev/null 2>&1; then
    ok "静帧 OK"
    "$VENV/bin/python" tools/short_drama.py "$DEMO_DIR/shots.json" --stage i2v --only 1 2>&1 | tail -5
    ok "i2v 已尝试（结果见 $DEMO_DIR/clips）"
  else
    warn "静帧失败，跳过后续冒烟"
  fi
else
  log "5/6 跳过冒烟测试"
fi

# ---------------------------------------------------------------------------
# 6. 汇总
# ---------------------------------------------------------------------------
log "6/6 汇总"
du -sh "$M" 2>/dev/null | sed 's/^/  模型总占用: /'
echo "  1.6 权重: $(ls -lh "$LAT/checkpoints"/*.pt 2>/dev/null | awk '{print $5, $9}')"
echo "  ComfyUI : $(curl -sf --max-time 2 http://127.0.0.1:8188/system_stats >/dev/null && echo READY || echo NOT_READY)"
cat <<EOF

下一步（先读 DSW/README.md，先试 hero shot 1 镜再全量）：
  cd $REPO_DIR/app && set -a && . $REPO_DIR/.env && set +a
  $VENV/bin/python tools/short_drama.py <你的 shots.json> --mode drama_anime --stage all --keep-servers
  # P6 专业竖屏：python tools/pro_template.py init <ep_dir> --template gufeng_zhaidou --episode 1 --title <片名> --compile
  #             python tools/short_drama.py <ep_dir>/storyboard.json --mode jimeng_pro --stage all

⚠️ 用完：保存镜像 + 停止实例
EOF
