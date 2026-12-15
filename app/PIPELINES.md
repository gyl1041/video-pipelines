# AutoVideo 四套流水线方案（v2 · 历史文档）

> ⚠️ 旧 P4/P5 短剧入口已删除，短视频/短剧只用 P6 `jimeng_pro`（`docs/pipelines/P6-jimeng-pro.md`）。本文 P1–P3 仍可参考，P4 段落仅作历史记录。

> 引擎共用：Remotion（逐帧渲染）+ 本地 TTS（Edge / IndexTTS / GPT-SoVITS）+ ffmpeg（合成/烧字幕）+ ComfyUI（出图 / i2v / 超分）+ MuseTalk（口型）
> 差别只在**编排层**：画面从哪来、每幕怎么切、状态记什么。

---

## 0. 公共底座（已存在，直接复用）

| 模块 | 现状 | 说明 |
|---|---|---|
| `tools/make_video.py` | ✅ | video.json → TTS 逐幕 → 帧数对齐 → Remotion 渲染 → 烧字幕 |
| `tools/import_illustrated.py` | ✅ | 导入"每句一图文案+配音"的既有项目 |
| 场景库 A：信息图表 | ✅ | title/bullets/step/chart/compare/code/quote/outro |
| 场景库 B：扁平动效 | ✅ | ftitle/hex/pairs/fbars/flow/foutro（元素级动画） |
| 场景库 C：插画 | ✅ | image + 镜头运动（推/拉/平移） |
| TTS | ✅ | 音色预设 `E:\whiteboard\tools\voice-presets.json`，用完自动 kill |
| 字幕 | ✅ | 白字黑边 / 浅底半透明黑框（`subtitle.box`） |
| 质检 | ⚠️ 部分 | 现有抽帧+视觉模型评审，需固化成 `tools/qc.py` |

**统一产物结构**

```
E:\AutoVideo\projects\<pipeline>\<项目名>\
  video.json          # 编排输入
  out\audio\cue-XX.wav
  out\cues.json       # 逐幕文本+起止时间
  out\props.json      # 喂给 Remotion
  out\raw.mp4
  out\subtitle.srt
  out\final.mp4
```

---

## 1. 内容介绍流水线（Intro / 动态 PPT）

**用途**：产品介绍、方案汇报、课程讲解、概念说明。视觉=排版+图表+动效，**不需要出图**。

| 项 | 设定 |
|---|---|
| 画面来源 | Remotion 场景库 A（+ B 的 flow/fbars） |
| 拆分粒度 | 按"论点"切：标题 → 问题 → 3~4 个要点 → 数据 → 结论 |
| 配音 | 单人（默认 jingjing，可换） |
| 时长 | 1~3 分钟 |
| 成本 | 极低（只产 video.json） |
| 速度 | 30s 视频约 1~2 分钟渲染 |

**输入**：一段文案 / 大纲 / 产品资料。
**AI 产出**：只产 `video.json`。

配置示例（节选）：

```json
{ "pipeline": "intro", "theme": "flat|dark",
  "scenes": [
    { "type": "ftitle", "narration": "...", "title": "...", "subtitle": "..." },
    { "type": "fbars",  "narration": "...", "title": "对比", "data": [...] },
    { "type": "flow",   "narration": "...", "steps": [...] }
  ] }
```

**待补**：`theme` 切换（暗色/扁平）；1~2 个新场景（时间轴 timeline、四宫格 quad）。

---

## 2. 科普流水线（Science / SD 出图为主）

**用途**：原理讲解、自然/历史/技术科普。**每句文案都有对应画面，关键概念要"演"出来**。

> **出图后端（2026-12-10 起可选）**：`tools/sd_gen.py` 支持 `--backend auto|comfy|a1111`（默认 **auto**：ComfyUI 在线就用它，否则回退 A1111）。ComfyUI 后端：
> - **无角色参考**（P2 科普）→ hires 二遍放大 + LoRA + 指定底模；
> - **有角色参考**（P3 推文）→ 自动走 **IP-Adapter FaceID(plusv2) + FaceDetailer 修脸/修手**，跨镜保持同一张脸。
> 与 i2v 共用一套 ComfyUI 服务。需要装 3 个插件 + 模型（见 INSTALL/「ComfyUI 人物一致性」）。

