---
name: video-anime
description: P5 动漫短剧流水线（本地 8G 版 / 国漫风）。用户说"动漫短剧/国漫短剧/漫剧/2D 短剧/红果那种国漫"时使用。全流程 bible→plates→tts→stills→review→i2v→upscale→lipsync→edit→qc，带关键帧版本归档 + approvals 审批门禁 + 结构化视频 prompt（即梦式）。
---

# P5 动漫短剧流水线（本地 8G / 国漫风）

> 引擎实体：`E:\AI\engines\autovideo`；工具脚本：`E:\AI\pipelines\autovideo\tools\`；项目：`E:\AI\projects\shortdrama\<名>\`。
> 详细文档：`E:\AI\docs\pipelines\P5-drama-anime-local.md`；即梦工作流拆解：`E:\AI\docs\guides\jimeng-ai-drama-canvas-study.md`。
> Python：`D:\APP\python\python.exe`（绝对路径，勿用 `py`）。

## 阶段（drama_anime.py 编排）
```
bible → plates → tts → stills → review → i2v → upscale → lipsync → edit → qc
```
命令：
```powershell
cd E:\AI\pipelines\autovideo
D:\APP\python\python.exe tools\drama_anime.py E:\AI\projects\shortdrama\<项目> --stage all
# 单阶段 / 单镜：--stage stills --only 2,3 --force
# 审片：--stage review；审批：--approve s01,s02 / --reject s05 --note "脸崩了"
```

## 项目结构
```
bible/{style,characters,scenes}.json   风格/角色卡/场景卡
storyboard.json                        分镜（含 geography/wardrobe_lock/screen_direction/refs）
stills/shot-XX.png + stills/versions/  关键帧 + 版本归档
approvals.json                         审批状态（待检查/已确认/用户否决）
clips/ · out/{audio,subs.srt,final.mp4,qc-report.md,review-sheet.png}
```

## 关键规范（即梦式专业流程，2026-12-15 落地）
1. **storyboard 硬约束字段**：`geography`（方位/站位）、`wardrobe_lock`（{角色id:服装} 锁定）、`screen_direction`（画面朝向防越轴）、`refs`。
2. **结构化视频 prompt**（`asset_bible.build_video_prompt`，i2v_gen 已切）：
   `【一、场景描述】【二、空间关系与通用提示词】【三、本镜头】` 三节。
3. **审批门禁**：i2v 默认只跑「已确认」镜头；未确认跳过（应急 `--allow-unapproved` / `--force`）。
4. **版本归档**：重出关键帧自动 `versions/<sid>_vNN.png`，版本 +1，旧版不删。
5. **无旁白**：分镜只写 `dialogue`；有对白镜头 `dur = 音频 + 0.26s`（drama_tts）。
6. **口型**：动漫脸用 deepghs anime_face_detection ONNX 回退（已 patch LatentSync `face_detector.py`）；但 8G 只能 LatentSync 1.5（256，嘴糊），1.6（512 根治）需 DSW 18G。`style.lipsync=false` 默认跳过。

## 模型 / LoRA（2026-12-15 配好）
- 底模：`animagine-xl-4.0.safetensors`（SDXL，Danbooru 日系）
- 风格 LoRA（`bible/style.json` 的 `loras`，已下载到 `E:\sd-webui-aki-v4.10\models\Lora\动漫\`）：
  - `guofeng_illustration_sdxl.safetensors`（trigger `guofeng, chinese style`，权重 0.6）
  - `chinese_architecture_sdxl.safetensors`（trigger `cnarchi`，权重 0.9）
- 负向词已加 `japanese room, tatami, shoji, sliding door, kimono, japanese clothes...`（压日式）
- ⚠️ 仍有残留：国风 LoRA 会把房间画成「古风宅院/精装木屋」而非「贫困土坯土屋」；要更强需再加「土墙肌理/砖炕/土灶」LoRA 或换中国乡村题材底模。
- 视频：Wan2.1 I2V-14B 480p fp8 + lightx2v 4步；超分 RealESRGAN_x4plus_anime_6B（`--stage upscale`）。

## 角色一致性（IP-Adapter Plus，已装）
- 参考图：`python tools\make_charrefs.py <项目>` → 生 `refs/<cid>.png`（白底全身，不挂建筑 LoRA）
- make_keyframes 自动把 `refs/<cid>.png` 挂到 `IPAdapterAdvanced`（默认 `style transfer`，单角色 0.55 / 双角色 0.4）；`--no-ipadapter` 关闭
- 模型：`models/ipadapter/ip-adapter-plus_sdxl_vit-h.safetensors`、`models/controlnet/controlnet-canny-sdxl-1.0-fp16.safetensors`
- 可选 ControlNet：shot 加 `"controlnet": {"image": "...", "strength": 0.7, "type": "canny"}`
- ⚠️ linear 权重会带入白底构图 → 用 `style transfer`；特写 0.4–0.45；双人镜只挂一张 ref 另一个角色会漂

## 已知坑
- ComfyUI 新版 aimdo 跑 Wan 报 `HostBuffer.read_file_slice failed`（Windows error 1450）→ 启动加 `--disable-pinned-memory --disable-fast-disk`（i2v_gen 已固化）。
- img2img denoise 0.7 会把人物抹掉 → 有角色镜头走 txt2img（make_keyframes 已默认）。
- 缺角色 LoRA / IP-Adapter Plus / ControlNet → 角色一致性弱，是当前最大短板。
