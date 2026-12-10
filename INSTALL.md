# AutoVideo 安装与模型清单（全栈）· v2（2026-12-10 定稿）

> 本文是**从零复现**这套本地视频流水线（P1 内容介绍 / P2 科普 / P3 小说推文）的完整手册：
> 每个组件干什么、放哪个目录、从哪下（含下载地址）、怎么启动、8G 显存怎么排布。
>
> 工程根：`E:\AutoVideo` · ComfyUI：`E:\ComfyUI\ComfyUI` · 素材/成片：`E:\whiteboard\`
> 主 Python：`D:\APP\python\python.exe`（3.10.9）· ComfyUI Python：`D:\APP\python312\python.exe`（3.12.8 embeddable）
> ⚠️ PowerShell 里 `py` 会命中 WindowsApps 占位符 → 一律用**绝对路径**调 python。

---

## 0. 架构总览（谁调用谁）

```
文案
 └─(LLM 分镜)→ video.json / shots.json
        │
        ├─ TTS 配音：Edge-TTS(云,0显存) / IndexTTS-2.5 / GPT-SoVITS
        │
        ├─ 出静态图：ComfyUI(SDXL)  ── 写实底模 Juggernaut-XL-v9
        │        ├─ 无人/环境 → plain txt2img
        │        ├─ 人物     → IP-Adapter FaceID PlusV2 (锁脸, 构图自由, 权重0.62)
        │        └─ 手部近景 → 可接 FaceDetailer(hand_yolov8+SAM) 修手（大近景仍不保证）
        │
        ├─ 图生视频(可选)：ComfyUI(Wan2.1 I2V-14B fp8 + lightx2v 4步)  只给英雄镜头
        │
        └─ Remotion 逐帧渲染(场景/运镜/字幕) + ffmpeg 烧字幕 → final.mp4