### 核心原则（针对"读 PPT"的病）
1. **一句一画**：每幕至少一张专属画面，禁止连续两幕纯文字。
2. **画面必须与字幕同义**：讲"细胞分裂"就画分裂过程，不能画抽象色块。
3. **关键动作要动**：能用 Remotion 叠加的（数字、箭头、标注、流程）就叠加，形成"图 + 动效标注"。
4. **风格先定后产**：整片统一一个 SD 风格模型 + LoRA，避免风格漂移。

### 编排

```
文案/大纲
  ↓ LLM 分镜（每幕：narration + visual_prompt + overlay 可选）
storyboard.json
  ↓ tools/sd_gen.py 批量出图（按风格分组，减少换模型）public/images/<项目>/scene-XX.png
  ↓ Remotion：image 场景（缓慢运镜）+ 可选 overlay 动效层
final.mp4
```

### storyboard.json

```json
{
  "style": "gufeng|2.5d|lineart|realistic",
  "style_ref": "series/science/<系列>.style.json",   // 可选：系列风格锁定
  "scenes": [
    {
      "narration": "细胞核开始分裂",
      "visual": "section view of a cell, nucleus dividing, flat textbook illustration, no text",
      "overlay": { "type": "labels", "items": [{ "text": "细胞核", "x": 0.62, "y": 0.31 }] }
    }
  ]
}
```

### 混合层（Remotion 参与的条件）
出现以下内容时，图交给 SD 做背景，**数据/文字/流程用 Remotion 叠加**（保证清晰准确）：
- 数字/百分比/排名 → `fbars`/`chart` 叠加层
- 流程/因果 → 箭头 + 编号动画
- 引用/定义/术语 → 文字卡片
- 图表/表格 → 直接用 Remotion 画（SD 画不准）

**待建**：
- `tools/sd_gen.py`（AutoVideo 内版，复用 `E:\whiteboard\sd_lineart.py` 的模型选择/画片装裱）
- 新场景 `imgOverlay`：背景图 + 时间轴标注/箭头/数字浮现
- `series/<系列>.style.json`：模型/LoRA/cfg/负面词/色调，保证系列统一

---

## 2.5 图生视频增强层（i2v，2026-12-10 新增）

> 四套流水线**共用**的可选增强：把已出的静态图变成**真动态片段**（云飘、发丝/衣角摆动、镜头真实推进），替代 Remotion 的 Ken Burns 假运镜。**P1~P3 只给少数英雄镜头（每集 3~6 个）用**，整片全转极慢；**P4 短剧每镜都用**。

### 流程位置

```
文案 → 分镜(video.json) → [TTS 配音] → [sd_gen 出静态图] → [i2v_gen 把标记镜头转动态] → make_video 渲染 → qc
```

在 `video.json` 里给要动的镜头加 `"i2v": true`（可选 `"i2v_prompt"` 写运动描述，不写则用 `visual`）。出图后跑：

```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\i2v_gen.py E:\AutoVideo\projects\science\<名>\video.json --only 2,7,12
```

完成后镜头会多出 `clip` / `clipFrames`，Remotion 的 ImageScene / ShotScene / OverlayScene 自动改用 `<OffthreadVideo>` 播放（镜头片段更短会 `<Loop>` 循环，更长由镜头时长裁掉）。**不改 Remotion 代码也能用**——组件已内置支持。

> 🔴 **转了 i2v 就必须跟着超分**。i2v 只出 832×480，成片是 1920×1080，直接拉就是 2.25 倍 bicubic，整张脸糊一档。跑完 i2v 接着跑 `tools/upscale.py`（Real-ESRGAN 重建边缘），详见 **§2.7**。P4 短剧还要在 i2v 与超分之间插一层 **§2.6 口型同步**。

### 引擎与参数（内置默认）

