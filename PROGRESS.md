# P5 · drama_anime 升级进度（PROGRESS.md）

> 📘 DSW 部署文档已独立整理到 `DSW/`：[README.md](DSW/README.md)（安装流程）、[MODELS.md](DSW/MODELS.md)（33 模型/76.6 GiB 清单）、[PIPELINE_AND_PARAMS.md](DSW/PIPELINE_AND_PARAMS.md)（P5/cinema-v2/P6 工具与全部参数）。

> 执行任务书：`deploy/CLAUDE_DRAMA_ANIME_UPGRADE.md`
> 设计主文档：`docs/guides/drama-anime-upgrade.md`
> 约束：增量改造；默认 P4 流程保持不变；新流程 `--mode drama_anime` 启用。

---

## T0 · 现状审计（2026-12-15）

### git / 工作区
- `git pull --ff-only`：`已经是最新的`（main @ 60271b7）。
- `git status --short`：已有 30+ 个未提交修改/未跟踪文件（此前 P4/cinema-v3 开发产物，如 `app/tools/cinema_*.py`、`check_*.py`、`.env`）。**升级过程中不删/不回退这些改动，不 commit/push。**
- 新增/修改文件均记录在本文各任务小节。

### 入口与阶段
- 配置入口：`deploy/avconf.py`（当前无 `PIPELINE_MODE / SD_CKPT / WAN_ENGINE` 等 P5 配置）。
- 短剧入口：`app/tools/short_drama.py`（当前默认 P4）。
  - 现有阶段：`all / check / tts / stills / facestill / i2v / lipsync / face / upscale / normalize / motion / castcheck / scenecheck / render / sfx / qc`
  - 另有 `cinema-v2` 分支（`--stage check` → `cinema_prep.py`，stills → `cinema_stills.py`）。
- `deploy/run_episode.sh` 目前只透传 `--stage/--only/--rate/--shutdown`，其余参数进 `EXTRA`。

### i2v 当前引擎
- `app/tools/i2v_gen.py`：`--engine wan21`（Wan2.1 I2V-14B 480p vendor）或 `--engine wan22`（默认，`app/tools/_vendor/wan22_5b_i2v.py` = **Wan2.2 TI2V-5B fp16 + Wan22 TI2V 5B Turbo 4step LoRA**，720p）。
- **尚未接入 Wan2.2 A14B（high/low 双专家）**。

### 模型清点（`AV_MODELS=/mnt/workspace/models`，共 34G）
现有（ComfyUI 通过 `extra_model_paths.yaml` 挂 `/mnt/workspace/models/comfyui`）：
- SDXL 写实底模：`Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors` 7.1GB（**非动漫底模**）
- FaceID：`ip-adapter-faceid-plusv2_sdxl.bin` 1.49GB + LoRA 372MB；CLIP-ViT-H-14 2.53GB
- Wan2.2 TI2V-5B fp16 10.0GB；umt5_xxl_fp8_e4m3fn_scaled 6.7GB；wan2.2_vae 1.4GB；Wan22 5B Turbo LoRA 332MB
- LatentSync 1.6：`latentsync_unet.pt` 5.07GB；`configs/unet/stage2_512.yaml` 已存在；`.env` `LAT_RESOLUTION=512`
- BiRefNet_lite、RealESRGAN x2/x4、GFPGAN1.4、insightface buffalo_l

缺失（待 T3 补齐）：
- SDXL 动漫底模（Illustrious-XL 等）
- 国漫风格 LoRA
- IP-Adapter Plus SDXL（`ip-adapter-plus_sdxl_vit-h`；CLIP-ViT-H 已有可复用）
- ControlNet SDXL depth / openpose
- Wan2.2 A14B I2V high/low fp8 双专家 + lightx2v 4step LoRA
- （LatentSync 1.6 已齐；仅需确认配置可加载）

### 硬件 / 运行时
- GPU：NVIDIA A10，**23028 MiB（~22.5 GiB）**，当前空闲 0 MiB。
- ffmpeg 4.4.2 / ffprobe 已装；Python 3.10.12（venv `/mnt/workspace/venvs/av/bin/python`，torch 2.5.1+cu121）。
- 磁盘：`/mnt/workspace` 98G 已用 65G，**可用 34G**；`/tmp` 可用 ~129G（同机本地盘）。
  - 风险：SDXL 动漫底模 ~6.9G + ControlNet ~5G + IP-Adapter ~0.85G + A14B 双专家 ~30G，总计 ~43G，超过 `/mnt/workspace` 余量。大文件将按 T3 记录实际落盘位置与降级策略。