```

| 层 | 组件 | 是否必需 |
|---|---|---|
| 渲染 | Node.js + Remotion 4 + Microsoft Edge（当无头内核） | 必需（P1/P2/P3 都靠它出片） |
| 配音 | Edge-TTS / IndexTTS-2.5 / GPT-SoVITS | 必需其一 |
| 出图 | ComfyUI + SDXL 底模 + FaceID | P2/P3 必需；P1 不需要 |
| 动效 | Wan2.1 I2V + lightx2v | 可选增强 |
| 合成 | ffmpeg / ffprobe | 必需 |

---

## 1. 基础环境

| 项 | 版本/路径 | 说明 |
|---|---|---|
| OS | Windows 10/11 | 无 bash/WSL，全部 PowerShell |
| GPU | RTX 4060 Laptop **8G 显存** + 32G 内存 | 显存是硬约束，见 §7 |
| Python(主) | `D:\APP\python\python.exe` 3.10.9 | 跑 AutoVideo 工具、TTS、下载脚本 |
| Python(Comfy) | `D:\APP\python312\python.exe` 3.12.8 (embeddable) | 只给 ComfyUI 用；`python312._pth` 里手写了 `E:\ComfyUI\ComfyUI`、`E:\ComfyUI` 两条路径 |
| Node.js | `D:\node-v24.11.1-win-x64\` v24.11.1 | Remotion 渲染；`npm` 用 `npm.cmd`（PS 执行策略会拦 npm.ps1） |
| ffmpeg | `E:\ffmpeg-5.1.2-essentials_build\bin\ffmpeg.exe` | 含 ffprobe.exe |
| Chromium | 用 **Microsoft Edge**：`C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe` | 机器没装 Chrome；Remotion 自带 Chromium 常被墙，`--browser-executable` 指 Edge |

**pip 镜像**（国内快）：
```powershell
$env:PIP_INDEX_URL="https://pypi.tuna.tsinghua.edu.cn/simple"
# tuna 缺 comfyui-workflow-templates-media-assets 时改用华为云：
# -i https://mirrors.huaweicloud.com/repository/pypi/simple
```

---

## 2. 主 Python 依赖（AutoVideo 工具）

```powershell
D:\APP\python\python.exe -m pip install -U edge-tts faster-whisper modelscope pillow requests
# 语音对齐（可选，--align 用）
#   faster-whisper 已含；模型首次运行自动下（设 HF_ENDPOINT=https://hf-mirror.com 加速）
```

---

## 3. Remotion 工程（P1/P2/P3 出片引擎）

```powershell
cd E:\AutoVideo
npm.cmd install          # 已装过则跳过
# 渲染内核（无 Chrome）指向 Edge：
#   make_video.py 默认已带 --browser-executable 指向 msedge.exe
```

关键源码：`src/`（Remotion 工程）、`tools/make_video.py`（视频编排入口）、`tools/qc.py`（质检）。

---

## 4. ComfyUI 安装（出图 + 图生视频）

**目录**：`E:\ComfyUI\ComfyUI`（真实模型目录是 `E:\ComfyUI\ComfyUI\models\`，不是 `E:\ComfyUI\models\`）。
**Python**：`D:\APP\python312\python.exe`（embeddable 3.12.8）。

**torch 必须 cu130**（cu128 会被警告性能极差且 comfy-kitchen cuda 后端禁用）：
```powershell
D:\APP\python312\python.exe -m pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu130
```

**模型共享**：`E:\ComfyUI\ComfyUI\extra_model_paths.yaml` 里把 `E:\sd-webui-aki-v4.10\models\*` 挂进来，零重复下载；新增模型放 `E:\ComfyUI\models_extra\{diffusion_models,text_encoders,loras,clip_vision,...}`。

**必须装的 3 个插件**（ComfyUI Manager 装或 git clone 到 `custom_nodes/`）：
1. **ComfyUI_IPAdapter_plus**（`cubiq/ComfyUI_IPAdapter_plus`）— FaceID 节点
2. **ComfyUI-Impact-Pack**（`ltdrdata/ComfyUI-Impact-Pack`）— FaceDetailer / UltralyticsDetectorProvider / SAMLoader
3. **comfyui_controlnet_aux**（`Fannovel16/comfyui_controlnet_aux`）— 预处理器 + insightface 下载目录

### ⚠️ 启动参数两套（**关键，混用会崩**）

| 用途 | 启动命令 | 原因 |
|---|---|---|
| **SDXL 出图** | `python main.py --listen 127.0.0.1 --port 8188 --disable-dynamic-vram` | 8G 卡跑 SDXL+hires 若开 aimdo 动态显存 → **色块/重影/发黑**；必须回退 legacy ModelPatcher |
| **Wan I2V 图生视频** | `python main.py --listen 127.0.0.1 --port 8188`（**不加** flag，即 aimdo 开） | 14B 模型靠 aimdo 动态换入换出才能塞进 8G；关了就 OOM |

> 也就是说：**出图→关服务→换 aimdo 开→图生视频→关服务**，两段不能共用一个服务进程。
> 工具已封装：`tools/sd_gen.py` 自己 `ensure_comfy()`（但不会加 `--disable-dynamic-vram`，首次请手动按上面起好）；`tools/i2v_gen.py` 自己起 aimdo 版服务、跑完 kill。

> 🔴 **花屏红线**：8G + aimdo 下**绝对禁用 `*_fp8_scaled.safetensors`**（带逐层 scale，aimdo 读不了 → 全花屏）。只能用普通 `fp8_e4m3fn` 或 GGUF。

---

## 5. 模型清单 + 下载地址

> **国内首选下载法**（今天亲测 ~27MB/s，不用代理）：
> ```powershell
> D:\APP\python\python.exe -c "from modelscope import snapshot_download; snapshot_download('<repo_id>', local_dir=r'E:\ComfyUI\ComfyUI\models\checkpoints', allow_patterns=['<file>'])"
> ```
> HF 直连不通 / hf-mirror 429 限流时，走 ModelScope；只有 ModelScope 没有的（如 h94/IP-Adapter-FaceID）才开 7897 代理直连 huggingface.co。

### 5.1 出图底模（SDXL，P3/P2 用）

| 组件 | 文件名 | 放置目录 | 地址 | 大小 |
|---|---|---|---|---|
| **写实底模（默认）** | `Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors` | `models/checkpoints/` | ModelScope `RunDiffusion/Juggernaut-XL-v9` → https://www.modelscope.cn/models/RunDiffusion/Juggernaut-XL-v9 | 6.62G |
| 动漫底模（备用，纯线稿风，用户已弃） | `animagine-xl-4.0.safetensors` | `models/checkpoints/` | ModelScope `cagliostrolab/animagine-xl-4.0` | 6.6G |
| 旧 2.5D（SD1.5，手部差，仅留档） | `黑暗寿司 2.5D 大颗寿司2.5D - v4.0_V4.0.safetensors` | `models/checkpoints/` | 本站已备份 | 2.24G |

### 5.2 人脸锁定：IP-Adapter FaceID PlusV2（SDXL）

| 组件 | 文件名 | 放置目录 | 地址 | 大小 |
|---|---|---|---|---|
| FaceID 模型 | `ip-adapter-faceid-plusv2_sdxl.bin` | `models/ipadapter/` | https://huggingface.co/h94/IP-Adapter-FaceID （开 7897 代理直连） | 1.42G |
| FaceID LoRA(SDXL) | `ip-adapter-faceid-plusv2_sdxl_lora.safetensors` | **`models/ipadapter/` 和 `models/loras/` 各放一份** | 同上 | 354M |
| FaceID 模型(SD1.5备用) | `ip-adapter-faceid-plusv2_sd15.bin` + `_sd15_lora.safetensors` | `models/ipadapter/` | 同上 | 149M+49M |

> ⚠️ **LoRA 必须复制一份到 `models/loras/`**，否则 `IPAdapterUnifiedLoaderFaceID` 报 "LoRA model not found"（它只搜 loras 目录）。

### 5.3 手部 / 人脸修复（FaceDetailer，SDXL/SD1.5 通用）

| 组件 | 文件名 | 放置目录 | 地址 |
|---|---|---|---|
| 手部检测 | `hand_yolov8s.pt` | `models/ultralytics/bbox/` | https://huggingface.co/Bingsu/adetailer |
| 人脸检测 | `face_yolov8m.pt` | `models/ultralytics/bbox/` | 同上 |
| 抠图 SAM | `sam_vit_b_01ec64.pth` | `models/sams/` | https://dl.fbaipublicfiles.com/segment_anything/sam_vit_b_01ec64.pth |

> 限制：FaceDetailer 对**中景的小手**有用；**超大近景的孤立大手仍会失手**（检测不准、重绘更糊）→ 构图上别把手当主角，用中景/遮挡规避。

### 5.4 insightface（SD1.5 ControlNet 版 FaceID 才需要，SDXL 版不强制）

| 组件 | 位置 | 地址 |
|---|---|---|
| buffalo_l 模型 | `~/.insightface/models/buffalo_l/`；同时复制到 `extensions/sd-webui-controlnet/annotator/downloads/insightface/models/buffalo_l/`（A1111 路线才需） | https://github.com/deepinsight/insightface （自动下载） |
| CLIP-ViT-H-14 | `models/clip_vision/CLIP-ViT-H-14-laion2B-s32B-b79F.safetensors` | https://huggingface.co/laion/CLIP-ViT-H-14-laion2B-s32B-b79F |

### 5.5 图生视频：Wan2.1 I2V-14B-480P（fp8）+ lightx2v 加速

| 组件 | 文件名 | 放置目录 | 地址 | 大小 |
|---|---|---|---|---|
| I2V 主模型(fp8) | `Wan2_1-I2V-14B-480P_fp8_e4m3fn.safetensors` | `E:\ComfyUI\models_extra\diffusion_models\` | Comfy-Org 重打包 `Comfy-Org/Wan_2.1_ComfyUI_repackaged`（HF/ModelScope 均有镜像） | 15.83G |
| 文本编码器 | `umt5_xxl_fp8_e4m3fn_scaled.safetensors` | `E:\ComfyUI\models_extra\text_encoders\` | 同上（注意：此文件是 `_scaled`，但它是 **text encoder 不是 unet**，可以正常用） | 6.27G |
| VAE | `wan_2.1_vae.safetensors` | `E:\sd-webui-aki-v4.10\models\VAE\`（或 models_extra/vae） | Comfy-Org Wan repackaged | 0.24G |
| CLIP Vision | `clip_vision_h.safetensors` | `E:\ComfyUI\models_extra\clip_vision\` | Comfy-Org Wan repackaged | 1.18G |
| **加速 LoRA** | `Lightx2v\lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors` | `E:\ComfyUI\models_extra\loras\Lightx2v\` | `Kijai/WanVideo_comfy`（HF）/ lightx2v 官方 | 0.69G |

> 工作脚本：`E:\ComfyUI\wan21_i2v.py`；工具封装：`E:\AutoVideo\tools\i2v_gen.py`。
> 参数（已固化，别手改）：832×480 · **steps=4 / cfg=1.0 / shift=8.0** · uni_pc+simple · 65帧 · 16fps · 约 3.8 分钟/镜头。

### 5.6 InstantID（可选，仅纯脸特写；会强制怼脸，已不推荐）

| 组件 | 文件名 | 地址 |
|---|---|---|
| InstantID 模型 | `ip-adapter.bin` | ModelScope `InstantX/InstantID` |
| InstantID ControlNet | `ControlNetModel\diffusion_pytorch_model.safetensors` | 同上（object_info 里是反斜杠路径） |
| antelopev2 | insightface antelopev2 | ModelScope `AI-ModelScope/antelopev2` |

---

## 6. TTS 三套（按显存/需求选）

| 引擎 | 位置/启动 | 显存 | 克隆 | 用法 |
|---|---|---|---|---|
| **Edge-TTS** | 云，无进程 | **0** | 否 | `voice="edge:zh-CN-YunjianNeural"`；免费秒级，旁白/配角首选 |
| **IndexTTS-2.5** | `server.py`（ensure_indextts 自动启停） | ~5~6G | 零样本 | `it_narrator_m/it_zhongli/...`；情绪/时长可控，主角用 |
| **GPT-SoVITS** | `E:\LQD2.2.8\TTS\GPT-SoVITS\runtime\python.exe api.py -p 16860 -d cuda` | ~4G | 微调音色 | 音色预设 `E:\whiteboard\tools\voice-presets.json`（jingjing/lanyangyang/yulaoshi/jepard） |

> 三者与 SD/I2V **严格串行**（都吃 8G）。任一结束立刻 `tools\cleanup.py`。

---

## 7. 8G 显存排布纪律（硬约束）

| 进程 | 显存 | 谁负责关 |
|---|---|---|
| Edge-TTS | 0 | 无需 |
| GPT-SoVITS `api.py` | ~4G | `tts_multi.py`/`make_video.py` 用完 kill |
| IndexTTS `server.py` | ~5~6G | `ensure_indextts` 自动启停 |
| ComfyUI SDXL 出图 | 8G | `sd_gen.py` 用完（手动起服务则手动关） |
| ComfyUI Wan I2V | 8G + ~15.6G 内存 | `i2v_gen.py` 跑完自动 kill |
| Remotion/ffmpeg | CPU | 自行退出 |

**铁律**：`配置 → TTS → SD 出图 → I2V → 渲染`，任意两步不同时开。异常中断先：
```powershell
Get-CimInstance Win32_Process | ? { $_.CommandLine -match 'launch.py|api.py|IndexTTS.*server.py|ComfyUI.*main.py|main.py --listen' } | % { taskkill /PID $_.ProcessId /T /F }
```

---

## 8. 验证清单（装完逐条跑通）

1. **出图（写实底模）**：起 SDXL 服务(`--disable-dynamic-vram`) → 跑
   `D:\APP\python\python.exe E:\ComfyUI\gen3_stills.py` 里的 A_env 段，应得细腻废土城市。
2. **人脸锁**：同脚本 B_face 段（FaceID 0.62），脸端正、构图自由。
3. **图生视频**：关 SDXL 服务 → 起 aimdo 服务 → `D:\APP\python\python.exe E:\ComfyUI\i2v3.py`，A_env 段 3.5 分钟出 4 秒动态。
4. **TTS**：`tools\voice_sample.py --voice edge:zh-CN-YunjianNeural`。
5. **出片**：`tools\make_video.py projects\demo\video.json --limit 2`。

---

## 9. 已知限制（用户实拍反馈，2026-12-10）

1. **SDXL 底模选型**：animagine 出图"脆/糙/满是噪点+线稿感"（用户原话"粗糙线条"）→ 换 **Juggernaut 写实底模**后光滑细腻。半写实 2.5D 靠 prompt + 抗线稿负词。
2. **手部近景**：SDXL 仍不稳，**超大近景孤立手**（掏米/握刀特写）手指会融合穿模，FaceDetailer 也救不回 → **构图别让手当主角，用中景/半身/遮挡**。
3. **图生视频脸部特写**：Wan I2V 对**近脸特写会眨眼 flicker + 脸部轻微变形** → 脸部特写镜头**少动或干脆用静帧**；环境/中景/全景最稳。
4. **ComfyUI 两套启动参数**（§4）别混。
5. **代理**：`127.0.0.1:7897`（vortex），非 7890；HF 大流量会被 egress 限流 → 优先 ModelScope。

---

*本文与 `tools/models.json`、`PIPELINES.md` 同步维护；改模型/参数请三处一起改。*
