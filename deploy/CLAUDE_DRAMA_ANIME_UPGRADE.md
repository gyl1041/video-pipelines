# 任务书：DSW 升级到 P5 · 动漫短剧流水线（drama_anime）

你是 DSW 上的执行代理。先 `git pull`，然后按本任务书把现有 `video-pipelines` 增量升级。**先读设计文档**（为什么这么做都在里面）：
- `docs/guides/drama-anime-upgrade.md` ← **主文档，逐条照做**
- `docs/guides/storyboard-bible.md`
- `docs/guides/camera-and-consistency.md`

硬性约束：
- **增量改造**：默认 P4 旧流程保持不变，新流程用 `--mode drama_anime` / `--stage xxx` 启用
- 不删已有脚本/阶段；不编造模型 repo/文件名（先验证能下再写进配置）
- 24G 显存：SD / Wan / LatentSync 串行，不并发；Wan 用 `--lowvram`
- 每完成一个任务写 `PROGRESS.md`（改了什么文件、命令、验证结果、耗时、显存峰值、问题）
- 每步自测通过再进入下一步

---

## T0 · 现状审计（先做，输出到 PROGRESS.md）
1. `git pull`；`git status`
2. 列出：`deploy/avconf.py`、`app/tools/short_drama.py` 的阶段列表、i2v 当前引擎（是 wan21 / wan22_5b / 还是已接 **Wan2.2 A14B**？）
3. 清点现有模型（`AV_MODELS`、ComfyUI `models/`、`LAT_ROOT`）：SDXL 底模是否动漫、是否有 IP-Adapter/ControlNet、Wan2.2 A14B 权重与 lightx2v 4step LoRA 是否齐、LatentSync 是 1.5 还是 1.6
4. 记录 GPU 型号/显存、ffmpeg、Python、磁盘余量

## T1 · 配置（`deploy/avconf.py` + `.env`）
按 `drama-anime-upgrade.md` §13 增加配置项：`PIPELINE_MODE / SD_CKPT / SD_STYLE_LORA / WAN_ENGINE / WAN_STEPS / WAN_CFG / WAN_CANDIDATES / NARRATION_MAX`。
- 默认值保证旧流程不受影响；`WAN_ENGINE=wan22_a14b` 作为新流程默认，缺失时自动降级 5B 并在日志写 `[warn] fallback wan22_5b`
- 验证：`python deploy/avconf.py` 打印无错

## T2 · 资产层（新增 `app/tools/asset_bible.py`）
- 校验 `bible/{style,characters,scenes}.json` schema（字段见主文档 §3）；镜头引用的 `chars[]` / `scene` 必须在 bible 中存在，否则 `SystemExit`
- 提供 `build_prompt(shot, bible)`：拼 `style + 角色(trigger+wardrobe) + 场景(props/light) + shot.first_prompt`，负向用 `style.negative`
- 验收：用内置样例 bible + 6 镜 storyboard 跑通 `--check`

## T3 · 模型补齐（缺什么下什么）
按主文档 §2/§4 清单，缺失项用 `modelscope download`（或 hf-mirror）补齐并记录 repo id：
- SDXL 动漫底模（Illustrious-XL / NoobAI-XL / Animagine XL 4.0 任一可用）+ 1 个国漫风格 LoRA
- IP-Adapter Plus SDXL + CLIP-ViT-H；ControlNet SDXL depth / openpose
- Wan2.2 A14B fp8_e4m3fn（high/low noise 双专家 + vae + umt5_xxl）+ lightx2v 4step LoRA（若已有则复用）
- LatentSync **1.6**：`stage2_512.yaml` + `latentsync_unet_1.6.pt`，`LAT_RESOLUTION=512`（已在则确认）
- 下载后逐个校验可加载/大小；清理分片 zip

## T4 · 场景板（新增 `app/tools/scene_plates.py`）
- 每个场景：1 张广角图 `scenes/<id>/plates/wide.png`（2560×1080 或 1920×1080）
- 由 wide 自动裁切生成 `A.png`（左 1/3）、`B.png`（右 1/3）、`OTS.png`（过肩：右/左侧 + 前景虚化可后处理）
- 记录 `plates.json`：每个机位的 crop 坐标 + 源图 sha1（供审计）
- 验收：同一场景 4 张并排看陈设/光向一致

## T5 · 角色 LoRA（新增 `app/tools/train_lora.sh`）
- 输入 `characters/<id>/refs/`（20–40 张，由动漫底模批量出三视图/表情）
- kohya sd-scripts SDXL：1024 / dim32 / alpha16 / lr1e-4 / 15 epochs / bs1 / grad ckpt / bf16，captions 带 trigger
- 产出 `characters/<id>/lora/<trigger>_v1.safetensors`
- 训完用 5 个固定 prompt 出 `characters/<id>/eval/` 拼图；验收 ≥4/5 一致
- 24G 跑不动就降 dim16 / 1024→768 并记录

