# P6 · jimeng_pro 专业竖屏短视频流水线

> 2026-12-15 落地。参考方案：`docs/guides/jimeng-ai-drama-canvas-study.md`
> 改造详解与验证记录：`docs/guides/pro-short-video-pipeline.md`
> **唯一短视频流程**：`app/tools/short_drama.py` 默认且只运行 P6 `jimeng_pro`；旧 P4/P5 独立入口已删除，不再接受 `shots.json`。

## 一句话
**音频先行 → 节拍重定时/反向分镜 → 竖屏场景板/关键帧/i2v/口型 → 卡点剪辑+古风调色/字幕/混音+分镜归档 → 16 项专项 QC → 模板批量。**

## 画布与风格
- 9:16 竖屏：成片 `1080x1920 @25fps`；关键帧/i2v `720x1280`。
- 画风：东方古典、冷色暗调、暗金高光（`retro_film_dark`）。
- 台词 ≤15 字/句；旁白/内心独白 ≤20%；单行字幕 ≤16 字。
- 转场：`cut/match_action/dissolve/fade/black/fade_black/candle_flash/flash/wind`。
- 字幕：`Default` 底部居中大字 + `Inner` 左侧小字淡金，无底框。
- 音频：古风程序化 SFX/BGM/环境床，人声闪避，响度 -14 LUFS。
- 归档：`out/archive/NN_<档案名>.mp4` + `index.json`。

## 阶段

| 阶段 | 工具 | 说明 |
|---|---|---|
| `script` | `app/tools/pro_script.py` | `script.json` + bible → `storyboard.json`；`--strict` 硬校验 |
| `audio` | `app/tools/pro_audio.py` | TTS → 0.25s 节拍重定时 → `--from-audio` 反推分镜 → SFX/BGM/环境 + -14 LUFS 混音 |
| `plates` | `app/tools/scene_plates.py` | 1920×1080 广角底图 → 竖屏 A/B/OTS 608×1080 裁切 |
| `stills` | `app/tools/make_keyframes.py` | 720×1280 关键帧 |
| `i2v` | `app/tools/drama_i2v.py` | Wan2.2 A14B 720×1280 |
| `dc` | `app/tools/dynamic_comic.py` | 动态漫镜头（`mode=dynamic_comic`） |
| `lipsync` | `app/tools/lipsync.py` | 口型；画外音/内心独白自动跳过 |
| `edit` | `app/tools/edit.py` | 转场/调色/ASS 字幕/pro 混音/分镜归档/报告 → `out/final.mp4` |
| `qc` | `app/tools/pro_qc.py` | 基础 QC + 16 项 P6 专项验收 → `out/pro_qc_report.md` |

## 快速开始

```bash
PY=/mnt/workspace/venvs/av/bin/python
# 1) 模板样片
$PY app/tools/pro_template.py init /data/projects/shortdrama/<剧>/ep01_pilot \
    --template gufeng_zhaidou --episode 1 --title <片名>
# 2) 审剧本/设定（确认后再量产）
$PY app/tools/pro_script.py /data/projects/shortdrama/<剧>/ep01_pilot --compile --strict
# 3) 音频先行
$PY app/tools/pro_audio.py /data/projects/shortdrama/<剧>/ep01_pilot/storyboard.json
# 4) 先试 hero shot 1 镜，再全量
$PY app/tools/make_keyframes.py <ep>/storyboard.json --only 1
$PY app/tools/scene_plates.py <ep>/storyboard.json
$PY app/tools/make_keyframes.py <ep>/storyboard.json
# 5) 视频/口型
$PY app/tools/drama_i2v.py <ep>/storyboard.json --only 1
$PY app/tools/drama_i2v.py <ep>/storyboard.json
$PY app/tools/lipsync.py <ep>/storyboard.json --mode drama_anime
# 6) 剪辑 + QC
$PY app/tools/edit.py <ep>/storyboard.json
$PY app/tools/pro_qc.py <ep>/storyboard.json
```

一条龙/续跑（确认后使用）：

```bash
$PY app/tools/short_drama.py <ep>/storyboard.json --mode jimeng_pro --stage all
$PY app/tools/short_drama.py <ep>/storyboard.json --mode jimeng_pro --from edit
$PY app/tools/short_drama.py <ep> --mode jimeng_pro --stage stills --only 1,3
```

样片验收通过后再扩集（每集仍需用户确认剧本/音色）：

```bash
$PY app/tools/pro_template.py batch <pilot_dir> /data/projects/shortdrama/<剧>/series \
    --episodes 10 --start 2
```

## 产物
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
    archive/NN_<档案名>.mp4
    archive/index.json
    pro_qc_report.md / pro_qc_report.json
```

## 验收底线（pro_qc）
- 9:16 1080×1920@25fps、成片 h264/yuv420p、时长对齐；
- 台词 ≤15 字、旁白 ≤20%、镜头 6–12、目标 90s；
- 转场合法且 ≥3 种、调色生效、卡点在拍点；
- 响度 -14±2 LUFS、pro_audio 混音 + 事件音；
- ASS PlayRes 正确/无底框/底部台词/侧边内心/单行 ≤16；
- 归档 NN_ 命名与 index 完整；
- 逐镜稳定性：MAD 中位数 ≤26、p95 ≤62。

## 已知限制
- 本轮验证用合成素材跑通剪辑/音频/QC，真实 SDXL/Wan/LatentSync 端到端需在 GPU 主机抽样确认。
- 古风字体优先 LXGW WenKai / Noto Serif CJK；缺失时回落文泉驿正黑。
- 模板脚本为演示，不可未经用户确认直接用于正式生产；未覆盖/删除旧 ep01。