- ComfyUI v0.48.0 位于 `/mnt/workspace/ComfyUI/ComfyUI`，当前已停（无进程占显存）。

---

## T1 · 配置（deploy/avconf.py + .env）

### 改动
- `deploy/avconf.py` 新增 P5 配置项（全部读环境变量，有缺省）：
  - `PIPELINE_MODE`（默认 `short_drama`，保证默认仍是 P4 旧流程；新流程显式 `--mode drama_anime` 或 env 覆盖）
  - `SD_CKPT`（`illustrious_xl`）、`SD_STYLE_LORA`（空）
  - `WAN_ENGINE`（新流程默认 `wan22_a14b`；缺失/显存不足由 i2v 降级并打印 `[warn] fallback wan22_5b`）
  - `WAN_STEPS=4`、`WAN_CFG=1.0`、`WAN_CANDIDATES=2`、`NARRATION_MAX=0.20`
  - `summary()` 输出上述配置。
- `deploy/env.example` 增加 P5 注释模板；`.env` 写入对应变量（`PIPELINE_MODE=short_drama`，旧 P4 不受影响）。

### 验证
- 命令：`/mnt/workspace/venvs/av/bin/python deploy/avconf.py`
- 结果：打印无错；新增项输出正常（PIPELINE_MODE=short_drama, WAN_ENGINE=wan22_a14b, WAN_STEPS=4, WAN_CFG=1.0, WAN_CANDIDATES=2, NARRATION_MAX=0.2）。
- 耗时：<1s；显存：0。

---

## T2 · 资产层（app/tools/asset_bible.py）

### 改动
- 新增 `app/tools/asset_bible.py`：
  - `load_bible(path)`：读取 `<ep>/bible/{style,characters,scenes}.json`，兼容数组/对象两种写法。
  - `validate_bible()`：校验 style/negative/palette/lora_weight；角色 id 唯一 + trigger/appearance/wardrobe 必填；场景 id 唯一 + location/light/props。
  - `validate_storyboard()`：校验镜头 id/scene/chars/shot_size/angle/camera_move/action/dialogue/mode/transition/first_prompt/refs；引用不存在的 scene/char 直接报错并 `SystemExit(1)`。
  - `build_prompt(shot, bible)`：按 `style.style + 角色(trigger + name + appearance + wardrobe) + 场景(location/time/weather/props/light) + shot.first_prompt` 拼接，负向取 `style.negative`。
  - CLI：`--check`、`--prompts`；不带路径时跑内置样例（1 角色 + 1 场景 + 6 镜）。

### 验证
- 样例：`python tools/asset_bible.py --check` → `SAMPLE CHECK OK: 1 角色 / 1 场景 / 6 镜；build_prompt 含 style+trigger+wardrobe+props+light+first_prompt`。
- 反例：缺失 scene/char 的 `/tmp/bible_bad` → `CHECK FAIL (2 项)`，退出码 1。
- 耗时：<1s；显存：0。

---

## T3 · 模型补齐（2026-12-15）

