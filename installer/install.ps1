# video-pipelines 一键脚手架（Windows PowerShell）
# 用法: powershell -ExecutionPolicy Bypass -File installer\install.ps1
$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent $PSScriptRoot
$App  = Join-Path $Repo "app"

Write-Host "== video-pipelines 安装 ==" -ForegroundColor Cyan
Write-Host "仓库根: $Repo"

function Have($cmd) { return [bool](Get-Command $cmd -ErrorAction SilentlyContinue) }

# 1) 前置检查
$miss = @()
if (-not (Have node)) { $miss += "Node.js (https://nodejs.org)" }
if (-not (Have npm))  { $miss += "npm（随 Node.js）" }
if (-not (Have python) -and -not (Have py)) { $miss += "Python (https://www.python.org)" }
if (-not (Have ffmpeg)) { Write-Host "[warn] 未在 PATH 找到 ffmpeg —— 请装好并把路径写进 config.json / 加入 PATH" -ForegroundColor Yellow }
if ($miss.Count) {
  Write-Host "[错误] 缺少前置工具：" -ForegroundColor Red
  $miss | ForEach-Object { Write-Host "  - $_" }
  Write-Host "装好后再跑本脚本。" -ForegroundColor Red
  exit 1
}

$Py = if (Have python) { "python" } else { "py" }

# 2) 生成 config.json
$cfg = Join-Path $Repo "config.json"
$ex  = Join-Path $Repo "config.example.json"
if (-not (Test-Path $cfg)) {
  Copy-Item $ex $cfg
  Write-Host "[配置] 已生成 config.json，请按本机安装路径修改（SD / ComfyUI / TTS / ffmpeg）" -ForegroundColor Yellow
} else {
  Write-Host "[配置] config.json 已存在，跳过"
}

# 3) Node 依赖
Write-Host "[npm] 安装 Remotion 依赖 ..." -ForegroundColor Cyan
Push-Location $App
try {
  npm install --no-audit --no-fund
} finally { Pop-Location }

# 4) Python 依赖
Write-Host "[pip] 安装 Python 依赖 ..." -ForegroundColor Cyan
& $Py -m pip install -r (Join-Path $PSScriptRoot "requirements.txt")

# 5) 自检
Write-Host "[自检] 解析到的工具路径：" -ForegroundColor Cyan
Push-Location $App
try { & $Py "tools\paths.py" } finally { Pop-Location }

Write-Host ""
Write-Host "== 完成 ==" -ForegroundColor Green
Write-Host "下一步：" -ForegroundColor Green
Write-Host "  1) 编辑 $(Join-Path $Repo 'config.json') 填写 SD/ComfyUI/TTS 路径"
Write-Host "  2) cd app ; $Py tools\make_video.py projects\demo\video.json"
Write-Host "  详细安装（ComfyUI / SD / TTS / 模型下载）见 INSTALL.md"
