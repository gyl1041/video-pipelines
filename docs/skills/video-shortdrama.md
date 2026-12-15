---
name: video-shortdrama
description: 短视频/短剧唯一流水线（P6 jimeng_pro · 9:16 专业竖屏 · 音频先行）。当用户说"做短视频/做短剧/拍个短剧/竖屏短视频/古风短剧/剧情短视频/一键成片"时使用。旧 P4 横屏 shots.json 流程已删除，绝不回退。必须交互确认：剧本/设定→角色音色→hero shot→全量；产出 local 路径并过 pro_qc。
---

# 短视频流水线（P6 · jimeng_pro · 唯一入口）

> **做短视频只用这条流水线。** 旧的 P4 横屏 `short_drama` / `shots.json` / `series.json` 流程与 P5 独立入口已删除，
> `app/tools/short_drama.py` 默认且只运行 P6 `jimeng_pro`；不要再用 `make_video.py` 做短剧/短视频（那是 P1–P3 科普/介绍/小说推文）。
>
> 参考：`docs/pipelines/P6-jimeng-pro.md`、`docs/guides/pro-short-video-pipeline.md`
> 代码根：`/mnt/workspace/av`（产物 `AV_DATA` 默认 `/mnt/workspace/data`）
> Python：优先 `/mnt/workspace/venvs/av/bin/python`，未指定时用 `.venv/bin/python` 或 `python3`
> 工具路径：以下命令从仓库根执行用 `app/tools/...`；若当前目录是 `AUTOVIDEO_ROOT` 则用 `tools/...`

## 一句话流程

**script.json + bible → `pro_script --compile --strict` → 音频先行（TTS/0.25s 节拍重定时/古风混音 -14 LUFS）→ 竖屏 plates → 关键帧 720×1280 → i2v/动态漫/口型 → edit（9:16 1080×1920@25、转场、retro_film_dark、ASS 字幕、归档）→ pro_qc 16 项。**

固定规格与红线：
- 画布：成片 **1080×1920 @25fps（9:16）**；关键帧/i2v **720×1280**；plates 竖屏裁切 608×1080。
- 台词 **≤15 字/句**；旁白/内心独白 **≤20%**；镜头 **6–12 镜**；目标 **90s**（容差 8%）；节拍网格 **0.25s**。
- 合法转场：`cut / match_action / dissolve / fade / black / fade_black / candle_flash / flash / wind`（≥3 种）。
- 调色：`retro_film_dark`（东方古典、冷色暗调、暗金高光）。
- 字幕：ASS `Default` 底部居中大字 + `Inner` 左侧淡金小字；**无底框**；单行 ≤16 字，按标点切分。
- 音频：古风程序化 SFX/BGM/环境床，人声闪避，成片 **-14 LUFS**。
- 归档：`out/archive/NN_<档案名>.mp4` + `index.json`，并写 `out/edit_report.json`。
- 成片只给本地路径，不通过聊天工具外发。

## 🔒 强制确认流程（逐关停下等用户，不得跳步）

1. **关 1 · 剧本/设定**：初始化或读取 `project.json` / `script.json` / `bible/{style,characters,scenes}.json`，向用户展示片名、每集梗概、角色表、场景表、每镜台词/时长/转场/归档名，**用户确认后**才编译。
2. **关 2 · 音色/角色**：列出每个角色的音色（TTS 引擎/voice/语速/情绪）与参考图/服装约束，**用户确认后**才跑批量 TTS。
3. **关 3 · hero shot**：先跑 plates 与该镜关键帧（只出 1 镜代表镜头），用户确认画质/人物/背景/构图后才全量出图。
4. **关 4 · 全量**：hero shot 通过后才跑音频→全镜出图→i2v/dc→口型→edit→QC；任何一关用户说改，只改对应变量再问，不自行放行。

> 量产/扩集前必须样片验收经用户确认；模板内置 `gufeng_zhaidou` 仅演示，正式生产前替换为项目自己的剧本/音色/角色。

## 步骤 0 · 初始化工程

```bash
PY=/mnt/workspace/venvs/av/bin/python
cd /mnt/workspace/av

# 新建一集（模板 init；内部生成 project.json / script.json / bible/）
$PY app/tools/pro_template.py init /data/projects/shortdrama/<剧>/ep01_pilot \
    --template gufeng_zhaidou --episode 1 --title <片名>
# 列出模板
$PY app/tools/pro_template.py list
```

已有项目直接使用 `<ep_dir>/{project.json,script.json,bible/}`，不要读旧 `shots.json`/`series.json`。

## 步骤 1 · 编译分镜（硬校验，不过不许出片）

```bash
$PY app/tools/pro_script.py <ep_dir> --compile --strict
# 若 script.json 不在默认位置： --script <path/to/script.json>
```

`--strict` 会拒绝：台词 >15 字、speaker/场景/角色引用缺失、转场非法、镜头数不在 6–12、旁白超限等。
编译产物：`storyboard.json`（每镜 first/i2v/negative prompt、refs、音效、能量、转场、归档名）。

## 步骤 2 · 音频先行（确认音色后）

```bash
$PY app/tools/pro_audio.py <ep_dir>/storyboard.json
```