| 项 | 值 |
|---|---|
| 模型 | **Wan2.1 I2V-14B-480P 普通 fp8**（`fp8_e4m3fn`） |
| 加速 | **lightx2v 4 步蒸馏 LoRA**，steps 4 / cfg 1.0 / shift 8.0 / uni_pc+simple |
| 输出 | 832×480 · 16fps · 帧数按镜头时长取 4n+1，封顶 81 帧(~5s) |
| 速度 | 预热后约 3.8 分钟/镜头 |
| 工作脚本 | `E:\ComfyUI\wan21_i2v.py`；工具封装 `E:\AutoVideo\tools\i2v_gen.py` |

### ⚠️ 硬坑（2026-12-10 花屏事故）

8G 显卡 + comfy-aimdo 环境下**绝对不能用 `_scaled` 权重**（`*_fp8_scaled.safetensors`，aimdo 的 host_buffer 读不了 → 每帧全花屏）。必须普通 `fp8_e4m3fn` 或 GGUF int8/int4。i2v 与 SD / TTS 严格串行（都吃 8G），ComfyUI 加载约占 15.6G 内存；跑完 `i2v_gen.py` 自动关闭。

---

## 2.6 口型同步层（MuseTalk，2026-12-10 新增）

> **只 P4 短剧用**（每镜都是人物对话）。P1/P2/P3 是旁白推文，没有对口型需求。

把 i2v 出来的片段按该镜的配音重新绘制嘴型，让人物真的在"说这句话"。

```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\lipsync.py E:\AutoVideo\projects\shortdrama\<名>\ep01\video.json --only 2,3,4
```

| 项 | 值 |
|---|---|
| 引擎 | MuseTalk v15（`D:\MuseTalk`，自带 venv，独立于主 Python） |
| 贴图分辨率 | **嘴部区域固定 256×256**（这条决定了超分顺序） |
| 输入 | `<ep_dir>/out/audio/cue-NN.wav` + `public/clips/<ep>/scene-NN.mp4` |
| 加工 | 片段按 `音频时长 + 0.25s` 对齐（`--tail` 可调；短了用 `tpad` 末帧停住补，长了直接截）→ 同步 → 剥音轨 → 覆盖原 clip → 回写 `clipFrames` / `lipSynced` |
| 速度 | 预热后约 55 秒/镜 |
| 显存 | **实测 7.7/8.2G**，必须独占总显存——起它之前先杀 ComfyUI |

跳过规则：`sc.lip === false`（空镜/无嘴镜头）、无 `clip`、已 `lipSynced` 且没加 `--force`。

> ⚠️ **clip 比台词短不会失败，但会看出破绽**。`trim_clip()` 用 `tpad=stop_mode=clone` 把末帧**冻住**补齐（日志会出现 `cue-06.wav 1.24s → scene-06.mp4 (0.97s)` 这种），所以不会截断；但补齐那段画面是静止的，说长句时看起来会"卡一下"。想要干净就把该镜的 i2v 重出得更长，或缩短台词。

## 2.7 超分层（Real-ESRGAN，2026-12-10 新增）

> 解决用户反馈的"人物在对口型但嘴巴是模糊的"。根因不在 MuseTalk 参数，而在 **i2v 只有 832×480**。所有 i2v 片段（P1~P4 的 `clip`）都需要它。

```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\upscale.py E:\AutoVideo\projects\shortdrama\<名>\ep01\video.json --only 1,2,3,4,5,6
```

| 项 | 值 |
|---|---|
| 模型 | `RealESRGAN_x4plus.pth`（本机在 `E:\sd-webui-aki-v4.10\models\RealESRGAN`，经 `E:\ComfyUI\ComfyUI\extra_model_paths.yaml` 共享给 ComfyUI，**无需下载**） |
| 工作流 | `UpscaleModelLoader` → `LoadImage` → `ImageUpscaleWithModel` → `ImageScale(lanczos, 1920×1080)` → `SaveImage` |
| 后端 | ComfyUI HTTP API（复用 `short_drama.start_comfy`，aimdo 开） |
| 加工 | 抽帧 → 逐帧批量提交 → 轮询 `/history/<pid>` → 按原顺序重编号 → `libx264 -crf 16 -pix_fmt yuv420p` 覆盖原 clip → 写 `upscaled: true` / `upscaleModel` |
| 速度 | 832×480 一帧约 3.6 秒（8G 卡实测），一个 3.5 秒镜头（104 帧）约 6 分钟 |
| 兼容 | 已超分的镜头默认跳过，`--force` 重跑 |

