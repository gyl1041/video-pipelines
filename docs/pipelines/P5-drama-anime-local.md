# P5 · 动漫短剧流水线（本地 8G 版 · 历史参考）

> ⚠️ **P5 独立入口已停用**：短视频/短剧只用 P6 `jimeng_pro`（见 `docs/pipelines/P6-jimeng-pro.md`）。本文保留为共享底层工具与历史参考，不要按本文旧流程操作。

> 2026-12-15 落地，当天 v2 修正（去旁白 / 对白驱动时长 / 环境底噪 / 30fps / trim / 超分）。
> 与 DSW 版设计一致（仓库 docs/guides/drama-anime-upgrade.md），按 8G 现实裁剪：
> - 视频：**Wan2.1 I2V-14B 480p fp8 + lightx2v 4步**（沿用当前版本，不跑 Wan2.2 A14B）
> - 关键帧：animagine-xl-4.0（SDXL 动漫）+ 场景板裁切 img2img
> - 口型：**跳过**（LatentSync 1.5 用 insightface 检测人脸，二次元脸检测不到 → `style.lipsync=false`）
> - 无角色 LoRA / IP-Adapter Plus：靠 固定 seed + wardrobe 写死 + 场景板 img2img

## 目录
```
E:\AI\pipelines\autovideo\tools\
  asset_bible.py      bible 校验 + prompt 拼装
  scene_plates.py     广角场景图 1 张 → 裁切 wide/A/B/OTS
  make_keyframes.py   场景板 img2img + 角色 prompt → stills/shot-XX.png
  drama_tts.py        逐句对白 TTS + timeline.json + cues.json + cue-XX.wav
  drama_anime.py      编排（bible→plates→tts→stills→i2v→upscale→lipsync→edit→qc）
  drama_edit.py       trim 首尾 / 拼接 / 字幕 / 调色 / 环境底噪 / 混音 → out/final.mp4
  drama_qc.py         量化 QC → out/qc-report.md
  （i2v_gen.py / upscale.py / camera_moves.py 等沿用现有）

E:\AI\projects\shortdrama\<项目>\
  bible\{style,characters,scenes}.json
  storyboard.json
  scenes/<sid>/plates\*.png
  stills\shot-XX.png
  clips\scene-XX.mp4
  out\{audio,cues.json,timeline.json,subs.srt,final.mp4,qc-report.md}
```

## 运行
```powershell
cd E:\AI\pipelines\autovideo
D:\APP\python\python.exe tools\drama_anime.py E:\AI\projects\shortdrama\<项目> --stage all
# 单阶段：--stage bible|plates|tts|stills|i2v|upscale|lipsync|edit|qc
# 只跑某几镜：--only 2,3 --force
```

## 短剧化规范（2026-12-15 v2 修正，踩过的坑）
1. **不要旁白**：`storyboard.json` 只写 `dialogue`；短剧靠对白推进（Pilot 旁白占比 0%）
2. **镜头时长紧跟台词**：`drama_tts` 里有对白的镜头 `dur = 音频 + 0.26s`（不再按分镜 duration 硬拉长）→ 消灭大量空白
3. **环境底噪铺满**：`drama_edit` 用 `anoisesrc`（brown，lowpass 520）合成室内/风噪底，跟对白 amix → 没有死寂段
4. **帧率统一 30fps**：i2v_gen 默认 minterpolate 到 30；edit 不再强制 25（之前 25 会抽帧卡顿）
5. **每段 clip 裁首尾**：HEAD_TRIM=0.35s（Wan 开头常静止 0.3–0.5s）/ TAIL_TRIM=0.20s（尾帧漂移）
6. **空镜低 denoise**：无角色镜头 `denoise ≤ 0.45`（保住场景板布局）；有角色镜 0.7
7. **超分**：`--stage upscale` = `upscale.py --engine esrgan --fast`（RealESRGAN_x4plus_anime_6B，832x480→1080p；~3min/111帧）；赶时间可 `--engine ffmpeg`
8. **字幕**：单行、17 号加粗、底部 30 边距

## 关键修复（踩坑记录）
- **`HostBuffer.read_file_slice failed` / Windows error 1450**：ComfyUI 新版 aimdo 的 pinned memory + fast-disk 在 32G 机器上读 Wan 14B 权重失败。
  修法：ComfyUI 启动加 `--disable-pinned-memory --disable-fast-disk`（已写进 `i2v_gen.py` 的 `ensure_server`）。
- **LatentSync on 动漫脸**：insightface buffalo_l 检测不到二次元脸 → `Face not detected`；漫剧风默认 `lipsync=false` 跳过。
- **img2img denoise**：0.55 放不进人物；0.70 能出人物但场景会挪位；没有角色 LoRA 时两者不可兼得。
- **i2v 实测耗时**：61 帧 ≈ 3.5–4 min；77 帧 ≈ 4.3 min（8G laptop，wan21 4步）

