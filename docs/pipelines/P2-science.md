# P2 科普流水线（SD 出图 + Remotion 叠加）

**脚本**：`tools/sd_gen.py` → `make_video.py` → `qc.py`
**skill**：`~/.claude/skills/video-science/SKILL.md`

## 用途
原理讲解、自然/历史/技术科普。**一句一画**，关键概念要"演"出来。

## 流程
```
文案
  ↓ 分镜：每幕 narration + visual(Prompt) + 可选 overlay
video.json（每个 scene 带回 style / seed / negative）
  ↓ sd_gen.py：按风格分组批量出图 → <项目>\stills\
  ↓ make_video.py：Remotion image 场景 + overlay 动效层 + 烧字幕
  ↓ qc.py：抽帧质检（黑屏/空白/时长）
final.mp4
```
```powershell
# 1) 出图（SD1.5 引擎；--engine sdxl 可切写实底模）
D:\APP\python\python.exe tools/sd_gen.py `
  projects/<项目>\video.json --engine sd15
# 2) 合成
D:\APP\python\python.exe tools/make_video.py `
  projects/<项目>\video.json
# 3) 质检
D:\APP\python\python.exe tools/qc.py `
  projects/<项目>\out\final.mp4
```

## 模型与参数
| 环节 | 模型 | 参数 |
|---|---|---|
| 出图（默认） | SD1.5：黑暗寿司 2.5D v4.0 / 麦橘写实 v7 / 古风系列 | **896×504 · steps 28 · cfg 6.5 · DPM++ 2M Karras** |
| 出图（`--engine sdxl`） | Juggernaut XL v9 | **1216×704 · steps 40 · cfg 5.0 · dpmpp_2m+karras · hires 1.5× denoise 0.45** |
| 负向词 | 通用 | `text, words, letters, watermark, signature, seal, logo, frame, border, blurry, lowres, extra limbs, deformed, bad anatomy`（SDXL 另加 lineart/cel/anime/grain/noise） |
| 配音 | GPT-SoVITS jingjing 或 Edge-TTS | 逐句 |
| 字幕/渲染 | libass + Remotion | FontSize 18 · 30 fps |

详见 [../models/MODELS.md](../models/MODELS.md) §1 §5 §6。

## 画面分工（关键）
- SD 只负责**背景/氛围/主体**
- **数字/百分比/排名/流程/术语/表格** 必须 Remotion 叠加（SD 画不准字）
- 同系列锁定 `style` + 模型 + 负向词，防风格漂移

## 红线
- 连续两幕纯文字 = 失败
- SD 出图带文字水印 → 直接重出，不要后期擦
- 手部/文字特写不要当视觉中心
