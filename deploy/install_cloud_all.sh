#!/usr/bin/env bash
# ============================================================================
# 云服务器一键全自动安装（模型全部由云端自下，不需要本地上传）
#
#   bash deploy/install_cloud_all.sh                 # 装环境 + 下模型 + 起服务 + 冒烟测试
#   bash deploy/install_cloud_all.sh --no-models     # 只装环境
#   bash deploy/install_cloud_all.sh --no-smoke      # 跳过冒烟测试
#   bash deploy/install_cloud_all.sh --only-models   # 只下模型（环境已装好时）
#
# 特性：断点续传、双源回退、大小校验、自动改名、自动写 extra_model_paths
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
[ "${FREE:-0}" -gt 70000 ] || die "磁盘不足：$WORK 剩余 ${FREE}MB，至少需要 70G"
ok "磁盘剩余 ${FREE}MB"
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
HF="${HF_ENDPOINT:-https://hf-mirror.com}"
DL="$WORK/bin/download.sh"

fetcher() {
  if command -v aria2c >/dev/null; then
    echo "aria2c -x 8 -s 8 -k 8M --continue=true --max-tries=20 --retry-wait=5 --console-log-level=warn --summary-interval=30"
  else
    echo "curl -fL --retry 20 --retry-delay 5 --retry-all-errors -C - --connect-timeout 30"
  fi
}

# url1|url2|最终路径(相对 $M)|期望MB|说明
ITEMS=(
"$HF/RunDiffusion/Juggernaut-XL-v9/resolve/main/Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors||comfyui/checkpoints/Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors|6776|SDXL 写实底模"
"$HF/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/diffusion_models/wan2.1_i2v_480p_14B_fp8_e4m3fn.safetensors||comfyui/diffusion_models/Wan2_1-I2V-14B-480P_fp8_e4m3fn.safetensors|16207|Wan2.1 i2v 14B fp8"
"$HF/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors||comfyui/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors|6424|umt5 文本编码"
"$HF/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/vae/wan_2.1_vae.safetensors||comfyui/vae/wan_2.1_vae.safetensors|242|Wan2.1 VAE"
"$HF/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/clip_vision/clip_vision_h.safetensors||comfyui/clip_vision/clip_vision_h.safetensors|1206|Wan CLIPVision"
"$HF/lightx2v/Wan2.1-I2V-14B-480P-StepDistill-CfgDistill-Lightx2v/resolve/main/loras/Wan21_I2V_14B_lightx2v_cfg_step_distill_lora_rank64.safetensors||comfyui/loras/Lightx2v/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors|704|4步蒸馏 LoRA(改名)"
"$HF/ai-forever/Real-ESRGAN/resolve/main/RealESRGAN_x4.pth||comfyui/upscale_models/RealESRGAN_x4plus.pth|64|超分 x4(改名)"
"$HF/ai-forever/Real-ESRGAN/resolve/main/RealESRGAN_x2.pth||comfyui/upscale_models/RealESRGAN_x2plus.pth|64|超分 x2(改名)"
"$HF/h94/IP-Adapter-FaceID/resolve/main/ip-adapter-faceid-plusv2_sdxl.bin||comfyui/ipadapter/ip-adapter-faceid-plusv2_sdxl.bin|1419|FaceID 主体"
"$HF/h94/IP-Adapter-FaceID/resolve/main/ip-adapter-faceid-plusv2_sdxl_lora.safetensors||comfyui/loras/ip-adapter-faceid-plusv2_sdxl_lora.safetensors|355|FaceID LoRA"
"$HF/h94/IP-Adapter/resolve/main/models/image_encoder/model.safetensors||comfyui/clip_vision/CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors|2520|IPAdapter 图像编码器(改名)"
"$HF/leonelhs/gfpgan/resolve/main/GFPGANv1.4.pth|https://ghfast.top/https://github.com/TencentARC/GFPGAN/releases/download/v1.3.4/GFPGANv1.4.pth|GFPGAN/GFPGANv1.4.pth|332|磨皮"
"$HF/ByteDance/LatentSync-1.6/resolve/main/latentsync_unet.pt||LatentSync/latentsync_unet.pt|5000|口型 1.6 (512)"
"$HF/ByteDance/LatentSync-1.6/resolve/main/whisper/tiny.pt||LatentSync/whisper/tiny.pt|75|whisper tiny"
)

