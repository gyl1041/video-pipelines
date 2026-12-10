# 安装指南（INSTALL）

> 目标：从零到跑出第一条视频。全程 PowerShell（Windows），Linux/macOS 思路一致（换成对应包管理器）。
> 「可选」组件只在你需要对应能力（出图 / 图生视频 / 本地克隆音色）时才装。

---

## 0. 先决条件

| 工具 | 版本 | 安装 |
|---|---|---|
| **Node.js** | ≥ 18（推荐 20/22 LTS）| https://nodejs.org/zh-cn/download |
| **Python** | ≥ 3.10（推荐 3.10/3.11）| https://www.python.org/downloads/ |
| **ffmpeg** | 任意近期版 | `winget install Gyan.FFmpeg`（或 https://www.gyan.dev/ffmpeg/builds/ 解压后把 `bin` 加入 PATH）|
| **Git** | 最新 | https://git-scm.com/download/win |

验证：
```powershell
node -v ; npm -v ; python --version ; ffmpeg -version ; git --version
```

> 说明：本文所有 `python` / `pip` 若在你的机器上不可用，用 `py` 或绝对路径（如 `py -3.11`）。

---

## 1. 安装本项目的依赖

```powershell
git clone <你的仓库地址> video-pipelines
cd video-pipelines\app

# Node 依赖（Remotion）
npm install

# Python 依赖（编排 + Edge-TTS + 对齐 + 模型下载）
pip install -r ..\installer\requirements.txt
```

或直接跑一键脚手架：
```powershell
powershell -ExecutionPolicy Bypass -File ..\installer\install.ps1
```
它会：生成 `config.json`（若无）、`npm install`、`pip install -r`，最后跑 `python tools\paths.py` 自检。

---

## 2. 配置路径（config.json）

把 `config.example.json` 复制为仓库根目录的 `config.json`，按你本机的实际安装位置改：

```json
{
  "ffmpeg":  "E:\\ffmpeg-5.1.2-essentials_build\\bin\\ffmpeg.exe",
  "ffprobe": "E:\\ffmpeg-5.1.2-essentials_build\\bin\\ffprobe.exe",
  "comfy_root": "E:\\ComfyUI\\ComfyUI",
  "comfy_py":   "D:\\APP\\python312\\python.exe",
  "comfy_url":  "http://127.0.0.1:8188",
  "sd_home":    "E:\\sd-webui-aki-v4.10",
  "sd_host":    "http://127.0.0.1:7860",
  "tts_home":   "E:\\GPT-SoVITS",
  "tts_host":   "http://127.0.0.1:16860",
  "index_home": "E:\\IndexTTS",
  "index_host": "http://127.0.0.1:16861",
  "browser":    "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe"
}
```

- 任一项留空 / 不存在 → 自动用 PATH 探测（`ffmpeg`、`npx`）或默认目录。
- 也可以用**环境变量**覆盖：`FFMPEG_BIN` / `COMFY_ROOT` / `COMFY_PY` / `SD_HOME` / `TTS_HOME` / `INDEX_HOME` 等（优先级高于 config.json）。
- 自检：
```powershell
python tools\paths.py
```

---

## 3. 配音引擎（三选一或混用）

### 3.1 Edge-TTS（推荐，免费、零显存，默认）
已在 `requirements.txt` 里（`edge-tts`），装完即用，**无需起服务**。音色写 `edge:zh-CN-XiaoxiaoNeural` 等。
```powershell
python tools\voice_sample.py --voice edge:zh-CN-XiaoxiaoNeural --text "你好，这是试音。"
```

### 3.2 GPT-SoVITS（本地克隆音色，需 GPU ~4G）
- 下载：https://github.com/RVC-Boss/GPT-SoVITS
- 启动 API（端口 16860）：
```powershell
cd <GPT-SoVITS 目录>
runtime\python.exe api.py -p 16860 -d cuda
```
- 把 `config.json` 的 `tts_home` 指过去；音色用预设名（见 `app\tools\_vendor\voice-presets.json`）。
- 参考音频 + 模型需按 GPT-SoVITS 文档准备（v2 基座 + 参考 wav 即可零样本）。

### 3.3 IndexTTS（本地情绪配音，进阶，需 GPU ~5~6G）
- 下载：https://github.com/index-tts/index-tts
- 起服务（端口 16861，按项目 README），`config.json` 的 `index_home` 指过去。
- 音色：`it_narrator_m` / `it_narrator_f` / `it_zhongli` / `it_kafka` / `it_march7`。

> 配音全部做完再出图（都吃显存）。脚本会自动启停；中断用 `python tools\cleanup.py`。

---

## 4. 出图引擎（P2/P3 需要，需 NVIDIA GPU ≥ 8G）

