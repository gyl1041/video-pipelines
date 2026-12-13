<#
.SYNOPSIS
  在本机生成"已排好云端目录结构"的上传包（硬链接，不占额外空间）。

.DESCRIPTION
  产物 E:\cloud_upload\ 的目录结构 = 云端 /mnt/workspace 的结构。
  你只需要把这个文件夹整体上传到 OSS 或实例即可。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File deploy\upload_to_cloud.ps1
  powershell -ExecutionPolicy Bypass -File deploy\upload_to_cloud.ps1 -Out D:\cloud_upload -Copy
#>
param(
  [string]$Out = "E:\cloud_upload",
  [switch]$Copy   # 用复制而不是硬链接（跨盘时必须）
)

$ErrorActionPreference = "Stop"

# 源 -> 目标(相对 Out)
$map = @(
  @{ Src = "E:\ComfyUI\ComfyUI\models\checkpoints\Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors"; Dst = "models\comfyui\checkpoints" },
  @{ Src = "E:\ComfyUI\models_extra\diffusion_models\Wan2_1-I2V-14B-480P_fp8_e4m3fn.safetensors";      Dst = "models\comfyui\diffusion_models" },
  @{ Src = "E:\ComfyUI\models_extra\text_encoders\umt5_xxl_fp8_e4m3fn_scaled.safetensors";             Dst = "models\comfyui\text_encoders" },
  @{ Src = "E:\ComfyUI\models_extra\clip_vision\clip_vision_h.safetensors";                            Dst = "models\comfyui\clip_vision" },
  @{ Src = "E:\ComfyUI\models_extra\loras\Lightx2v\lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors"; Dst = "models\comfyui\loras\Lightx2v" },
  @{ Src = "E:\sd-webui-aki-v4.10\models\VAE\wan_2.1_vae.safetensors";                                 Dst = "models\comfyui\vae" },
  @{ Src = "E:\sd-webui-aki-v4.10\models\RealESRGAN\RealESRGAN_x4plus.pth";                            Dst = "models\comfyui\upscale_models" },
  @{ Src = "E:\sd-webui-aki-v4.10\models\RealESRGAN\RealESRGAN_x2plus.pth";                            Dst = "models\comfyui\upscale_models" },
  @{ Src = "E:\ComfyUI\ComfyUI\models\ipadapter\ip-adapter-faceid-plusv2_sdxl.bin";                    Dst = "models\comfyui\ipadapter" },
  @{ Src = "E:\ComfyUI\ComfyUI\models\loras\ip-adapter-faceid-plusv2_sdxl_lora.safetensors";           Dst = "models\comfyui\loras" },
  @{ Src = "E:\sd-webui-aki-v4.10\models\CLIP_vision\CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors";     Dst = "models\comfyui\clip_vision" },
  @{ Src = "E:\sd-webui-aki-v4.10\models\GFPGAN\GFPGANv1.4.pth";                                       Dst = "models\GFPGAN" },
  @{ Src = "E:\AI\engines\LatentSync\checkpoints\latentsync_unet.pt";                                  Dst = "models\LatentSync" },
  @{ Src = "E:\AI\engines\LatentSync\checkpoints\whisper\tiny.pt";                                     Dst = "models\LatentSync\whisper" },
  @{ Src = "E:\AI\assets\sfx";                                                                         Dst = "assets\sfx" },
  @{ Src = "E:\AI\projects\shortdrama\jiuqu-tequ\series.json";                                         Dst = "data\projects\shortdrama\jiuqu-tequ" },
  @{ Src = "E:\AI\projects\shortdrama\jiuqu-tequ\ref";                                                 Dst = "data\projects\shortdrama\jiuqu-tequ\ref" },
  @{ Src = "E:\AI\projects\shortdrama\jiuqu-tequ\ep02\shots.json";                                     Dst = "data\projects\shortdrama\jiuqu-tequ\ep02" }
)

function Link-Or-Copy([string]$src, [string]$dstDir) {
  New-Item -ItemType Directory -Force -Path $dstDir | Out-Null
  $name = Split-Path $src -Leaf
  $dst = Join-Path $dstDir $name
  if (Test-Path $dst) { Remove-Item $dst -Force }
  if (-not $Copy) {
    cmd /c mklink /H "`"$dst`"" "`"$src`"" 2>$null | Out-Null
  }
  if (-not (Test-Path $dst)) { Copy-Item $src $dst -Force }
}

Write-Host "输出目录: $Out" -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path $Out | Out-Null
$total = 0; $missing = @()

foreach ($m in $map) {
  $src = $m.Src
  if (-not (Test-Path $src)) { $missing += $src; continue }
  $dstDir = Join-Path $Out $m.Dst
  if ((Get-Item $src).PSIsContainer) {
    New-Item -ItemType Directory -Force -Path $dstDir | Out-Null
    Get-ChildItem $src -File -Recurse | ForEach-Object {
      $rel = $_.FullName.Substring((Resolve-Path $src).Path.Length).TrimStart('\')
      $target = Join-Path $dstDir (Split-Path $rel -Parent)
      Link-Or-Copy $_.FullName $target
      $script:total += $_.Length
    }
  } else {
    Link-Or-Copy $src $dstDir
    $total += (Get-Item $src).Length
  }
}

# buffalo_l 单独处理
$bfl = "E:\ComfyUI\ComfyUI\models\insightface\models\buffalo_l"
if (Test-Path $bfl) {
  Get-ChildItem $bfl -Filter *.onnx -File | ForEach-Object {
    Link-Or-Copy $_.FullName (Join-Path $Out "models\comfyui\insightface\models\buffalo_l")
    $total += $_.Length
  }
} else { $missing += $bfl }

Write-Host ""
Write-Host ("打包完成：{0:N1} GB" -f ($total / 1GB)) -ForegroundColor Green
if ($missing.Count) {
  Write-Host "以下路径不存在，请核对：" -ForegroundColor Yellow
  $missing | ForEach-Object { Write-Host "  - $_" }
}

Write-Host ""
Write-Host "下一步（任选其一）：" -ForegroundColor Cyan
Write-Host "  OSS :  ossutil cp -r `"$Out`" oss://你的bucket/av/"
Write-Host "  SCP :  scp -r `"$Out\*`" root@实例IP:/mnt/workspace/"
Write-Host "  然后云端: du -sh /mnt/workspace/models/*   # 对照 deploy/UPLOAD_CHECKLIST.md 校验"