### 🔴 顺序死规矩

```
i2v_gen  →  lipsync  →  upscale  →  render
```

**绝不能反**：MuseTalk 的嘴部贴图固定 256×256。先超分到 1080p 再贴嘴，等于把 256 的模糊重新盖回清晰的画面上，超分白做。

> 超分只恢复细节和锐度，**救不回结构错误**。手指融合、歪脸的镜头还是得重出。

---

## 3. 小说推文流水线（Novel / 剧情 + 角色一致性）

**用途**：连载小说推文，每集一个视频，**角色、配音、画风跨集保持一致**。

### 编排

```
本集文本
  ↓ ① 分镜：切 beat → shot（人物/动作/情绪/景别/台词）
  ↓ ② 读 series.json（上一集资产库）
  ↓ ③ 角色一致性出图：SD + LoRA/IP-Adapter + 固定 seed 区间
  ↓ ④ 多角色配音：旁白 + 每个角色独立音色
  ↓ ⑤ Remotion 合成：镜头运动 + 对话字幕 + 关键文字/数据叠加
  ↓ ⑥ 回写 series.json（本集用了什么模型/LoRA/参数/seed/新角色）
final.mp4
```

### 状态文件（关键：跨集一致性）

`projects/novel/<系列名>/series.json`

```json
{
  "series": "长夜将至",
  "style": {
    "base_model": "Juggernaut-XL-v9（写实底模）+ IP-Adapter FaceID",
    "lora": [{ "name": "guofeng_ink", "weight": 0.7 }],
    "sampler": "DPM++ 2M Karras", "steps": 28, "cfg": 6.5,
    "negative": "text, watermark, extra fingers, ...",
    "palette": "低饱和青灰 + 暖黄烛光",
    "resolution": "1920x1080"
  },
  "characters": {
    "林昭": {
      "appearance": "20岁男, 短发, 左眉疤, 深蓝长衫",
      "prompt_tag": "linzhao_v1",
      "seed": 183422,
      "ref_images": ["ref/linzhao-front.png", "ref/linzhao-side.png"],
      "lora": "linzhao_lora_v1:0.85",
      "voice": "jepard",
      "voice_params": { "speed": 1.0, "emotion": "calm" }
    },
    "苏晚": { "...": "..." }
  },
  "narrator_voice": "jingjing",
  "episodes": [
    { "ep": 1, "title": "雨夜来客", "duration": 168, "final": "ep01/final.mp4",
      "shots": 24, "assets_hash": "sha1:...", "created": "2026-12-08" }
  ]
}
```

### 规则
- **新一集**先读 `series.json`：模型/LoRA/负面词/角色 seed/音色全部沿用，只写新增内容。
- 出现**新角色**：先出三视图 ref → 定 seed + LoRA → 写入 characters，之后固定。
- 出现**数据/表格/文字**：交给 Remotion 叠加层（同科普流水线）。
- 每集结束**必须回写** series.json（episodes + 任何参数变更），否则下一集无法复现。

**待建**：
- `tools/novel_plan.py`：LLM 分镜（输出 shots.json：speaker/action/prompt/景别/时长权重）
- `tools/sd_char.py`：角色一致性出图（ref + IP-Adapter 或 LoRA，按角色分组）
- `tools/tts_multi.py`：多角色 TTS（按 speaker 分轨 + 拼接时间轴）
- 场景 `shot`：图片 + 运镜 + 角色对话字幕（底部双行，标 speaker）
- `series.json` 读写与版本校验

---

## 3B 短剧短视频流水线（P4 · 全动态 · ~1 分钟 · 2026-12-10 新建）

**用途**：类红果短剧的一分钟剧情短视频。**每一镜都是图生视频**，角色对话带语气，情节紧凑。

### 与 P3 的差别
- 画面：P4 **每镜都 i2v**（整片由动态片段拼接），P3 是静态图 + 少量英雄镜头 i2v。
- 节奏：P4 每镜 2~5 秒、gap 180ms、13~18 镜 ≈ 1 分钟；P3 5~10 分钟/集。
- 配音：P4 角色对话为主、**带语气（IndexTTS 优先）**；P3 旁白为主。