### 4.1 Stable Diffusion WebUI (AUTOMATIC1111)
- 下载：https://github.com/AUTOMATIC1111/stable-diffusion-webui
- 启动（API 模式）：
```powershell
cd <sd-webui 目录>
webui-user.bat    # 首次会自动装依赖；或用其 python\python.exe launch.py --api --listen --port 7860
```
- `config.json` 的 `sd_home` 指过去，`sd_host` 默认 `http://127.0.0.1:7860`。
- 放**基础模型**到 `models\Stable-diffusion\`（safetensors）。
- 角色一致性（P3）另需 **IP-Adapter FaceID**（`ip-adapter-faceid-plusv2_sd15`）+ `insightface` + `buffalo_l`，详见 `app\PIPELINES.md` 与 SD 扩展文档。

### 4.2 ComfyUI（出图 + 图生视频 i2v）
- 下载：https://github.com/comfyanonymous/ComfyUI
- 启动：
```powershell
cd <ComfyUI 目录>
python main.py --listen 127.0.0.1 --port 8188
```
- `config.json` 的 `comfy_root` / `comfy_py` 指过去。

### 4.3 ComfyUI 人物一致性（P3 的 FaceID + 修脸修手，可选但推荐）

P3 推文要在 ComfyUI 里做**跨镜同一张脸 + 修手**，需装 3 个自定义节点 + 模型（节点装进 `<ComfyUI>/custom_nodes/`）：

```powershell
cd <ComfyUI>\custom_nodes
git clone https://github.com/cubiq/ComfyUI_IPAdapter_plus.git
git clone https://github.com/ltdrdata/ComfyUI-Impact-Pack.git
git clone https://github.com/ltdrdata/ComfyUI-Impact-Subpack.git
# 用 ComfyUI 的 python 装依赖
<ComfyUI>\python.exe -m pip install insightface onnxruntime opencv-python ultralytics segment-anything piexif dill
```

模型（放到对应目录）：
| 文件 | 目录 | 来源 |
|---|---|---|
| `ip-adapter-faceid-plusv2_sd15.bin` + `..._lora.safetensors` | `models/ipadapter/` | HF `h94/IP-Adapter-FaceID` |
| `buffalo_l/`（det_10g.onnx / w600k_r50.onnx / 1k3d68.onnx / 2d106det.onnx / genderage.onnx）| `models/insightface/models/buffalo_l/` | HF `deepghs/insightface` (buffalo_l/*) |
| `face_yolov8m.pt`、`hand_yolov8s.pt` | `models/ultralytics/bbox/` | HF `Bingsu/adetailer` |
| `sam_vit_b_01ec64.pth` | `models/sams/` | HF `ybelkada/segment-anything` (checkpoints/) |

示例下载（走 hf-mirror，国内快）：
```powershell
$env:HF_ENDPOINT="https://hf-mirror.com"
python -c "from huggingface_hub import hf_hub_download as d; d('h94/IP-Adapter-FaceID','ip-adapter-faceid-plusv2_sd15.bin',local_dir=r'<ComfyUI>\models\ipadapter'); d('h94/IP-Adapter-FaceID','ip-adapter-faceid-plusv2_sd15_lora.safetensors',local_dir=r'<ComfyUI>\models\ipadapter')"
```
> 无需 FaceID 时，`sd_gen.py` 会自动回退 A1111（`--backend a1111`）。默认 `--backend auto` 优先 ComfyUI。

---

## 5. 图生视频（i2v）模型 —— 重要

i2v 用 **Wan2.1 I2V-14B-480P 普通 fp8** + **lightx2v 4 步蒸馏 LoRA**。

> ⚠️ **绝对不要用 `*_fp8_scaled.safetensors`**。在 comfy-aimdo 动态显存下它会被读成乱码 → 画面全花屏。
> aimdo 只原生支持**普通 fp8（`float8_e4m3fn`/`e5m2`）**和 GGUF int8/int4。

模型放这些目录（ComfyUI 的 `models/` 下）：
```
ComfyUI/models/diffusion_models/  Wan2_1-I2V-14B-480P_fp8_e4m3fn.safetensors
ComfyUI/models/text_encoders/     umt5_xxl_fp8_e4m3fn_scaled.safetensors   (文本编码器可以用 scaled)
ComfyUI/models/vae/               wan_2.1_vae.safetensors
ComfyUI/models/clip_vision/       clip_vision_h.safetensors
ComfyUI/models/loras/Lightx2v/    lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors
```

用 ModelScope 下载（国内快）：
```powershell
pip install modelscope
modelscope download --model Kijai/WanVideo_comfy `
  --include "Wan2_1-I2V-14B-480P_fp8_e4m3fn.safetensors" "Lightx2v/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors" `
  --local_dir "<ComfyUI 目录>\_dl_wan"
```
然后把文件移动到上面各目录（或把 `_dl_wan` 里的路径软链/复制过去）。
SD 所需的文本编码器 / VAE / clip_vision 同法下载。完整清单见 [`models/README.md`](models/README.md)。

---

## 6. 自检 + 冒烟测试

```powershell
cd app
python tools\paths.py                    # 打印各工具解析路径
python tools\make_video.py projects\demo\video.json --limit 1 --no-render   # TTS+props
python tools\make_video.py projects\demo\video.json --no-tts                # 渲染+烧字幕
# 看 app\projects\demo\out\final.mp4
```

> 首次 `make_video` 渲染时 Remotion 可能需要下载 headless Chrome（联网一次即可）；
> 若本机有 Edge/Chrome，在 config.json 的 `browser` 指定可跳过下载。

---

## 7. 常见问题

| 现象 | 处理 |
|---|---|
| `ffmpeg not found` | 装 ffmpeg 并加入 PATH，或 config.json 写绝对路径 |
| Remotion 渲染报浏览器错误 | 指定 `browser` 为 Edge/Chrome 路径，或放行其下载 |
| `ModuleNotFoundError: paths` | 用 `python tools\xxx.py` 运行（脚本目录会在 sys.path）；不要从别的目录 import |
| SD 出图带文字/印章 | 负面词加 `text, watermark, seal`，或改用 Remotion 图形 |
| i2v 画面全花 | 用了 `_fp8_scaled` 权重，换成普通 `fp8_e4m3fn` |
| 显存不足 / OOM | SD、TTS、ComfyUI 必须串行；`python tools\cleanup.py` 清理残留 |
| 字幕越往后越不同步 | 用 `--align`（逐词对齐）；别手改 `gap_ms` 后不加 `--align` |

更多坑见 `app\PIPELINES.md` 与 `docs\skills\*.md`。
