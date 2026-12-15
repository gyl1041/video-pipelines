# 模型总账（Model Registry）

> 📘 **最新 DSW 部署模型清单（33 文件 / 76.6 GiB，含 Wan2.2 A14B、Illustrious-XL、GuoFeng LoRA、IP-Adapter Plus、ControlNet SDXL、BiRefNet_lite、Depth Anything V2、LatentSync 1.6 等）见 [`DSW/MODELS.md`](../../DSW/MODELS.md)**；机器可读真源 `deploy/models.manifest`。本页保留 P4 模型参数参考。

> 所有流水线用到的模型、来源、参数，一处查全。改动必须同步本文件。
> 工具：ComfyUI（出图/图生视频/超分/修脸）、SD WebUI（旧管线）、GPT-SoVITS / IndexTTS / Edge-TTS（配音）、Remotion（渲染）、MuseTalk（口型）。

---

## 1. 出图底模（SDXL / SD1.5）

### 1.1 Juggernaut XL v9（★ P3/P4 主用，写实）
| 项 | 值 |
|---|---|
| 文件 | `Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors`（6.62 GB） |
| 类型 | SDXL 1.0 微调，写实/电影感 |
| 位置 | `E:\ComfyUI\ComfyUI\models\checkpoints\`（经 extra_model_paths 共享） |
| 来源 | ModelScope `RunDiffusion/Juggernaut-XL-v9` |
| 默认分辨率 | 空镜 **1344×768 / 1216×704**；人物 **1024×576 ~ 1216×704** |
| 采样 | steps **40** · cfg **5.0** · sampler **dpmpp_2m** · scheduler **karras** |
| hires 二遍 | 放大 **1.5×** · denoise **0.45~0.5** · steps 保持 40 |
| 负向 | `lineart, line art, cel shading, anime, cartoon, sketch, doodle, flat color, crude, rough lines, grain, noise, film grain, jpeg artifacts, lowres, blurry, text, words, watermark, signature, seal, extra limbs, deformed, bad anatomy, extra fingers, fused fingers, mutated hand` |
| 正向补强 | `semi-realistic 2.5d render, smooth soft shading, subsurface scattering, detailed textures, polished concept art, depth of field, volumetric light` |
| 为什么用它 | animagine-xl-4.0 本质"脆/糙/噪点"，加风格词也压不住；Juggernaut 出图光滑、无笔触颗粒（2026-12-10 定稿） |
| 服务启动 | **必须 `--disable-dynamic-vram`**，否则 8G 卡跑 SDXL+hires 出彩块/ghosting/发黑 |

### 1.2 SD1.5 系列（P2 科普 / 旧管线，可选）
统一 896×504（或 832×480）· steps **26~30** · cfg **6.0~7.0** · sampler DPM++ 2M Karras

| 模型 | 大小 | 适用 | steps/cfg |
|---|---|---|---|
| 黑暗寿司 2.5D v4.0 | 2.24 GB | 通用 2.5D 出图（默认） | 28 / 6.5 |
| 麦橘写实 v7 (majicMIX) | 1.99 GB | 现代写实 | 28 / 6.5 |
| 古风·仙侠小说 V1 | 2.14 GB | 古装/仙侠 | 28 / 7.0 |
| niji v5 古风 | 2.03 GB | 古风氛围图 | 26 / 7.0 |
| niji 古风换装 v2 | 2.03 GB | 服装/武器 | 26 / 7.0 |
| 极光写实 V2.6.1 | 3.84 GB | 高保真写实（慢） | 30 / 6.0 |
| animagine-xl-4.0 | 6.46 GB | ⚠️ 已弃用（粗糙） | — |

---

## 2. 人物一致性（锁脸）

### 2.1 IP-Adapter FaceID plusv2（★ 现役）
| 项 | 值 |
|---|---|
| 模型 | `ip-adapter-faceid-plusv2_sdxl.bin`（1.39 GB）+ `ip-adapter-faceid-plusv2_sdxl_lora.safetensors`（0.35 GB） |
| 位置 | `models/ipadapter/` + **LoRA 必须同时复制一份到 `models/loras/`** |
| 节点 | `IPAdapterUnifiedLoaderFaceID`(preset=FACEID PLUS V2, lora_strength 0.6) → `IPAdapterFaceID` |
| 权重 | **weight 0.62 / weight_faceidv2 0.85**（出图）；修脸时 **0.55 / 0.80** |
| 参考图 | `series.json` → `characters.<角色>.ref_images[0]` |
| 前提 | insightface 0.7.3 + buffalo_l；`CLIP-ViT-H-14-laion2B-s32B-b79F.safetensors` |
| 特点 | 锁脸但**构图自由**（全景/中景/持械都正常） |

### 2.2 InstantID（⚠️ 弃用）
`ip-adapter.bin`(1.57 GB) + ControlNet `diffusion_pytorch_model.safetensors`(2.33 GB)。
只要人脸特写，全被强行怼成脸部特写 → 故事片不可用。仅保留给纯特写镜头。

### 2.3 FaceDetailer 修脸（P4 必用）
| 项 | 值 |
|---|---|
| 节点 | Impact Pack `FaceDetailer` |
| 检测 | `bbox/face_yolov8m.pt` + `sam_vit_b_01ec64.pth` |
| 参数 | guide_size **1024** · steps **18** · cfg **4.5** · denoise **0.55** · feather 10 · bbox_dilation 16 · crop_factor 1.8 · sam_threshold 0.93 |
| model 接线 | 必须接 **IPAdapterFaceID**（锁身份），否则高 denoise 掉脸型 |
| 实测 | 嘴部清晰度 12.7 → **46.9**，与参考图余弦 0.547（几乎无损） |
| 代价 | 逐帧独立重绘，脸区灰度差 2.4 → ~8（轻微纹理闪动） |

---

## 3. 图生视频（i2v）

### 3.1 Wan2.1 I2V-14B-480P fp8（★ 现役）
| 项 | 值 |
|---|---|
| 权重 | `Wan2_1-I2V-14B-480P_fp8_e4m3fn.safetensors`（15.83 GB） |
| 位置 | `E:\ComfyUI\models_extra\diffusion_models\` |
| 加速 LoRA | `Lightx2v\lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors`，强度 1.0 |
| 参数 | steps **4** · cfg **1.0** · shift **8.0** · sampler **uni_pc** · scheduler **simple** |
| 输出 | **832×480 · 16fps**，帧数 4n+1，封顶 **81 帧**（~5s） |
| 时长 | 预热后 **3.5~3.8 分钟/镜头** |
| 服务 flag | **aimdo 开**（不加 `--disable-dynamic-vram`），与 SDXL 出图模式互斥，必须切服务 |
| 🔴 硬坑 | 8G 卡 **禁用 `_scaled` 权重**（fp8_scaled 会全花屏）；不用蒸馏 LoRA 则 20 步×65 帧≈30 分钟/镜 |

### 3.2 Wan2.2 I2V 14B（⛔ 已弃用，26.6 GB 死重）
`wan2.2_i2v_high/low_noise_14B_fp8_scaled.safetensors` — 本机 aimdo 环境读不了 scaled，从未跑通。
`flux1-dev-fp8.safetensors`（16 GB）也未在四套流水线中使用。

---

## 4. 超分 / 口型

### 4.1 Real-ESRGAN（P4 必用）
| 项 | 值 |
|---|---|
| 模型 | `RealESRGAN_x4plus.pth`（位于 `E:\sd-webui-aki-v4.10\models\RealESRGAN`，ComfyUI 共享） |
| 工作流 | UpscaleModelLoader → LoadImage → ImageUpscaleWithModel → ImageScale(lanczos, **1920×1080**) → SaveImage |
| 编码 | libx264 · **crf 16** · yuv420p |
| 速度 | 832×480 每帧 ~3.6s（8G），3.5s 镜头（104 帧）≈ 6 分钟 |
| 顺序 | **i2v → lipsync → face_restore → upscale → render**（绝不可反） |

### 4.2 MuseTalk v15（口型）
| 项 | 值 |
|---|---|
| 位置 | `D:\MuseTalk`（独立 venv） |
| 嘴部贴图 | **固定 256×256**（因此必须最后超分） |
| 对齐 | 片段按 `音频时长 + 0.25s`；短了末帧 clone 冻结补齐 |
| 速度/显存 | ~55s/镜 · 峰值 **7.7/8.2 GB**（必须独占，先杀 ComfyUI） |

---

## 5. 配音（TTS）

| 引擎 | 模型/音色 | 用途 | 参数 |
|---|---|---|---|
| **GPT-SoVITS v2** | jingjing（纪实女声）/ lanyangyang（慵懒）/ yulaoshi（知性女）/ jepard（沉稳男） | 系列固定角色，可克隆音色 | 逐句合成；speed 0.85~1.0；参考音频走 zero-shot |
| **IndexTTS** | it_narrator_m / it_zhongli 等 | P4 带语气对话 | emo_vector + emo_alpha 控制情绪 |
| **Edge-TTS** | `edge:zh-CN-YunjianNeural` 等 | 免 GPU 旁白 | 免费、无需克隆 |

- GPT-SoVITS 本地服务：`runtime\python.exe api.py -p 16860 -d cuda` → `POST /set_model` 再 `POST /`
- ⚠️ 自带版本只支持 v1/v2；ModelScope 的 aihobbyist 是 v4 → 权重不兼容，改用 v2 基座 + v4 参考音频 zero-shot
- 音色预设：`tools/_vendor/tools\voice-presets.json`

---

## 6. 渲染 / 字幕

| 项 | 值 |
|---|---|
| 引擎 | Remotion 4（`E:\AutoVideo`），Chromium → 用 Edge（`msedge.exe`） |
| 帧率 | 30 fps（i2v 16 fps 会补帧） |
| 字幕 | libass 烧录；FontSize **18**（288 行基准，1080p 约 67px）· MarginV **40** · Outline **2** |
| 字幕规则 | **一句一行**；按标点切，硬上限 16 字；长句先按标点断 |
| 安全区 | 底部留 **190~200px** |
| 编码 | libx264 crf 16~18 + aac |

---

## 7. 硬件与并发纪律

- RTX 4060 Laptop **8 GB** + 32 GB RAM
- **SDXL 出图**：ComfyUI 加 `--disable-dynamic-vram`
- **i2v / 超分**：ComfyUI 开 aimdo（不加该 flag）
- **TTS / SD / i2v / MuseTalk 严格串行**，谁跑谁独占显存
- 一次性流水线跑完必须回收进程（`--keep` 可保留调试）
