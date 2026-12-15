# P5 · 动漫短剧流水线（本地 8G 版）

> 2026-12-15 落地。目标：本地（RTX 4060 8G）生产国漫风短剧，零 API 费。
> 与 DSW 版设计一致（见仓库 docs/guides/drama-anime-upgrade.md），按 8G 现实裁剪：
> - 视频：**Wan2.1 I2V-14B 480p fp8 + lightx2v 4步**（沿用当前版本，不跑 Wan2.2 A14B）
> - 关键帧：animagine-xl-4.0（SDXL 动漫）+ 场景板裁切 img2img
> - 口型：**跳过**（LatentSync 1.5 用 insightface 检测人脸，二次元脸检测不到 → `style.lipsync=false`）
> - 无角色 LoRA / IP-Adapter Plus：靠 固定 seed + wardrobe 写死 + 场景板 img2img（一致性有限，见"已知限制"）

## 目录
```
E:\AI\pipelines\autovideo\tools\
  asset_bible.py      bible 校验 + prompt 拼装
  scene_plates.py     广角场景图 1 张 → 裁切 wide/A/B/OTS
  make_keyframes.py   场景板 img2img + 角色 prompt → stills/shot-XX.png
  drama_tts.py        逐句对白 TTS + timeline.json + cues.json + cue-XX.wav
  drama_anime.py      编排（bible→plates→tts→stills→i2v→lipsync→edit→qc）
  drama_edit.py       trim 首尾 / 拼接 / 字幕 / 调色 / 音轨 → out/final.mp4
  drama_qc.py         量化 QC → out/qc-report.md
  （i2v_gen.py / lipsync.py / camera_moves.py 等沿用现有）

E:\AI\projects\shortdrama\drama_pilot\   示例项目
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
# 单阶段：--stage bible|plates|tts|stills|i2v|lipsync|edit|qc
# 只跑某几镜：--only 2,3 --force
```

## 新建一集
1. 复制 `drama_pilot` 目录改名为新项目
2. 改 `bible/style.json`（模型/尺寸/denoise）、`characters.json`（角色卡+固定服装+voice）、`scenes.json`（场景+道具+光）
3. 写 `storyboard.json`（6 镜模板：全景建立→中景对话→正反打 A→正反打 B→特写→拉远）
   字段：`id/scene/chars/shot_size/angle/camera_move/duration/action/dialogue/narration/transition/mode(i2v|dynamic_comic)/crop(wide|A|B|OTS)/first_prompt/refs`
4. `--stage bible` 校验 → `--stage all`

## 关键修复（踩坑记录）
- **`HostBuffer.read_file_slice failed` / Windows error 1450**：ComfyUI 新版 aimdo 的 pinned memory + fast-disk 在 32G 机器上读 Wan 14B 权重失败。
  修法：ComfyUI 启动加 `--disable-pinned-memory --disable-fast-disk`（已写进 `i2v_gen.py` 的 `ensure_server`）。
- **静帧 ComfyUI 与 i2v ComfyUI**：SDXL 用普通启动（aimdo 开）没问题；i2v 必须用上面两个 flag。i2v_gen 会自己起停 ComfyUI。
- **LatentSync on 动漫脸**：insightface buffalo_l 检测不到二次元脸 → `Face not detected`；漫剧风默认 `lipsync=false` 跳过。
- **img2img denoise**：0.55 放不进人物；0.70 能出人物但场景会挪位；没有角色 LoRA 时两者不可兼得。建议：有角色镜 0.65–0.72，空镜 0.45。
- **i2v 实测耗时**：61 帧 ≈ 3.5–4 min；77 帧 ≈ 4.3 min（8G laptop，wan21 4步）。

## 已知限制 / 下一步
- **角色一致性弱**：本地没训角色 LoRA（kohya 未装），靠固定 seed+wardrobe。要提升：DSW 训 LoRA 后把 `.safetensors` 放 `E:\sd-webui-aki-v4.10\models\Lora\动漫\`，在 `characters.json` 填 `lora` + `lora_weight`
- **场景一致性**：靠同一张场景板裁切 + img2img；空镜用低 denoise（0.4–0.45）可几乎不漂；有角色镜 denoise 高会挪位
- **口型**：本地跳过；要口型需 DSW LatentSync 1.6 或实拍脸
- **无 IP-Adapter Plus / ControlNet**：可后续下载补上（SDXL 版），能明显改善"人物放进场景"
- **8G 渲染时间**：6 镜 26s 成片 ≈ 15–20 分钟（4 个 i2v 镜 × 4min + 2 个静帧镜秒出）
