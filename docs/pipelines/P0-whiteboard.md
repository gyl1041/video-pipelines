# P0 白板手绘流水线（whiteboard）

**脚本**：`tools/_vendor/make_whiteboard.py`（一键）+ `render_stream_whiteboard.py` / `sd_lineart.py`
**skill**：`~/.openclaw/workspace/skills/whiteboard-video/SKILL.md`

## 用途
纸感手绘白板动画：读文案 → 本地 TTS → SRT → 分镜标注 → 流式笔迹渲染 → 烧字幕混音。全程本地零 API 费用。

## 一条命令
```powershell
D:\APP\python\python.exe tools/_vendor/make_whiteboard.py `
  --script 文案.txt --out projects/whiteboard\<项目> `
  --voice lanyangyang --images 图片目录 [--plan plan.json]
# 交互闸门：--interactive → --approve script|voice|images
```

## 流程
```
文案 → 分镜（4.2 字/秒估时长）
  ↓ TTS（GPT-SoVITS 音色 / Edge-TTS）逐句 → SRT（真实时长，无漂移）
  ↓ 配图策略 → SD 氛围底图（可选）或程序化线稿
  ↓ 区域划分 annotation.json（protectedRegions / startMs）
  ↓ render_stream_whiteboard：ink→color 流式笔迹 + 区域遮罩揭示
  ↓ ffmpeg 裁切/合并/烧字幕/混音
final.mp4
```

## 模型与参数
| 环节 | 模型 | 参数 |
|---|---|---|
| 配音 | GPT-SoVITS（jingjing/lanyangyang/yulaoshi/jepard）或 Edge-TTS | speed 0.85~1.0；逐句合成 |
| 底图 | SD1.5 `gufeng`（niji-v5 古风，最小最干净） | 896×504 · steps 26 · cfg 7.0；PIL 纸色 tint（最低 0.70）+ 纸纹 + 画框 |
| 思路 | 结构图/卦象/文字一律**程序化绘制**（SD 画不准） | — |
| 渲染 | Python + PIL 逐帧 | 1600×900 |
| 字幕 | libass | FontSize 18 · MarginV 40 · Outline 2 · 一句一行 |
| QC | 默认开（`--no-qc` 关） | 张数/尺寸/空白墨迹/40px 边距/时长对账 + qc-sheet.png |

## 产物
```
projects/whiteboard\<项目>\
  script\  audio\  srt\  images\  frames\  plan.json  annotation.json  qc-sheet.png  final.mp4  _tmp\
```

## 已知 bug（重装 skill 必查）
- `render_stream_whiteboard.py` 约第 405 行曾多传一个 `None` 给 `_lay_ink` → 多区域必崩，已修
- `PIL ImageDraw.arc` 用**角度**不是弧度
- 扁平动画卦象：两段矩形拼合留 1~2px 缝会被看成阴爻 → gap < 1px 时画单条