dl_one() {  # $1=url $2=dest $3=expectMB
  local url="$1" dest="$2" exp="$3"
  mkdir -p "$(dirname "$dest")"
  if [ -f "$dest" ]; then
    local cur=$(( $(stat -c%s "$dest") / 1048576 ))
    if [ "$cur" -ge $(( exp * 80 / 100 )) ] && [ "$cur" -le $(( exp * 130 / 100 )) ]; then
      ok "已存在 ($cur MB) $(basename "$dest")"; return 0
    fi
    warn "大小异常 ($cur MB vs ${exp} MB)，重新下载"
  fi
  local tool; tool=$(fetcher)
  for attempt in 1 2 3; do
    echo "  → $(basename "$dest")  [$attempt/3]"
    if [[ "$tool" == curl* ]]; then
      $tool -o "$dest" "$url" && break
    else
      $tool -o "$dest" "$url" && break
    fi
    sleep 5
  done
  [ -f "$dest" ] || return 1
  local got=$(( $(stat -c%s "$dest") / 1048576 ))
  if [ "$got" -lt $(( exp * 80 / 100 )) ]; then
    warn "大小仍偏小 ($got MB)，可能被截断"
    return 1
  fi
  ok "$(basename "$dest") ($got MB)"
}

if [ "$DO_MODELS" -eq 1 ]; then
  log "2/6 下载模型（约 44G，断点续传）"
  FAILED=()
  for row in "${ITEMS[@]}"; do
    IFS='|' read -r u1 u2 rel exp note <<<"$row"
    dest="$M/$rel"
    echo "── $note"
    if ! dl_one "$u1" "$dest" "$exp"; then
      if [ -n "$u2" ] && dl_one "$u2" "$dest" "$exp"; then
        :
      else
        FAILED+=("$rel")
      fi
    fi
  done
  if [ ${#FAILED[@]} -gt 0 ]; then
    warn "以下文件下载失败，请重试（会断点续传）："
    printf '   - %s\n' "${FAILED[@]}"
  else
    ok "全部模型就绪"
  fi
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

# .env：1.6 配置 + 实际权重名
ENVF="$REPO_DIR/.env"
[ -f "$ENVF" ] || cp "$DEPLOY_DIR/env.example" "$ENVF"
sed -i "s#^AV_MODELS=.*#AV_MODELS=$M#" "$ENVF"
sed -i "s#^AV_DATA=.*#AV_DATA=$WORK/data#" "$ENVF"
sed -i "s#^AV_SCRATCH=.*#AV_SCRATCH=$WORK/data/_scratch#" "$ENVF"
sed -i "s#^COMFY_DIR=.*#COMFY_DIR=$COMFY#" "$ENVF"
sed -i "s#^COMFY_ROOT=.*#COMFY_ROOT=$WORK/ComfyUI#" "$ENVF"
sed -i "s#^COMFY_PY=.*#COMFY_PY=$VENV/bin/python#" "$ENVF"
sed -i "s#^LAT_ROOT=.*#LAT_ROOT=$LAT#" "$ENVF"
sed -i "s#^LAT_PY=.*#LAT_PY=$LAT/.venv/bin/python#" "$ENVF"
sed -i "s#^LAT_WORK=.*#LAT_WORK=$WORK/data/_scratch/ls_work#" "$ENVF"
sed -i "s#^LAT_CONFIG=.*#LAT_CONFIG=configs/unet/stage2_512.yaml#" "$ENVF"
sed -i "s#^LAT_CKPT=.*#LAT_CKPT=checkpoints/latentsync_unet.pt#" "$ENVF"
sed -i "s#^LAT_RESOLUTION=.*#LAT_RESOLUTION=512#" "$ENVF"
sed -i "s#^GFPGAN_PATH=.*#GFPGAN_PATH=$M/GFPGAN/GFPGANv1.4.pth#" "$ENVF"
ok ".env 已写入 1.6 配置"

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
EOF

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
  CK=$(curl -s http://127.0.0.1:8188/object_info/CheckpointLoaderSimple | grep -c "Juggernaut" || true)
  UN=$(curl -s http://127.0.0.1:8188/object_info/UNETLoader | grep -c "Wan2_1-I2V" || true)
  echo "  识别到 Juggernaut: $CK ；Wan2_1-I2V: $UN"
  [ "$CK" -ge 1 ] || warn "ComfyUI 没识别到 Juggernaut，检查路径映射"
  [ "$UN" -ge 1 ] || warn "ComfyUI 没识别到 Wan2_1-I2V"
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
  cd "$REPO_DIR"
  set -a; . .env; set +a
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

下一步：
  cd $REPO_DIR && set -a && . .env && set +a
  $VENV/bin/python tools/short_drama.py <你的 shots.json> --stage all --keep-servers

⚠️ 用完：保存镜像 + 停止实例
EOF