## T6 · 关键帧（改 `app/tools/sd_gen.py` 或新增 `make_keyframes.py`，保留旧入口）
- 新参数：`--bible`、`--lora path:weight`、`--ref plate`（IP-Adapter Plus 0.6–0.8）、`--control depth|openpose <图>`、`--neg`、多角色区域 prompt（Attention Couple）
- 流程：按 storyboard 每镜生成 `shots/sXX/first.png`（need `last.png` 则一并生成）
- 强制：`refs` 必填（指向 T4 的机位底图）；同场必须同一 `scene_id`
- 输出：每镜 `keyframe_meta.json`（seed/prompt/ref/lora 权重）供复现
- 验收：6 镜拼图并排 + CLIP 同场 ≥0.75

## T7 · I2V（改 `app/tools/i2v_gen.py`，新增 `wan22_a14b` 引擎）
- 引擎：Wan2.2 A14B I2V fp8_e4m3fn（high/low noise 双专家）+ lightx2v 4step，cfg 1.0，720p 81 帧，`--lowvram`
- 每镜 `WAN_CANDIDATES=2` → `clip_c1.mp4 / clip_c2.mp4`，并写 `candidates.json`
- 负向：`deformed hands, extra fingers, extra limbs, text, watermark, face distortion, flicker`
- `chain:true` 的镜头：ffmpeg 抽上一镜尾帧 → 本镜 `first.png`（仅同机位连续动作）
- **`mode=i2v` 的有脸镜头禁用 zoompan**；`mode=dynamic_comic` 的镜跳过 i2v
- 自动降级：显存不足/失败 → 5B TI2V，日志 `[warn] fallback wan22_5b`
- 验收：6 镜出片，无花屏；记录单镜耗时

## T8 · 对白（改 `app/tools/tts_multi.py`）
- 角色→音色读 `characters.json.voice`；**逐句**合成 → `audio/sXX.wav` + `audio/timeline.json`（speaker/text/start/end/字数）
- 旁白单轨；把总时长写回 `storyboard.json` 的 `duration`；先跑 T8 再跑 T6（音画时长一致）
- 验收：`timeline.json` 时间连续、无重叠；旁白占比 ≤20%

## T9 · 口型 / 动态漫
- `lipsync.py`：LatentSync 1.6 512；只处理 `shot_size ∈ [中近,近,特]` 且正面脸的镜头；其余跳过并写 qc 记录；偏移 ≤100ms
- 新增 `app/tools/dynamic_comic.py`（`mode=dynamic_comic`）：`first.png` + 台词音频 → 分层 2.5D 轻推拉（可选）+ LivePortrait/LatentSync 驱动嘴眼 → `clip_dc.mp4`
- 验收：至少 1 个动态漫镜可出片

## T10 · 剪辑（改 `render`/新增 `edit.py`）
- 每段 clip 先 trim 首 2–4 帧、尾 3–8 帧（Wan 首帧停滞/尾帧漂移）
- 按 `timeline.json` 时长拼接；同场硬切；跨场可 0.2–0.4s 叠化；支持声桥（下镜台词提前 0.3–0.5s）
- 统一：1920×1080、25fps、yuv420p、h264 crf16、aac 192k；统一 LUT/颗粒
- 字幕单行、逐句、对齐 timeline；音效/环境声铺底 + 对白 -12 LUFS + 音乐 ducking
- 输出 `out/final.mp4`
- 验收：6 镜无闪烁/无跳帧/字幕不遮脸

## T11 · QC（改 `app/tools/qc.py`）
新增输出到 `out/qc-report.md`：
- 人脸 embedding 跨镜余弦（insightface）≥0.55
- 同场相邻镜 CLIP ≥0.75
- 相邻镜 YAVG 差 ≤10（`ffmpeg -vf signalstats,metadata=print`）
- 口型偏移 ≤100ms；旁白占比 ≤20%
- 每镜缩略图路径清单（人工抽查手部/水印）
- 总时长/分辨率/帧率/文件大小

## T12 · Pilot（30s / 6 镜）
写 `projects/shortdrama/drama_pilot/`（或 DSW 项目约定目录）：
- 1 角色（如"林寒"）+ 1 场景（土屋客厅），bible 三件套
- 6 镜：1 全景建立 5s（无台词）→ 2 中景对话 4s → 3 正反打 A 4s → 4 正反打 B 4s → 5 特写 4s（情绪）→ 6 拉远/背影 5s（旁白 ≤15 字）
- 2/3/4/5 走 lipsync 或 dynamic_comic；1/6 走 Wan i2v
- 一条命令跑通：`./deploy/run_episode.sh <storyboard.json> --mode drama_anime --stage all`
- 交付：`out/final.mp4` + `out/qc-report.md` + `PROGRESS.md`

---

## 汇报格式（最后给我）
1. 改动文件清单（新增/修改/未动）
2. 模型清单（repo id + 大小 + 实测能否加载）
3. 每阶段耗时 + 显存峰值 + 单镜 i2v 耗时
4. Q 检表（逐项 pass/fail + 数值）
5. 遗留问题 / 下一步建议（例如：手部崩、场景 CLIP 低、口型偏移大）

遇阻先查日志/文档，至少尝试 3 种办法再汇报。