## 已知限制 / 下一步
- **角色一致性弱**：本地没训角色 LoRA（kohya 未装）。要提升：DSW 训 LoRA 后把 `.safetensors` 放 `E:\sd-webui-aki-v4.10\models\Lora\动漫\`，在 `characters.json` 填 `lora` + `lora_weight`
- **口型**：本地跳过；要口型需 DSW LatentSync 1.6 或实拍脸
- **无 IP-Adapter Plus / ControlNet**：补上能明显改善"人物放进场景"
- **曝光一致性**：同场镜头 YAVG 差仍可能 >10（关键帧亮度不齐）→ 后续在 stills 后加自动曝光匹配

## 即梦式专业流程改造（2026-12-15 落地）
参照 `docs/guides/jimeng-ai-drama-canvas-study.md` 对即梦画布 174 节点的拆解，本地已加：

### 1. storyboard schema 新增字段
- `geography`：空间关系/方位/站位（自然语言，写进视频 prompt）
- `wardrobe_lock`：{角色id: 服装锁定描述}，同场同角色服装不漂（同时进 SDXL prompt 与视频 prompt）
- `screen_direction`：画面朝向（左/右看，防越轴）
- `refs`：参考图（沿用场景板路径）

### 2. 结构化视频 prompt（`asset_bible.build_video_prompt`）
分三节拼给 Wan：`【一、场景描述】`（场景/时间/天气/光线/比例/风格 `style.style_desc`）
`【二、空间关系与通用提示词】`（geography + 服饰锁定 + 画面朝向）
`【三、本镜头】`（镜别/机位/运镜/动作）。i2v_gen 的 `i2v_prompt` 已换用它。

### 3. 版本管理 + 审批闭环
- 关键帧生成自动归档：`stills/versions/<sid>_vNN.png`；新版 = 当前 `approvals.json` 版本 +1
- `approvals.json`：{sid: {status: 待检查|已确认|用户否决, version, note, updated}}
- 命令：
  ```
  --stage review                       # 打印审批表 + out/review-sheet.png（带 OK/PENDING/REJECTED 角标）
  --approve s01,s02                    # 确认
  --reject s05 --note "脸崩了"          # 否决（带原因）
  ```
- **i2v 阶段默认只跑「已确认」镜头**；未确认会跳过并提示。紧急时加 `--allow-unapproved` 或 `--force`。
- 审批过期自动失效：重新生成 stills 会把该镜状态重置为「待检查」、版本 +1。

### 4. 参考图控制（2026-12-15 已装并接进 make_keyframes）
- 已下载：
  - `E:\ComfyUI\ComfyUI\models\ipadapter\ip-adapter-plus_sdxl_vit-h.safetensors`（808MB，IP-Adapter Plus SDXL）
  - `E:\ComfyUI\ComfyUI\models\controlnet\controlnet-canny-sdxl-1.0-fp16.safetensors`（2.3GB，SDXL Canny）
  - CLIP Vision 用现成的 `CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors`
- 新增 `make_charrefs.py`：给每个角色生成 `refs/<cid>.png`（全身正面、白底；不要挂建筑 LoRA，否则画出建筑设定图）
  ```powershell
  python tools\make_charrefs.py <项目> [--force]
  ```
- make_keyframes 自动挂 `IPAdapterAdvanced`（ref=首角色 `refs/<cid>.png`，默认 weight_type=`style transfer`，单角色 0.55 / 双角色 0.4；`--no-ipadapter` 关闭、`--ipadapter-weight` 手调）
- 可选 ControlNet：shot 里 `"controlnet": {"image": "refs/layout.png", "strength": 0.7, "type": "canny"}`（已实现 canny 分支，未做 UI）
- 实测：IP-Adapter 后角色长相/画风跨镜头明显更稳（s02/s05 与 ref 一致），但：
  - 用 linear 权重会把参考图的「白底全身」构图带进来 → 改用 `style transfer`；
  - 双人镜只挂一个 ref，另一角色仍会漂；
  - 0.55 特写易出「漫画分格/眼睛怪」→ 特写镜降到 0.4–0.45 更好。
- 角色 LoRA：本地未装 kohya/训练环境，暂用「角色参考图 + IP-Adapter」替代（可按需再训）

### 5. 待补
- 双人镜两张参考图（IPAdapter 只能单图，可考虑 IPAdapterBatch / 区域）
- 多镜头段落生成：本地 Wan 只能单镜，靠多镜 + 剪辑模拟