### 编排（一条命令）
```
shots.json(每镜含 i2v_prompt) ──tools/short_drama.py──▶
  ① tts_multi.py        多角色配音 → video.json(type=shot)+cues（回填 i2v_prompt/style/negative）
  ② sd_gen.py --engine sdxl   每镜关键帧（Juggernaut + FaceID；此阶段 ComfyUI 关 aimdo）
  ③ i2v_gen.py --all    所有镜头→动态片段（Wan2.1+lightx2v；此阶段 ComfyUI 开 aimdo）
  ④ lipsync.py          MuseTalk v15 重绘嘴型（先杀 ComfyUI 独占显存）
  ⑤ upscale.py          Real-ESRGAN 832×480 → 1920×1080（必须在 ④ 之后）
  ⑥ make_video.py --no-tts --align   Remotion 播 clip 拼接 + 烧字幕
  ⑦ qc.py               抽帧质检
final.mp4（~1 分钟）
```

### 入口 / 模板 / skill
- 工具：`tools/short_drama.py`（`--stage all|tts|stills|i2v|lipsync|upscale|render|qc`，`--only` 局部重跑，`--force` 重做）。
- 模板：`projects/shortdrama/_template/`（series.json + ep01/shots.json + README，含 13 镜雨夜悬疑示例《最后一单》）。
- Claude skill：`~/.claude/skills/video-shortdrama/SKILL.md`。

### 定稿细节（2026-12-10 试片验收）

**① wardrobe 是硬约束，不是提示词**。FaceID 只锁脸，锁不住帽子和衣着——同一角色跨镜头换装/掉帽子就出在这。`series.json` 的 `characters.<cast>` 必须写 `wardrobe`，`_patch_video_from_shots()` 会把它拼进每镜 `visual`：

```json
"秦禹": { "ref": "chars/qinyu.png", "wardrobe": "wearing a worn faded charcoal wool jacket over a plain grey shirt" }
```
写单品要**具体可画**：颜色 + 材质 + 位置。只写 "police uniform" 会漂；写 "dark navy uniform with stiff epaulettes + peaked cap + gold collar insignia" 才稳。

**② 口型 → 超分，顺序不可反**。MuseTalk v15 嘴部贴图**固定 256×256**；先超分再贴嘴等于把 256 的糊盖回清晰画面。`short_drama.py` 的 stage 顺序已钉死，单独重跑也必须 `--stage lipsync` 在 `--stage upscale` 之前。详见 §2.6 / §2.7。

**③ 转场 = 声音跨切点 + 换景闪白**（红果式）。用户反馈"视频之间转换太生硬"：
- 两个参数写在 **`video.json` 顶上**（不是 make_video 的命令行参数）：
  ```json
  { "gap_ms": 260, "overlap_ms": 150, ... }
  ```
  `gap_ms` 由 `tts_multi.py --gap 260` 生成；`overlap_ms` 需手写（默认 `null` = 旧模式，幕间留静音）。
- `overlap_ms` 的语义是 **L-cut**：画面不再留 gap，每幕 = 台词时长；**音频整体提前** `overlap_ms` 进入画面——于是上一句的尾巴会压到下一个镜头上（声音先过切点，画面还在上一镜）。画面本身仍是硬切。
- `src/Main.tsx`：`overlapFrames > 0` 时切到 `crossCut` 模式，音频走顶层绝对 `<Sequence from={audioStartFrame} durationInFrames={镜长 + overlap}>` 而不是挂在画面 `<Series>` 内。
- `WhiteFlash` 4 帧（≈133ms@30fps），只在 `i > 0 && scene.scene !== scenes[i-1].scene` 时触发——**换场景才闪，同场景连切不闪**，所以 `scene` 字段要按地点老实填（本项目 3 个 location，6 镜试片只在 1→2 闪一次）。
- 调参：闪白干扰对话就减 `overlap_ms` 到 120；节奏拖沓就减 `gap_ms`。

**④ 台词没念出来 / 字幕和语音对不上**。四处根因：