- TTS 逐句 → 0.25s 节拍重定时 + 90s 分配 → `pro_script --from-audio` 反向分镜写 `audio_sync` → 古风 SFX/BGM/环境床 + 闪避 + -14 LUFS + 48k 立体声。
- 产物：`audio/{sXX.wav,timeline.json,beats.json,sfx_plan.json,master_preview.wav,audio_report.json}`。
- 只重排/复用：`--retime-only`；复用已有 TTS：`--no-tts`；只重定时不混音：`--no-mix`。
- 检查 `audio_report.json`、`beats.json`，旁白占比 >20% 会直接中止。

## 步骤 3 · 场景板（plates）

```bash
$PY app/tools/scene_plates.py <ep_dir>/storyboard.json
# 只裁某些场景： --only <scene_id>；强制重出大图： --force
```

横版 1920×1080 广角底图 → 竖屏 A/B/OTS 各 608×1080 裁切；缓存 `crop_aspect`，画幅变化离线重裁。

## 步骤 4 · 关键帧（先 1 镜 hero shot）

```bash
$PY app/tools/make_keyframes.py <ep_dir>/storyboard.json --only 1
# 用户确认 hero shot 后才全量：
$PY app/tools/make_keyframes.py <ep_dir>/storyboard.json
```

输出 `shots/<sid>/first.png`（720×1280）；已有尺寸不符会自动重出。

## 步骤 5 · 动态视频 / 动态漫 / 口型

```bash
$PY app/tools/drama_i2v.py <ep_dir>/storyboard.json --only 1   # 先试 1 镜
$PY app/tools/drama_i2v.py <ep_dir>/storyboard.json            # 确认后全量（Wan2.2 A14B 720×1280）
$PY app/tools/dynamic_comic.py <ep_dir>/storyboard.json        # mode=dynamic_comic 的镜头
$PY app/tools/lipsync.py <ep_dir>/storyboard.json --mode drama_anime
```

- 口型：画外音/内心独白/旁白自动跳过；不要改成整脸粘贴。
- 24G+ 可连跑；8G 按既有规则逐镜重置服务；用完清理 ComfyUI/TTS/vLLM 进程释放显存。

## 步骤 6 · 剪辑 + 字幕 + 调色 + 混音 + 归档

```bash
$PY app/tools/edit.py <ep_dir>/storyboard.json
```

产物：`out/final.mp4`、`out/subtitle.ass`、`out/archive/NN_<名>.mp4` + `out/archive/index.json`、`out/edit_report.json`。
成片 9:16 1080×1920@25fps、h264/yuv420p、`retro_film_dark`、ASS 字幕无底框、pro 混音、卡点转场。

## 步骤 7 · 专项验收 QC（不过不交付）

```bash
$PY app/tools/pro_qc.py <ep_dir>/storyboard.json
$PY app/tools/pro_qc.py <ep_dir>/storyboard.json --strict   # FAIL 退出码 1
$PY app/tools/pro_qc.py <ep_dir>/storyboard.json --no-base  # 只跑 P6 专项
```

看 `out/pro_qc_report.md` / `.json`；16 项包括画布/规格/时长/台词/提示词/镜数/转场/调色/旁白/卡点/响度/音频/字幕/归档/闪烁稳定性（MAD 中位 ≤26、p95 ≤62）。全部 PASS 才交付。

## 一条龙 / 断点续跑（仅确认后使用）

```bash
# 阶段：script -> audio -> plates -> stills -> i2v -> dc -> lipsync -> edit -> qc
$PY app/tools/short_drama.py <ep_dir>/storyboard.json --stage all
$PY app/tools/short_drama.py <ep_dir>/storyboard.json --from edit
$PY app/tools/short_drama.py <ep_dir> --stage stills --only 1,3 --force
```

- `short_drama.py` 只接受 ep 目录 / `script.json` / `storyboard.json`，旧 `shots.json` 会直接报错退出；
  不再存在旧 P4/P5 模式分支。`PIPELINE_MODE` 旧值会被忽略并固定使用 `jimeng_pro`。
- 别名：`--stage tts` = `audio`，`--stage render` = `edit`，`--stage sfx` = `audio`。

## 扩集 / 批量（样片验收后）

```bash
$PY app/tools/pro_template.py batch <pilot_dir> /data/projects/shortdrama/<剧>/series \
    --episodes 10 --start 2
```

批量前必须逐集复核剧本/设定/音色，且经用户确认；不要未经确认扩到 10 集。

## 产物结构

```
<ep>/
  project.json / script.json / storyboard.json
  bible/{style,characters,scenes}.json
  audio/{sXX.wav,timeline.json,beats.json,sfx_plan.json,master_preview.wav,audio_report.json}
  scenes/<sid>/plates/{wide,A,B,ots}.png
  shots/<sid>/{first.png,clip_*.mp4}
  out/
    final.mp4
    subtitle.ass
    edit_report.json
    archive/NN_<档案名>.mp4 + index.json
    pro_qc_report.md / pro_qc_report.json
```

## 已知限制与纪律

- 古风字体优先 `LXGW WenKai / Noto Serif CJK`，缺失时回落系统文泉驿正黑；古风字幕建议提前装字体。
- 参数全表见 `DSW/PIPELINE_AND_PARAMS.md` 的 P6 章节；模型见 `DSW/MODELS.md`。
- 成本记账/关机可用 `./deploy/run_episode.sh ... --rate <元/小时> --shutdown`（命令按 P6 目标传参）。
- 视频不外发，只给本地路径；交付前抽检字幕、嘴角/胡须/鼻底、闪帧和响度。
- 不要覆盖旧成片/用户成果，除非用户明确确认。
