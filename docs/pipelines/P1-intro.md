# P1 内容介绍流水线（动态 PPT）

**脚本**：`tools/make_video.py`
**skill**：`~/.claude/skills/video-intro/SKILL.md` · `E:\AI\pipelines\autovideo\docs\pipelines.md` §1

## 用途
产品介绍、方案汇报、课程讲解、概念说明。视觉 = 排版 + 图表 + 动效，**不出图**。

## 流程
```
文案/大纲
  ↓ LLM 分镜：标题 → 问题 → 3~4 要点 → 数据 → 结论
video.json（scenes: ftitle / fbars / flow / chart / compare / quote / outro）
  ↓ make_video.py：TTS 逐幕 → 帧数对齐 → Remotion 渲染 → ffmpeg 烧字幕
out/final.mp4
```
```powershell
D:\APP\python\python.exe tools/make_video.py `
  projects/<项目>\video.json
```

## 模型与参数
| 环节 | 用什么 | 参数 |
|---|---|---|
| 出图 | **无** | — |
| 配音 | GPT-SoVITS（默认 `jingjing`）或 Edge-TTS | speed 1.0；逐句合成保证字幕对齐 |
| 渲染 | Remotion 场景库 A/B | 30 fps，底部安全区 200px |
| 字幕 | libass | FontSize 18 · MarginV 40 · Outline 2 · 一句一行 ≤16 字 |

详见 [../models/MODELS.md](../models/MODELS.md) §5 §6。

## 产物
```
projects/<项目>\
  video.json  audio\  srt\  out\audio\cue-XX.wav  out\cues.json  out\props.json
  out\raw.mp4  out\subtitle.srt  out\final.mp4  _tmp\
```

## 红线
- 时长 1~3 分钟最舒服；每幕文字 ≤ 4 行
- 字幕与配音必须同源（同一 cues.json），否则必飘
- 纯文字连续两幕 → 观众流失，插一个图表/流程场景