1. **字幕轴和音频轴不是同一条轴**（短剧模式必中，2026-12-10 修）。`retime_to_video()` 在短剧模式下画面每幕只前进 `dur`、音频再整体提前 `overlap_ms`；而 `align_srt.py` 原先自己按 `dur + gap_ms` 推算，等于字幕比音频每晚 `gap + overlap`，越走越晚——6 镜试片末条片已偏 1.45 秒、并越过片尾（观众看到的最后一句就"没读出来"）。现在 `make_video.py` 把 `fps` 写进 `props.json`，`align_srt.py` 直接读每幕的 `audioStartFrame` 换算，不再自己猜；`dur + gap` 只作 props.json 缺失时的兜底。
2. 改过台词但没重跑 TTS → `cues.json` / `srt_last_ms` 陈旧，`--align` 拿旧时间轴对齐。
3. 分镜超 30 字 / 超 5 秒，i2v 81 帧封顶塞不下。
4. clip 短于台词会被 `tpad` 冻帧补齐（时间轴能对上，但那样段是静止画面，长句看着"卡一下"）。

改完台词一律 `--stage tts` 重跑，再 `--stage i2v`、`--stage lipsync`、`--stage upscale`、`--stage render`。

### 硬约束
- 每镜台词 ≤30 字、镜头 ≤5 秒（i2v 单镜封顶 81 帧）；长台词拆镜。
- 手部近景别当主角、脸部大特写少做 i2v（会眨眼闪烁）——构图规避。
- 8G 两套 ComfyUI 模式自动切换（静帧关 aimdo / i2v 开 aimdo；超分开 aimdo），全程串行。
- **MuseTalk 独占显存 7.7/8.2G**：`stage_lipsync` 会先 `kill_comfy()`，手动跑 `lipsync.py` 前也要杀。
- **clip 时长 ≥ 该镜台词时长**。短了不会失败（`trim_clip()` 用 `tpad` 冻住末帧补齐到"音频 + 0.25s"），但补齐那段是静止画面，长句会看出"卡一下"。
- 超分只恢复细节和锐度，**救不回结构错误**（手指融合、歪脸还是得重出）。
- **竖屏 9:16（红果标准）为改造项**：需在 `src\Root.tsx` 新增 1080×1920 Composition 并让 `make_video`/`short_drama` 传宽高；完成前 P4 出横屏。

---

## 4. 意图识别（放进 skill，任何会话自动生效）

新建 skill：`video-pipelines`，触发词表：

| 意图 | 关键词 | 路由 |
|---|---|---|
| 内容介绍 | 介绍视频 / 讲解 / 汇报 / 产品介绍 / 课程 / 方案说明 / PPT | **P1 intro** |
| 科普 | 科普 / 原理 / 为什么 / 讲清楚 / 知识视频 / 拆解 | **P2 science** |
| 小说推文 | 推文 / 小说 / 剧情 / 第X集 / 上一集 / 人物 / 角色 | **P3 novel** |
| 短剧/短视频 | 短剧 / 短视频 / 一分钟剧情 / 红果那种 / 全动态 / 拍个短剧 | **P4 shortdrama** |
| 纯排版 | 数据 / 图表 / 对比 / 动画 / 扁平 | 归属 P1 或 P2 的叠加层 |

歧义处理（重要）：
1. 提到**续集/上一集/人物/角色** → 一律 P3。
2. 提到**原理/为什么/讲清楚** 且要画面 → P2。
3. 只说"做个视频" → 默认 P1，并回问一句"要讲概念（P1）还是要配画面/出图（P2）？"
4. 已存在系列（series.json / 同名前缀项目）→ 直接续用该流水线与配置。

---

## 4.5 已实现状态（2026-12-08）