### 下载/校验结果（均通过 hf-mirror；大文件落盘 `/tmp/av_models/wan22/` 再软链进 ComfyUI，避免撑爆 `/mnt/workspace`）
| 用途 | 文件 | 来源 repo | 大小 | 可加载验证 |
|---|---|---|---|---|
| SDXL 动漫底模 | `checkpoints/Illustrious-XL-v2.0.safetensors` | OnomaAIResearch/Illustrious-XL-v2.0 | 6.94 GB | `/object_info` ckpt 列表可见，出图正常 |
| 国漫风格 LoRA | `loras/GuoFengChaHua_sdxl.safetensors` | hf-mirror 国风插画 LoRA | 341 MB | ComfyUI LoraLoader 列表可见，权重 0.7 生效 |
| IP-Adapter Plus SDXL | `ipadapter/ip-adapter-plus_sdxl_vit-h.safetensors` | h94/IP-Adapter (`sdxl_models/ip-adapter-plus_sdxl_vit-h.safetensors`) | 848 MB | IPAdapterModelLoader 列表可见 |
| CLIP Vision | `clip_vision/CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors` | h94/IP-Adapter (`models/image_encoder/model.safetensors`) | 2.53 GB | CLIPVisionLoader 列表可见 |
| ControlNet SDXL depth | `controlnet/controlnet-depth-sdxl-1.0-fp16.safetensors` | diffusers/controlnet-depth-sdxl-1.0 | 2.50 GB | 补 `extra_model_paths.yaml: controlnet:` 后 ControlNetLoader 可见并实际加载 |
| ControlNet SDXL openpose | `controlnet/controlnet-openpose-sdxl-1.0.safetensors` | xinsir/controlnet-openpose-sdxl-1.0 | 2.50 GB | 同上，实际加载 |
| Depth Anything V2 Small | `/mnt/workspace/models/depth/dav2_small/model_fp16.onnx` (+preprocessor_config.json) | onnx-community/depth-anything-v2-small | 49.6 MB | `make_depth.py` 本地 ONNX 深度图正常（ORT_DISABLE_ALL） |
| Wan2.2 A14B I2V high fp8 | `/tmp/av_models/wan22/wan2.2_i2v_high_noise_14B_fp8_e4m3fn.safetensors`（软链至 unet） | Kijai/WanVideo_comfy_fp8_scaled (`Wan2_2-I2V-A14B-HIGH_fp8_e4m3fn_scaled_KJ.safetensors`，改名为 ComfyUI 原生期望名） | 15.0 GB | UNETLoader 可见，`--lowvram` 加载 |
| Wan2.2 A14B I2V low fp8 | `/tmp/av_models/wan22/wan2.2_i2v_low_noise_14B_fp8_e4m3fn.safetensors` | Kijai/WanVideo_comfy_fp8_scaled (LOW fp8_e4m3fn_scaled_KJ) | 15.0 GB | 同上 |
| lightx2v 4step LoRA high/low | `loras/Wan22-A14B/lightx2v_{high,low}_noise_4step.safetensors` → `/tmp/av_models/wan22/` | lightx2v/Wan2.2-T2V-A14B / Kijai 镜像 | 635 MB / 739 MB | LoraLoaderModelOnly 可见并加载（diff_m 键与新模型不匹配，核心 lora_down/up 已载入） |
| Wan 组件 | `wan2.2_vae.safetensors` 1.34 GB / `umt5_xxl_fp8_e4m3fn_scaled.safetensors` 6.4 GB / `clip_vision_h.safetensors` 1.26 GB | 已有/补齐 | — | ComfyUI 加载正常 |
| LatentSync 1.6 | `/mnt/workspace/LatentSync/configs/unet/stage2_512.yaml` + `checkpoints/latentsync_unet.pt`（→ `/mnt/workspace/models/LatentSync/latentsync_unet.pt`） | 已有 | 5.07 GB | 配置已切 512（`LAT_RESOLUTION=512`） |

### 改动文件
- `/mnt/workspace/ComfyUI/ComfyUI/extra_model_paths.yaml`：`av:` 下补 `controlnet: controlnet`
- 新增 `app/tools/make_depth.py`（Depth-Anything V2 ONNX 深度图）、`app/tools/make_pose.py`（OpenPose 18 关键点骨架）

### 问题与说明
- `/mnt/workspace` 余量不足：A14B 30 GB 落 `/tmp/av_models/wan22`，`models/comfyui/{diffusion_models,loras/Wan22-A14B,...}` 用软链挂载；重启后需保留 `/tmp/av_models`（或在部署脚本中重建软链）。
- **偏差记录**：A14B 使用 Kijai fp8_e4m3fn_scaled_KJ 版本（非官方原版 fp8），文件名改为 ComfyUI 原生 `wan2.2_i2v_{high,low}_noise_14B_fp8_e4m3fn.safetensors` 以匹配原生工作流。
- 环境：`diffusers` 未装（kohya 训练依赖未齐）；`transformers 5.20.2` 与 `torch 2.5.1` 不兼容警告（仅影响文本模型辅助，不影响 ComfyUI 子进程）。

---

## T4 · 场景板（app/tools/scene_plates.py）

### 改动
- `_scene_prompt`：支持 bible 场景 `plate_prompt`（优先，空景/英文），去除“no humans”导致灰线稿的问题；负向去除人物/文字/线稿。
- `_build_wide_workflow(prompt, neg, seed, ckpt, style_lora, style_weight, steps=28, cfg=5.5)`：Illustrious-XL + GuoFengChaHua 0.7，1536×864 生成后 LANCZOS 放大 1920×1080。
- 自动裁切 A（左 1/3 640×1080）、B（右 1/3 640×1080）、OTS（右侧 16:9 + 左侧 30% 前景虚化 1280×720）；写 `plates.json`（crop/sha1）+ `plates_sheet.png`。

### 验证
- 命令：`python tools/scene_plates.py <drama_pilot> --force --keep-comfy`
- 结果：`home_livingroom` 12.0s 出 `wide.png`（1920×1080，sha1 `de8c2a17e2...`）与 A/B/OTS；并排图陈设/光向一致（窗在左、炉/桌/壶在右）。
- 显存峰值：~11 GB（SDXL）；测试时 ComfyUI 已驻留模型。

---

## T6 · 关键帧（app/tools/make_keyframes.py，新增支持脚本）

### 改动
- bible 英文 prompt 优先（`appearance_en`/`wardrobe_en`/`scene.prompt_en`）。
- 角色 LoRA 缺失时 `[warn] 角色 lin_han lora 跳过` 不中断校验。
- IP-Adapter Plus 参数：默认 weight `0.28`、`weight_type=linear`、`end_at=0.5`、`embeds_scaling=K+V`、`combine_embeds=concat`（任务书 0.6–0.8 在 Illustrious-XL v2.0 上会融化/霓虹，实测 0.2–0.3 稳定；可用 env `KEYFRAME_REF_WEIGHT/IPADAPTER_END/IPADAPTER_EMBEDS` 覆盖）。
- img2img：无角色镜 denoise 0.45；有角色镜默认 0.80（可用 storyboard `denoise`/`seed` 覆盖）；有脸镜自动 seed 重试最多 8 次直到 insightface 检出合理 face bbox（`KEYFRAME_TRIES`）。
- 多角色区域 prompt/区域 IP-Adapter 已保留；产出 `keyframe_meta.json`（seed/prompt/ref/lora/ipadapter/control）与 `keyframes_sheet.png`。
- 同场 CLIP 卡口：记录全部 pairs + 按 storyboard 顺序的相邻 pairs，`adjacent_min ≥ 0.75` 才通过（可用 `--no-gate`）。

### 验证（drama_pilot 6 镜）
- 命令：`python tools/make_keyframes.py <drama_pilot> --force --keep-comfy`（逐镜固定 seed/denoise）
- 结果：6 镜 `shots/sXX/first.png` 全部生成，总耗时 63.4s（每镜约 9–12s），显存 ~11 GB。
- 同场 CLIP：`adjacent_min=0.7533`（s01-s02 0.753、s02-s03 0.753、s03-s04 0.779、s04-s05 0.800、s05-s06 0.769）→ **PASS**；all-pairs min=0.613（全对全不比）。
- 人物质量：s02 中景坐炕（脸较小被遮挡）、s03 中景桌前、s04 中近侧脸、s05 特写正脸、s06 背影拉远；风格为暖调国漫。
- 遗留：角色 LoRA 未训（T5 仅提供 `train_lora.sh`，依赖未装），当前靠 prompt + 风格 LoRA；角色跨镜脸部稳定性仍弱（s04 发型差异）。

---

## T8 · 对白（drama_tts.py + tts_multi 接入）

### 改动
- `drama_tts.py`：角色→`characters.json.voice`（lin_han=`edge:zh-CN-YunxiNeural`）、旁白 `edge:zh-CN-YunjianNeural`；逐句合成 → `audio/sXX.wav`；写 `audio/timeline.json`（speaker/text/start/end/local_start/local_end/chars/is_narration/voice/emotion）；回写 `storyboard.json` 的 duration 与 audio 路径；旁白单轨占比校验 ≤20%。
- `short_drama.py --mode drama_anime`：tts 阶段在 stills/i2v 之前执行（接入 `drama_tts.py`，替代旧 `tts_multi` 的 drama 分支）。

### 验证（drama_pilot）
- 命令：`python tools/drama_tts.py <drama_pilot/storyboard.json>`；耗时 11.8s；显存 0（edge-tts 在线合成）。
- 结果：timeline total=26.0s；旁白 3.192s 占比 **12.28%**（≤20%）；时间连续无重叠（s02 5.30–8.23、s03 9.30–11.82、s04 13.30–14.96、s05 17.30–18.93、s06 21.30–24.49）；storyboard 6 镜 duration 已回写 5/4/4/4/4/5s。

---

## P6 · 专业短视频流水线（jimeng_pro，2026-12-15）

### 需求蓝本
- `docs/guides/jimeng-ai-drama-canvas-study.md`（原始文件缺失，从粘贴缓存还原）：音频驱动反向创作——台词每句 ≤15 字、情绪 TTS + BGM/SFX 拼约 90s，再反推分镜与卡点剪辑；9:16、古风暗调、烛火闪屏/黑屏/风声转场、底部台词/侧边内心字幕、分镜归档命名、逐镜稳定性检查、样片验证后模板扩 10 集。

### 改动
- 新增 `pro_canvas.py`：共享画布（P6 默认 9:16 1080×1920@25fps、关键帧/i2v 720×1280；旧项目无 canvas 回落 1920×1080）、转场集合、`retro_film_dark` 调色、字幕配置、归档名、内心/旁白判定。
- 新增 `pro_script.py`：`script.json` + bible → `storyboard.json`；`--strict` 校验台词 ≤15/角色/场景/转场；`--from-audio` 按音频停顿/能量/拍点回写每镜 `audio_sync` 并追加运镜提示。
- 新增 `pro_audio.py`：包装 `drama_tts` → 0.25s 拍点重定时/目标时长分配/旁白占比 ≤20% → 反向分镜 → 古风程序化 SFX/BGM/环境床 + 人声闪避 + -14 LUFS 混音；写 `beats.json/sfx_plan.json/audio_report.json/master_preview.wav`。
- 新增 `pro_template.py`：内置 `gufeng_zhaidou` 8 镜 90s 模板（4 角色/3 场景），`init` 生成样片、`batch` 克隆扩集。
- 新增 `pro_qc.py`：基础 `drama_qc` + 16 项专项（画布/规格/时长/台词/提示词/镜数/目标时长/转场/调色/旁白/卡点/响度/混音/字幕/归档/逐镜闪烁稳定性）。
- 修改 `short_drama.py`：`--mode jimeng_pro`、`--script`、阶段 `script/audio/plates/stills/i2v/dc/lipsync/edit/qc` 与 `--from/--only/--force` 续跑。
- 修改 `scene_plates.py`（竖屏 A/B/OTS 608×1080 裁切 + 画幅变更离线重裁）、`make_keyframes.py`（画布感知 720×1280）、`drama_i2v.py`（720×1280）、`dynamic_comic.py`（画布/帧率）、`lipsync.py`（画外音/内心跳过口型）、`edit.py`（pro 转场/调色/ASS 双样式/混音/归档/报告/码率控制）、`drama_qc.py`（动态画布）、`asset_bible.py`（转场校验）。
- 配置/文档：`deploy/avconf.py`、`deploy/env.example`、`deploy/run_episode.sh` 补 P6 配置/用法；新增 `docs/guides/pro-short-video-pipeline.md`、`docs/pipelines/P6-jimeng-pro.md`，更新 `docs/README.md`、`CLAUDE.md`。

### 验证
- `py_compile` 全部新增/修改模块通过；旧项目 `drama_pilot` 画布仍为 1920×1080 16:9@25（兼容）。
- 模板样片 `/tmp/pro_pilot_test`：8 镜 / 90.00s / 9:16 1080×1920；bible CHECK OK（4 角色/3 场景/8 镜）；`pro_script --compile --strict` PASS；27 字违规台词门禁退出码 1。
- 真实 edge TTS 音频阶段：13 句；旁白 3.3% ≤20%；重定时 90.00s / 7 切点 on-beat；17 个事件音、2 条环境床、1 条 BGM；`master_preview.wav` 90s；响度 -13.8 LUFS。
- 合成 720×1280 24fps 素材跑 `edit.py`：5m27s（CPU）成片 1080×1920/25fps/h264/yuv420p/90.00s，`audio_mode=pro_audio`；8 个归档文件（01_反杀动态…08_雨夜独行）+ index；ASS PlayRes 1080×1920 / Default+Inner / 1 条内心小字；`pro_qc --no-base` **PASS 16/16**。
- `pro_template.py batch` 生成 ep02/ep03 均编译 PASS；`short_drama --mode jimeng_pro --stage script` 调度正常。
- 未在 GPU 主机跑真实 SDXL 场景板 → Wan2.2 A14B i2v → LatentSync 端到端；需人工在目标机跑 hero shot 确认画质/显存/耗时。当前主机缺楷/宋字体，字幕回落文泉驿正黑（建议部署机装 LXGW WenKai / Noto Serif CJK）。