| 能力 | 状态 |
|---|---|
| P1 场景库（+ timeline / quad）+ qc.py | ✅ 已跑通 |
| P2 `tools/sd_gen.py`（模型分组/LoRA/参数回写） | ✅ |
| P2 图解叠加：label / num / arrow / bar / **rays / particles** | ✅ |
| P3 `tools/tts_multi.py`（按 speaker 分音色、分组建模、生成 video.json） | ✅ |
| P3 `ShotScene`（插画+运镜+说话人角标） | ✅ |
| P3 `series.json` 模板（角色/seed/LoRA/音色/episodes） | ✅ |
| P3 分镜自动切分 | ⏳ 由 Agent 写 shots.json（格式见 _template） |
| P3 IP-Adapter FaceID（参考图一致性） | ✅ 2026-12-10 SDXL FaceID PlusV2 跑通（权重 0.62，构图自由） |
| **图生视频增强层 `tools/i2v_gen.py`**（Wan2.1 fp8 + lightx2v，镜头图→动态片段，Remotion 自动播放） | ✅ 2026-12-10 跑通 |
| **口型同步 `tools/lipsync.py`**（MuseTalk v15，按该镜台词重绘嘴型） | ✅ 2026-12-10 跑通（5/5 镜） |
| **超分 `tools/upscale.py`**（Real-ESRGAN，832×480 → 1920×1080） | ✅ 2026-12-10 跑通 |
| **转场**（声音跨切点 `overlap_ms` + 换景闪白 `WhiteFlash`） | ✅ 2026-12-10 接入 `Main.tsx` |

## 已实现状态补充（i2v，2026-12-10）

- 引擎：**Wan2.1 I2V-14B-480P 普通 fp8** + lightx2v 4 步蒸馏；禁用 `_scaled` 权重（8G+aimdo 花屏）。
- `tools/i2v_gen.py`：读 video.json 里 `i2v:true` 的镜头，把它已有的静态图转成 `public/clips/<项目>/scene-XX.mp4` 并回写 `clip`/`clipFrames`。
- Remotion：`MotionBg.tsx` 统一背景层，ImageScene/ShotScene/OverlayScene 检测到 `clip` 即用 `<OffthreadVideo>`（短则 `<Loop>`），已渲染验证。
- 模型登记：`models.json` 的 `i2v_models`。

## 4.6 画质定稿：写实底模 + FaceID（2026-12-10，取代旧 2.5D）

> 用户反馈 animagine（纯动漫底模）出图"脆/糙/满噪点+线稿感"（原话"粗糙线条"）。经 A/B 定稿：

- **底模换 Juggernaut-XL-v9（写实）**：环境/人脸/中景都光滑细腻、电影感，无笔触无颗粒。
- **人物镜头**：`IP-Adapter FaceID PlusV2` 锁脸 + 构图自由，**权重 0.62 / faceidv2 0.85**（过高会把参考图动漫线稿感拉回）。**弃用 InstantID**（强制怼脸特写）。
- **空镜/无人**：plain txt2img。
- **半写实 2.5D** 靠 prompt（`semi-realistic 2.5d render, smooth soft shading, ...`）+ 抗线稿负词（`lineart, cel shading, crude, rough lines, grain, ...`）。
- **服务参数**：SDXL 出图 `--disable-dynamic-vram`（关 aimdo，否则色块/发黑）；Wan I2V 反之（开 aimdo）。
- **构图红线**：手部别当主角（超大近景孤立手会崩，FaceDetailer 救不回）；脸部特写做 i2v 会眨眼闪烁 → 静帧或极小动作。
- **安装/模型下载清单**：见 `E:\AutoVideo\INSTALL.md`。

## 5. 实施顺序（建议）

| 阶段 | 内容 | 预计 |
|---|---|---|
| ① | P1 收尾：theme 切换 + qc.py + skill 路由 | 0.5 天 |
| ② | P2：sd_gen.py + imgOverlay 场景 + 一次科普实拍 | 1~1.5 天 |
| ③ | P3：storyboard + 角色一致性 + 多角色 TTS + series.json | 2~3 天 |

每阶段产出可独立运行的成品，再进入下一阶段。

---

## 6. 需要你确认

1. **P3 角色一致性的技术路线**：本机 SD 是否装了 IP-Adapter / ControlNet 相应模型？（决定"参考图一致性"还是"LoRA 一致性"）
2. **多角色配音**：现有 GPT-SoVITS 音色够用吗？还是要克隆特定音色（需要参考音频）。
3. **小说文本格式**：每集大概多少字？是否有章节标题/角色标注？
4. **发布目标**：B站横屏 / 抖音竖屏？决定要不要 1080x1920 的另一套 Composition。
