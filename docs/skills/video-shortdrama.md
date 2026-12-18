---
name: video-shortdrama
description: 短剧/短视频流水线（P4 · 全动态 · 约1分钟 · 带情绪多角色配音 · 紧凑节奏，类似红果短剧）。当用户说"做短剧/短视频/一分钟剧情/红果那种/全动态视频/剧情短视频/拍个短剧"时使用。必须交互式：需求→分镜(每镜≤5s)→角色+音色确认→关键帧→全镜图生视频→口型同步→超分→合成渲染→质检→回写。
---

# 短剧短视频流水线（P4 · 全动态 · ~1 分钟）

> **目录规范（2026-12-11 起）**：流水线脚本实体在 `E:\AI\pipelines\autovideo\`，项目与产物在 `E:\AI\projects\<pipeline>\<项目>\`，临时文件在项目内 `_tmp\`。旧路径 `E:\AI\engines\autovideo\tools\`、`E:\whiteboard\` 保留为 junction/硬链接，命令照旧可用。模型与参数总账见 `E:\AI\docs\models\MODELS.md`，每条流水线详情见 `E:\AI\docs\pipelines\`。


> 引擎：**每镜都是图生视频**（不是静图运镜）：ComfyUI 写实底模 Juggernaut-XL-v9 + IP-Adapter FaceID 出关键帧 → **Wan2.1 I2V-14B(plain fp8) + lightx2v 4步** 把每一镜转成动态片段 → 多角色配音（IndexTTS 带情绪 / Edge 旁白）→ **MuseTalk v15 重绘嘴型** → **Real-ESRGAN x4plus 重建到 1080p** → Remotion `ShotScene` 播 clip 拼接（换景闪白 + 声音跨切点）+ 烧字幕 → ffmpeg。
> 工程根：`E:\AI\engines\autovideo`；模型/下载/安装：`E:\AI\engines\autovideo\INSTALL.md`；方案：`PIPELINES.md`
> Python：`D:\APP\python\python.exe`（本机 `py` 启动器跑带 shebang 的脚本会静默 exit 49，别用）

**硬性规则：逐步确认、每镜 ≤5 秒、全片约 1 分钟（13~18 镜）；交付只给本地路径。**

## 🔒 交互确认流程（强制顺序，逐关停下等用户，不得跳步）

用户给文案后，**严格按下面 4 关**走，每关都要用户明确答复才进下一关：

**关 1 · 拆分 + 选段**：自动拆成多集 → AI 复核每集**剧情完整（绝不卡在人物说到一半）** → 列出【每集：梗概 + 时长 + 首末句】→ **问用户：要生成哪一集，还是全部？** 未回答不动手。

**关 2 · 确认大模型 + 配音**：把**底模候选**（默认 Juggernaut-XL-v9 写实；备选麦橘写实/黑暗寿司等）和**每个角色的配音**（引擎+音色，如 旁白=Edge 云健、主角=IndexTTS 云溪）列成表 → 让用户逐项确认/改。未确认不出图不出声。

**关 3 · 样例图**：确认后**只生成 1 张代表性镜头的静帧**（`sd_gen --engine sdxl --only <代表镜>`）→ 给用户看画质/人物/背景 → 确认 OK 才能继续。

**关 4 · 全量**：样例 OK 后才跑该集全流程（关键帧→全镜 i2v→渲染→QC）。

> 任何一关用户说“再调/换”，只改对应变量再问，不要自行放行。

## 与 P3 小说推文的区别（别混）

| | P3 小说推文 | **P4 短剧（本流水线）** |
|---|---|---|
| 画面 | 静态图 + 假运镜（少数英雄镜头才 i2v） | **每一镜都 i2v 成动态片段** |
| 节奏 | 5~10 分钟/集，舒缓 | **~1 分钟，每镜 2~5 秒，台词即镜头** |
| 配音 | 旁白为主 + 个别角色 | **角色对话为主，必须带语气（IndexTTS 优先）** |
| 口型 | 不做（静图/假运镜） | **MuseTalk 全镜重绘嘴型（`lip=false` 的空镜跳过）** |
| 清晰度 | 静图原生分辨率 | **Real-ESRGAN 把 832×480 的 i2v 片段重建到 1080p** |
| 转场 | 硬切 | **换景闪白 + 声音跨切点（红果式）** |
| 节拍 | gap 260ms | **gap 180~260ms + overlap 150ms，紧凑** |
| 入口 | `make_video.py` 链 | **`tools/short_drama.py` 一条命令串全流程** |

## 步骤 0 · 采集需求

- 题材/一句话剧情、角色数（2~3 个最佳）、是否反转/钩子
- 时长：默认 ~60 秒（硬上限 90 秒）
- 画面方向：**默认横屏 16:9**（当前可跑）；若要**竖屏 9:16（红果标准）**见「竖屏须知」，需先加 Composition，属改造项
- 目录：`E:\AI\engines\autovideo\projects\shortdrama\<名>\ep01\`
- **若已有 series.json → 直接读，沿用角色/音色/画风**

## 步骤 0.5 · 文案 → 多条短剧 + 场景表（本流水线核心）

用户通常给**一整段文案/小说**，要拆成**多条独立一分钟短剧**，且**背景连贯、同一场景跨镜头一致**。

**0.5.1 机械拆分（脚本打底）**
```powershell
D:\APP\python\python.exe E:\AI\engines\autovideo\tools\short_split.py 文案.txt --name <项目> --series <片名> --secs 60
```
生成 `projects\shortdrama\<项目>\series.json`（含 `locations` 场景表骨架）+ `ep01..epNN\shots.json` 骨架（按段落/字数在段落边界切，角色名“X：…”自动拆 speaker）。

**0.5.2 AI 语义加工（必做，脚本做不到连贯）**
1. **连贯性**：检查每集是否自身完整（起→冲突→钩子），过长/过短就手动并/拆集；一条文案默认按 `ceil(字数/(60*4.2*0.85))` 集，但**以剧情节点为准**，宁可少切。
2. **场景表 locations（背景连贯的关键）**：把全片出现的地点归并成若干 `loc-N`，每个写：
   ```json
   "loc-rain-street": { "env": "rainy night street, neon reflections, wet asphalt, cinematic", "seed": 204815, "palette": "冷蓝+霓虹暖光" }
   ```
   **同一地点只登记一次**；所有发生在该地点的镜头 `scene` 都填同一个 `loc-*` → 出图时自动套同 env 前缀 + 同 seed，背景就一致了（`short_drama` 已实现）。
3. **人物**：`characters` 里补外貌 + ref_images（FaceID 锁脸）+ voice（带语气）+ **`wardrobe`（服装硬约束，见下）**。
4. **细化分镜**：每集 `shots.json` 把段落拆成 ≤5s/镜，补 `visual`(英文) + `i2v_prompt`(中文运动) + `scene` 标签。

> 🔴 **`wardrobe` 必填（2026-12-10 实拍踩坑）**：FaceID **只锁脸，不锁衣服**。不把服装写进每一镜的 prompt，警帽/胸牌/领章这类单品就会时有时无（实测第 2 镜有警帽、第 4 镜没了）。`short_drama.py` 会把该镜所有出场角色（`cast`）的 `wardrobe` 自动拼进 `visual`，所以只要在 `series.json` 写清楚一次即可：
> ```json
> "李司长": { "wardrobe": "wearing a dark navy police uniform shirt with stiff epaulettes, a peaked police cap with a black visor, gold collar insignia", "voice": "it_zhongli", "faceid_weight": 0.55 }
> ```
> 写单品要**具体可画**（颜色 + 材质 + 位置），别写"警服"两个字。

> 说明：背景“像素级一致”更强做法是**每个 location 先出一张背景 plate**，再在其上局部重绘人物；本流水线默认用“同 env+同 seed”近似，够用且省时。需要更强一致性再上 plate。

## 步骤 0.8 · 二次加工（强制，禁止逐句搬运）

用户给的小说/文案**不能原样进 shots.json**。先按 `docs/guides/adaptation.md` 做改编，再写分镜：

1. **拆 beat**：只留有动作、有冲突、有信息增量的事件单元；标出可删的心理/背景/重复段落。
2. **删**：心理描写、设定说明、重复对话、寒暄过场、无法视觉化的抽象内容。
3. **并**：同场景连续小动作合一镜；多人说同一件事只留一人。
4. **加**：特写（情绪/手部/道具）、大特写、反应镜、插入镜、空镜、蒙太奇、声音设计（sfx.json）、字幕卡。
5. **压台词**：单句 ≤30 字（硬上限 40）；同义只留最狠一句；能用画面说的不说。
6. **调节奏**：0~3s 钩子 → 建立 → 升级 → 高潮 → 落点；每 15~20 秒一个情绪点；快慢交替。

分镜字段补充：

```json
"shot_size": "wide|medium|medium_close|close|extreme_close|macro|ots",
"emphasis": true,
"pace": "fast|normal|slow"
```

- `prompt_builder.py --fill` 会把 `shot_size`/`emphasis` 自动注入英文 visual（重点镜默认按特写处理）。
- 改编完成、写 shots.json 后，**必须跑质检**：

```powershell
D:\APP\python\python.exe tools\adapt_check.py <ep01>\shots.json
D:\APP\python\python.exe tools\adapt_check.py <ep01>\shots.json --strict
```

红线：不改核心剧情/人物关系/结局；删的是表达不是因果；改编结果先给用户确认（四关闸门第 1 关），确认后才 TTS/出图。

## 步骤 1 · 写分镜（shots.json，节奏为王）

输出 `projects\shortdrama\<名>\ep01\shots.json`（字段见下）。**每镜一句台词、2~5 秒**，13~18 镜凑 ~1 分钟；长台词拆两镜，别拖。

```json
{ "series": "最后一单", "episode": 1,
  "shots": [
    { "speaker": "旁白", "text": "深夜十一点，骑手接了最后一单。",
      "visual": "rainy night compound entrance, neon on wet asphalt, courier in rain poncho, semi-realistic 2.5d, cinematic",
      "camera": "zoomIn", "i2v_prompt": "夜雨飘落，霓虹晃动，骑手走近，镜头缓推" },
    { "speaker": "陈默", "on_screen": "陈默", "text": "需要您签收。",
      "visual": "courier holding out a takeout box, rain, tired face, semi-realistic 2.5d, cinematic",
      "camera": "zoomIn", "i2v_prompt": "骑手把外卖箱前递，雨水滴落，镜头轻推" }
  ] }
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `speaker` | ✅ | 旁白 / 角色名（决定音色） |
| `text` | ✅ | 台词，≤30 字，越短越紧凑 |
| `visual` | ✅ | 英文静帧提示（主体+动作+景别+光），写实底模会补细腻词 |
| `i2v_prompt` | ✅ | **中文运动描述（本流水线核心）**：谁/怎么动/镜头怎么动 |
| `on_screen` | 建议 | 这一镜画面是谁（旁白拍角色时填角色名，才锁脸/套外貌） |
| `scene` | ✅ | 场景标签（对应 series.json 的 `locations` 键，如 `loc-rain-street`）；**同地点必须同 scene，保证背景一致**；**换 scene 的那一刀会自动闪白**（同 scene 的正反打保持硬切，别乱填） |
| `cast` | 可选 | 这一镜出场角色列表；不写就取 `on_screen`/`speaker`。**决定哪些 `wardrobe` 被拼进 prompt** |
| `lip` | 可选 | `false` = 这一镜不跑口型（空镜、纯环境背影、后脑勺）。默认 true；没嘴的镜头跑 MuseTalk 纯属浪费时间 |
| `camera` | 可选 | 兜底运镜（有 clip 时以 i2v 为准） |

**分镜表先列给用户确认**（镜数/预计时长/每镜一句话）。

## 步骤 2 · 角色 + 音色（带语气是重点；多角色必须用户确认分配表）

读 `series.json` 的 `characters`。**角色台词优先 IndexTTS 零样本克隆（带语气/情绪）**，旁白用 Edge（免费省显存）：

| 角色 | 推荐引擎/音色 | 理由 |
|---|---|---|
| 旁白 | `edge:zh-CN-YunjianNeural` 云健 / `edge:zh-CN-YunyangNeural` 云扬 | 免费、秒级、不抢显存 |
| 男主/主角 | `it_narrator_m` / `it_zhongli`（IndexTTS） | 情绪强、同一参考音色跨镜一致 |
| 女主 | `it_march7` / `it_narrator_f`（IndexTTS） | 女声，情绪可调 |
| 反派/御姐 | `it_kafka`（IndexTTS） | 魅惑压迫感 |

**先给用户一张分配表**：`角色 | 引擎 | 音色id | 一句理由`，确认后再配音（用户明确要求）。试听：
```powershell
D:\APP\python\python.exe E:\AI\engines\autovideo\tools\voice_sample.py --voice it_march7 --text "快走……别管我。"
```
⚠️ IndexTTS 与 SD/ComfyUI 都吃 8G 显存，必须串行（脚本已按阶段串行）。

## 步骤 3 · 角色参考图（锁脸，可选但强烈建议）

```powershell
D:\APP\python\python.exe E:\AI\engines\autovideo\tools\sd_charref.py E:\AI\engines\autovideo\projects\shortdrama\<名> --only 陈默
```
产出 `ref\<名>-face.png` 并写进 series.json 的 ref_images。**先看性别/年龄对不对**再继续。没有 ref 也能跑（角色镜头退化为 plain txt2img，但跨镜脸会飘）。

## 步骤 4 · 一条命令跑全流程

```powershell
D:\APP\python\python.exe E:\AI\engines\autovideo\tools\short_drama.py E:\AI\engines\autovideo\projects\shortdrama\<名>\ep01\shots.json
```
内部依次：`tts_multi`（多角色配音→video.json，并回填 i2v_prompt/style/negative/wardrobe）→ `sd_gen --engine sdxl`（每镜关键帧，静帧阶段自动关 aimdo）→ `i2v_gen --all`（**所有镜头**转动态，自动开 aimdo）→ `lipsync`（MuseTalk 重绘嘴型，先杀 ComfyUI 腾显存）→ `upscale`（Real-ESRGAN 重建 1080p）→ `make_video --no-tts --align` → `qc`。

分阶段/局部重跑：
```powershell
... short_drama.py <shots.json> --stage tts|stills|i2v|lipsync|upscale|render|qc
... short_drama.py <shots.json> --stage i2v --only 3,5 --force
... short_drama.py <shots.json> --stage lipsync --only 3,5 --force
```

> ⚠️ **`lipsync` → `upscale` 顺序不能反**：MuseTalk v15 的嘴部贴图**固定 256×256**，先超分再贴嘴等于把 256 的糊重新盖回 1080p 画面上，超分白做。`--stage all` 已按正确顺序串联，手工单跑时别搞反。
**关3→关4（先样图再全量）**：先 `--stage tts`，再只出 1 张样例图 `sd_gen --engine sdxl --only <代表镜>` 给用户确认；确认后再 `--stage stills` 全量关键帧，然后 `--stage i2v --only 1,2` 看 2 镜样片（动态/人脸），都 OK 才整片 i2v（否则整片重转很费时）。

## 步骤 4.5 · 转场（红果式：声音跨切点 + 换景闪白）

用户反馈"镜头之间转换太生硬"后的定稿方案。**这两件事都由 `short_drama.py` / `make_video.py` / `Main.tsx` 自动完成，不要手工改画面。**

`video.json` 顶层的两个参数决定转场手感：

| 参数 | 默认 | 作用 |
|---|---|---|
| `gap_ms` | 260 | 相邻两镜之间留多少静默。越小越紧凑，180 已经很赶 |
| `overlap_ms` | 150 | **声音跨切点**：下一镜的配音提前 `150ms` 从上一镜画面尾部开始说 |

原理：

1. **声音跨切点**——`make_video.py` 的 `retime_to_video()` 把 cues 排到 `dur + gap_ms` 轴上；`overlap_ms > 0` 时画面轨道仍是硬切，但**音频被拎成一条独立轨**（`Main.tsx` 顶层 `<Sequence layout="none">`，起点 `audioStartFrame`），每镜音频多给 `overlapFrames` 帧，于是下一句在上一镜最后一个画面里就开口了。观众耳朵听不出切点，注意力被台词带走，切换就不"硬"了。
2. **换景闪白**——`Main.tsx` 的 `WhiteFlash`（4 帧，约 133ms@30fps）。触发条件写死为：`i > 0 && scene !== previous.scene`。**同场景正反打保持硬切**（否则警察局办公室里每句话都闪一下，很廉价），只有真的换地点才闪。

调参经验：

- 觉得切得还是硬 → `overlap_ms` 150 → 200~250（别超 300，会两句叠在一起听不清）。
- 觉得节奏拖 → `gap_ms` 260 → 180（P4 短剧就该赶）。
- 觉得闪白太亮/太频繁 → 先确认 `scene` 标签有没有填错（同一地点被写成两个 `loc-*` 就会误闪）。

> `overlapFrames = 0` 时自动退回旧的幕内音频模式，P1/P2/P3 不受影响。

## 步骤 4.6 · 清晰度（超分：嘴糊的根治）

**"人物在对口型但嘴巴是模糊的"不是 MuseTalk 参数问题，是 i2v 只有 832×480 + MuseTalk 贴图 256×256 两件事叠加。**解法只有超分，且必须放在口型同步之后。

```powershell
D:\APP\python\python.exe E:\AI\engines\autovideo\tools\upscale.py E:\AI\engines\autovideo\projects\shortdrama\<名>\ep01\video.json --only 3,5
```

- 模型：`RealESRGAN_x4plus.pth`（走 ComfyUI 的 `UpscaleModelLoader`，不用另外装 torch 环境）。本机已在 `E:\sd-webui-aki-v4.10\models\RealESRGAN`，通过 `E:\ComfyUI\ComfyUI\extra_model_paths.yaml` 共享给 ComfyUI，**无需下载**。
- 流程：抽帧 → `ImageUpscaleWithModel` → `ImageScale(lanczos, 1920×1080)` → 回编码 `libx264 -crf 16`，原地覆盖 `clip`。
- 跑完写 `upscaled: true` + `upscaleModel`；已跳过超分的镜头不会再跑（要重跑加 `--force`）。
- 耗时：约 **3.6 秒/帧**（8G 卡实测），一个 3.5 秒镜头 ≈ 104 帧 ≈ **6 分钟**。比 i2v 便宜但仍不可忽略——超分阶段常比整个 lipsync 还长。

> 别指望超分救回错误的结构（手指、歪脸）——它只恢复细节和锐度。手部崩了的镜头还是得重出。

## 步骤 5 · 质检 + 交付

看 `out\qc-sheet.png` 抽帧；确认后只给路径：
```
E:\AI\engines\autovideo\projects\shortdrama\<名>\ep01\out\final.mp4  （约 1 分钟 / 13 镜 / xxMB）
```

## 步骤 6 · 回写（连载才需要）

多集连载时回写 `series.json` 的 episodes（参数/角色/日期），复用 `novel_close.py` 或手工记。

## 竖屏须知（红果 9:16 · 改造项，非现成）

当前 Remotion Composition 固定 **1920×1080 横屏**。要做**竖屏短剧**需三步改造（需肉眼验收，勿盲跑）：
1. `src\Root.tsx` 增一个 `id="Vertical"` 的 `Composition width={1080} height={1920}`；
2. `tools/short_drama.py` / `make_video.py` 传宽高与 composition id（i2v 用 `480x832`、静帧用 `704x1216`）；
3. 场景绝对定位在 9:16 下要复核安全区与字幕位置。
在改造完成前，**P4 先出横屏**；竖屏需求先与用户确认是否要投入改 Composition。

## 节奏与时长公式
- 每镜时长 ≈ 台词 TTS 时长（2~5s）；`gap_ms=180`。
- 全片 ≈ Σ(镜头时长) + gap×(镜数-1)。13 镜×~3.8s ≈ 50s；16 镜 ≈ 62s。
- i2v 单镜封顶 81 帧(~5s)；>5s 的台词拆镜，别靠 Loop 拖。

## 已知红线（2026-12-10 实拍）

用户对《第九特区》ep01 试片提的 4 个问题，逐条对应到下面的解法——**下次别再犯**：

| 用户原话 | 根因 | 解法（已内置） |
|---|---|---|
| "嘴在对口型，但嘴巴都是模糊的" | i2v 只有 832×480，MuseTalk 贴图 256×256，两者叠加必糊 | `upscale.py`（Real-ESRGAN x4plus → 1080p），**跑在 lipsync 之后** |
| "视频之间转换太生硬" | 纯硬切、无留白 | `overlap_ms=150` 声音跨切点 + 换景闪白 4 帧（见步骤 4.5） |
| "一个镜头里警长的帽子没了" | FaceID 只锁脸不锁衣服 | `series.json` 的 `characters.*.wardrobe` → 自动拼进每镜 prompt（见步骤 0.5） |
| "有些台词没读出来，语音对得上但字幕对不上" | 字幕轴 ≠ 音频轴：短剧 L-cut 模式画面每幕只前进 `dur`、音频提前 `overlap_ms`，而 `align_srt.py` 原来自行按 `dur + gap_ms` 推算，字幕每晚 `gap + overlap`（6 镜偏 1.45s、末条越出片尾） | `align_srt.py` 改为读 `props.json` 的 `audioStartFrame`（唯一真源）；跑完确认日志有 `[align] 时间轴取自 props.json（N 幕，30fps，跨切点 150ms）` |

其他硬红线：

- **手部近景别当主角**（掏米/握刀特写 SDXL 会崩，FaceDetailer 救不回）→ 中景/半身/遮挡。
- **脸部大特写做 i2v 会眨眼闪烁/脸变形** → 人脸特写镜头尽量短、动作小，或改中景；环境/中景最稳。
- **两套 ComfyUI 模式不能共用**：静帧关 aimdo（`--disable-dynamic-vram`），i2v 开 aimdo；`short_drama.py` 已自动切换，别手动并行。
- **MuseTalk 必须独占显存**：`lipsync` 阶段开始前先杀 ComfyUI（`stage_lipsync` 里已 `kill_comfy()`）；实测 MuseTalk 占 7.7/8.2G，任何别的 GPU 进程都会 OOM。
- **clip 比台词短不会失败，但会卡**：`trim_clip()` 用 `tpad=stop_mode=clone` 冻住末帧补齐到 `音频 + 0.25s`（日志里 `cue-06.wav 1.24s → scene-06.mp4 (0.97s)` 就是这个情况），所以不会截断台词；但补齐那段画面静止，长句会看出"卡一下"。想干净就重出更长的 i2v，或缩短台词。

## 资源纪律（8G 强制）

`配置 → 配音(TTS) → 关键帧(SDXL) → 图生视频(Wan) → 口型(MuseTalk) → 超分(ESRGAN+ComfyUI) → 渲染`，严格串行。

每步结束 `tools\cleanup.py`；异常中断先清理 ComfyUI / MuseTalk / TTS 进程再重试。

耗时估算（RTX 4060 8G 实测）：i2v ≈ 3.1~3.3 分钟/镜（13 镜约 45 分钟）；MuseTalk ≈ 55 秒/镜（5 镜约 5 分钟）；超分 ≈ 3.6 秒/帧，3.5 秒镜头 ≈ 6 分钟/镜（13 镜约 70 分钟）。**务必先 6 镜样片再整片。**

## 省 token 纪律（DeepSeek 计费，强制）
- 不开 auto 权限模式（项目 `.claude\settings.json` 已关）。
- 不派子代理/不用后台任务跑脚本。
- 命令输出收窄（`| tail`），局部重跑用 `--only`；别 `cat` 整份 shots/video/cues。
- 抽帧复核只看 `qc-sheet.png` 一张。

## 提示词自动生成（2026-12-11 起）

写 shots.json 时只需填中文 \cn\（或 desc/action），然后：

\\powershell
D:\\APP\\python\\python.exe E:\\AI\\pipelines\\autovideo\\tools\\prompt_builder.py --fill <shots.json> --dry-run
D:\\APP\\python\\python.exe E:\\AI\\pipelines\\autovideo\\tools\\prompt_builder.py --fill <shots.json> --apply
\
自动产出英文 \isual\ + 中文 \i2v_prompt\（含运镜、质量锚点、角色 wardrobe/seed、场景光位）。
模板可热更新：\prompt_templates.json\；反馈学习：\--feedback\ / \--learn\。
详见 \E:\\AI\\docs\\guides\\提示词生成器.md\。

---

## 提示词与分镜生成（2026-12-11）

**写分镜只写中文，提示词自动生成。**

```powershell
# 预览（不落盘）
python tools\prompt_builder.py --fill projects\<pipeline>\<项目>\ep01\shots.json --dry-run
# 落盘（只补缺失字段；--force 全量重写）
python tools\prompt_builder.py --fill projects\<pipeline>\<项目>\ep01\shots.json --apply
# 反馈 → 模板自学习
python tools\prompt_builder.py --feedback --shot 3 --rating 5 --add "wet hair strands"
python tools\prompt_builder.py --learn
```

- 输入：shots.json 里每镜的中文 `cn`（或 desc/action）
- 输出：英文 `visual`（给 SDXL）+ 中文 `i2v_prompt`（给 Wan2.1，含运镜与质量锚点）
- 自动带入：角色 appearance/wardrobe/seed、场景 env/light/palette、A 级运镜
- 模板：`tools/prompt_templates.json`（热更新，改完即生效）

**写分镜前先写片级设定书**（见 `docs/guides/storyboard-bible.md`）：
人物与资产 → 场景与光线 → 站位与连续性 → 分镜与台词 → 声音与剪辑。

**三件套文档**
| 文档 | 管什么 |
|---|---|
| `docs/guides/storyboard-bible.md` | 片级设定书（写什么） |
| `docs/guides/camera-and-consistency.md` | 运镜 39 条 + 人物/背景一致性（怎么拍） |
| `docs/guides/prompt-techniques.md` | 提示词公式与图片/视频差异（怎么描述） |
| `docs/guides/prompt-builder.md` | 生成器用法 |

**目录规范**：产物与临时文件都在项目目录（`stills/ clips/ audio/ out/ _tmp/`），引擎目录不放项目文件。

---

## 画质与速度定稿（2026-12-11）

**修脸必须放在静帧上，不要逐帧。**

| 做法 | 耗时/镜 | 结果 |
|---|---|---|
| ❌ 逐帧 face_restore（107 帧 × 18s） | ~30 min | 面部清晰度 23.9~136.2 乱跳、大块拼贴感 |
| ✅ `face_still.py`（每镜 1 张，~8s） | ~0.15 min | i2v 从清晰的脸出发，帧间稳定 |

**新的默认阶段顺序**（`short_drama.py --stage all` 已内置）：
```
tts → stills → facestill → i2v → lipsync → upscale → render → qc
```
- 逐帧修脸仅在特写仍糊时用：`--per-frame-face`（当次 +30min/镜）
- 超分赶时间用 `--fast`（`RealESRGAN_x4plus_anime_6B`，快约 3 倍）

**单镜耗时（实测）**
| 阶段 | 分钟 |
|---|---|
| facestill | 0.15 |
| i2v（57 帧） | 3.3 |
| lipsync | ~1 |
| upscale（ffmpeg） | 0.02（旧 esrgan 15） |
| **合计** | **~4.2** |

**单独跑某一阶段**
```powershell
python tools\face_still.py  <video.json> --only 2,4,6 --force
python tools\i2v_gen.py     <video.json> --all --only 2,4,6 --force
python tools\lipsync.py     <video.json> --only 2,4,6 --force
python tools\upscale.py     <video.json> --only 2,4,6 --force --fast
```

## 实测定稿 v2（2026-12-11 13:20，3 镜验证）

**踩坑与新默认（都已在脚本里）**

1) **MuseTalk 必须跑在纯英文临时目录**
   - 现象：lipsync 三镜全"失败"，但 rc=0、报"没产出 sync.mp4"；15 秒就结束。
   - 根因：MuseTalk 内部 `os.system("ffmpeg ...")` 拼路径不加引号，项目名含中文/空格时 ffmpeg 静默失败；
     异常被 `except` 吞掉 → 打印 "Results saved" → 返回 0。
   - 修法：`lipsync.py` 在 `lipsync.py run_musetalk()` 里把 `trim.mp4/audio.wav` 拷到
     英文临时目录（`E:\AI\scratch\mtwork\lipsync_02` 或系统 temp），跑完再拷回。
   - 修后：3/3 成功，43 秒/镜。

2) **超分不用逐帧 ERSGAN 了（太慢）**
   - 逐帧 x4 模型再缩回：**7 秒/帧 → 15 分钟/镜**（anime_6B 也一样，瓶颈是像素量不是参数量）。
   - 新默认：`upscale.py --engine ffmpeg`，lanczos 2.25x + `unsharp=5:5:0.3:3:3:0.0`，**1 秒/镜**。
   - 锐化强度实测：0.8 明显"砂纸脸/AI 塑料感"，**0.3 才接近真实摄影机**（视觉复检通过）。
   - 需要极致细节时仍可 `--engine esrgan`（15 分钟/镜）。

**单镜耗时（实测，4 秒镜头）**
| 阶段 | 分钟 |
|---|---|
| facestill（1 张） | 0.15 |
| i2v（107 帧） | 3.3 |
| lipsync | 0.7 |
| upscale（ffmpeg） | 0.02 |
| **合计** | **~4.2** |

17 镜整集 ≈ **1.2 小时**（旧流程 11.6 小时）。

**遗留可选优化**
- SDXL 关键帧 → FaceID 修脸：denoise 0.45 合适，0.55 会改变五官。
- 若特写仍糊：只对该镜 `--per-frame-face`（+30 分钟/镜）。
- 金属配件（帽徽/项链）AI 易糊成"橡皮泥"，后期加 1~2% 胶片颗粒可显著压住 AI 感。

## i2v 引擎选择：wan21 / wan22（2026-12-11 实测定稿）

```powershell
# 默认 wan21（快）；需要清晰度用 wan22
D:\APP\python\python.exe E:\AI\engines\autovideo\tools\i2v_gen.py <video.json> --all --engine wan22
```

| | wan21（默认） | wan22（新增） |
|---|---|---|
| 模型 | Wan2.1 I2V-14B-480P fp8 | Wan2.2 TI2V-5B fp8 + Wan22-Turbo 4步 LoRA |
| 分辨率/帧率 | 832x480 @16fps → 放大 1080p | **原生 1280x704 @24fps** |
| 单镜耗时 | ~3.3 分钟 | **~18 分钟**（采样 44s + VAE 解码 12~17min） |
| 画质 | unsharp/lanczos 硬撑，嘴部仍糊（MuseTalk 256 贴图） | 毛孔/胡茬单根可见；AI 油光感仍在，靠打光 + 1~2% 颗粒压 |
| 适合 | 整集快出 | 英雄镜头 / 通宵跑整集（17镜≈5.2小时） |

硬约束（血泪）：
- 两引擎都**只吃 plain fp8（fp8_e4m3fn）**，绝不能用 `fp8_scaled`（comfy-aimdo 必花屏）。
- wan22 用 `Wan22ImageToVideoLatent`：**只输出 LATENT**，条件直接接 CLIPTextEncode，**不需要 clip_vision**；
  VAE 必须是 `wan2.2_vae.safetensors`（用 2.1 的 VAE 会偏色发糊）。
- **解码是瓶颈**：81帧 720p 在 8G 卡上解码 12~17 分钟，占总耗时 98%；提速只能降分辨率（960x544）或减帧（49帧≈2秒）。
- 4 步 Turbo（cfg 1.0）与 20 步画质基本一致，Turbo 甚至略锐、动作更大 → 永远用 4 步。
- 模型路径：
  `E:\ComfyUI\ComfyUI\models\diffusion_models\wan2.2_ti2v_5B_fp8_e4m3fn.safetensors`
  `E:\ComfyUI\ComfyUI\models\vae\wan2.2_vae.safetensors`
  `E:\ComfyUI\ComfyUI\models\loras\Wan22-Turbo\Wan22_TI2V_5B_Turbo_lora_rank_64_fp16.safetensors`
- 来源 `muse/Wan2.2-TI2V-5B-FP8` 是 3 段 diffusers 分片，需合并（脚本 `E:\AI\tools\merge_wan22_shards.py`）。
- 超分（ESRGAN x2）**已证伪**：12分钟/镜换不来真细节，别再试；瓶颈在生成分辨率，不在放大。


---

## ⑧ 环境音 / 拟音 / BGM（2026-12-13 新增）

成片后自动混三层声音，人声轨不动：
- **环境床**：雨 / 风 / 城市 / 室内 / 街道（循环 + 淡入淡出）
- **事件音**：脚步 / 枪声 / 开门 / 挥动 / 心跳（按秒叠加）
- **BGM**：可选，循环 + 对白自动闪避（duck）

`short_drama.py --stage all` 在 render 后自动跑 `sfx_mix.py`；项目没有 `sfx.json` 时按台词/场景 `--auto` 生成（事件时间取 `props.json.audioStartFrame`，越界丢弃）。
- 只重混：`--stage sfx`
- 指定计划：`--sfx-plan sfx.json`
- 关闭：`--no-sfx`
- P1/P2/P3 由 `make_video.py` 自动检测项目级 `sfx.json` 或 `video.json.sfx`。

计划格式与参数：`docs/guides/sfx-and-audio.md`。
程序化音效库：`sfx_mix.py --gen` → `E:\AI\assets\sfx\generated`（真实素材放 `.../library/<类型>.wav` 同名优先）。

---

## ⑨ 3D 灰模 → 同一空间多机位 + 光影（2026-12-16 新增）

**目标**：解决“几个镜头明明同一场景，却像跨地拍”“人物说话时没有光斑/明暗跟着动”的问题。核心思路：**先锁死三维空间，只换机位相机**，再把几何/光照交给 SDXL 约束。

### 工具 `blockout.py`（纯 numpy，无第三方 3D 依赖）
- 输入 `blockout.json`（`primitives` 几何体 + `cameras` 每镜机位 + 可选 `sun`/`canopy` 树冠小球）
- 输出每镜：`depth-XX.png`（近白远黑，喂 ControlNet-depth）、`normal-XX.png`、`light-XX.png`（**仅树冠投影的 gobo 遮罩** 0.40~1.0，不含法线明暗）、`previz-XX.png`（人工核对机位）
```powershell
D:\APP\python\python.exe E:\AI\pipelines\autovideo\tools\blockout.py <项目>\blockout.json --out <项目>\blockout
```
- 几何体 `box`/`sphere`；人物用「头球 + 颈球 + 肩球 + 躯干/四肢 box」搭占位。
- 深度按帧内 2%~98% 拉伸（近白远黑），**不要用固定 far 归一**（否则全图近白、对比度归零）。

### 关键帧：SDXL + ControlNet-depth + FaceID（`pro_local.py`）
- 写实底模 **Juggernaut-XL**（`majicMIX realistic` 是 SD1.5，拉到 832×1216 必出塑料感——这是“人物不精细”的根因）。
- 每镜 `depth` 存在 → 自动走 `depth_txt2img`：ControlNet-depth + IP-Adapter FaceID + 可选场景母版风格锚定（`scene_ref` → IP-Adapter Plus style transfer）。
- 🔴 **`cn_strength` 默认 0.5，别调高**：粗灰模的 depth 在 0.7+ 会被 SDXL 当成“球/石块/墙体雕塑”，人物反而消失；0.45~0.55 时 depth 只锁构图/背景结构，人物交给 prompt+FaceID。已实测：0.85 出“墙面圆雕”，0.45 出正常人物。
- 模型：`controlnet-depth-sdxl-1.0.safetensors`（2.5GB fp16，放 `E:\ComfyUI\ComfyUI\models\controlnet\`）。下载源：ModelScope 的 `AI-ModelScope/controlnet-depth-sdxl-1.0` 的 **`.fp16.safetensors`**（hf-mirror 会 429/慢；ModelScope 主文件是 5GB 且 header 与文件不符，务必用 `.fp16` 那个）。

### 光影：gobo 光斑叠加（编辑阶段）
- `blockout` 输出 `light-XX.png`（受光图），`stage_blockout` 自动写进 `storyboard` 每镜 `light` 字段。
- `stage_edit` 检测到 `light` 且 `gobo!=false` → 先 `gblur=sigma=6` 再 `lut 0.75~0.99`（上限 252 不过曝）后 **multiply** 0.32 叠加到该镜片段（光斑/明暗随空间一致、跟机位走）。
- 树冠用 `canopy`（一簇小球）投影出真实树叶光斑；太阳方位在 `sun` 里定死，所有机位光照方向天然一致。

### 同期修的三个硬 bug（已写入流水线，勿再犯）
1. **口型提前 120ms**：lipsync 镜 `voice_at` 默认必须 0（嘴、声、字幕对齐）；旁白镜才 0.12。
2. **i2v 提示词闭口**：Wan 提示词不要写“张着嘴喊/lips moving”，嘴型交给 LatentSync，否则变“光张嘴不说话”。
3. **连续 room tone**：混音加整条时间线的低频 room tone + 50Hz 电嗡，消除分段拼接感。

### 多角色同镜不乱（本地 8G 现实）
- Wan2.2 5B 无多主体参考，只能：**地区提示（Attention Couple）** 或 **分层合成**（各角色分图再遮罩合成）。
- 复杂打斗/物理落地/真实影子跟动 = 需云端大模型（Kling/Seedance）或 2D 骨骼（Live2D/Spine），本地做不到。

---

## ⑩ 拼接卡顿 / 亮斑亮线 / 悬空门窗 修复（2026-12-16 定稿，流水线冻结）

### 拼接卡顿（三处根因，全修）
1. **口型片段比时隙短 ~0.5s**（LatentSync 输出=语音长度）→ 末尾冻结末帧卡顿。修：`stage_lipsync` 先用 `ffmpeg -af apad -t <shot.dur>` 把 `audio/{sid}.wav` 补到整镜时隙再喂 LatentSync。
2. **24fps 片段硬转 25fps**（`fps=25` 滤镜每秒重复 1 帧）→ 全链统一 **25fps**：Wan `--fps 25`、静帧 `zoompan fps=25`、`frames_for` 向上取整到 4n+1（≥时隙）；旧 24fps 片源在 `stage_edit` 用 `minterpolate=fps=25:mi_mode=blend` 补帧（不要用 fps 滤镜重复帧）。
3. **片段略短就 `tpad clone` 冻结** → 非口型镜先 `setpts` 慢放 ≤1.15x + `minterpolate(blend)`；口型镜保持原速（声画同步优先）。

### 亮斑 / 亮线
- 根因：`blockout.py` 的 light pass 混入 `(0.25+0.75*ndl)` → 人物头球=纯白球（亮斑），墙顶水平面=横向亮线。
- 修：`light = 0.40 + 0.60*blur(树冠阴影)`，只当 gobo 遮罩；`previz` 才用 ndl。
- `stage_edit` gobo：`gblur=sigma=6` + `lut=y='190+62*val/255'`（0.75~0.99，上限 252，绝不到 255）+ multiply 0.32。

### 悬空门窗
- 根因：门框 primitive 的 z 写错，悬在院子中间。门框/门梁必须贴墙落地并与墙体相接。
- `blockout.py` 新增 `check_floating()`：任何 `min.y>0.05` 且 ±0.05 内不接触其它 primitive 的 box/sphere 打印 `[warn] 悬空几何`，**有 warn 必须改几何再出图**。
- 规范：门/窗/门框的 min.z 必须落在墙厚区间内（贴墙），立柱 min.y=0。

---

## ⑪ 导演化分镜（2026-12-16 新增，解决「剧情干瘪/拼接感」）

**问题**：分镜只写「谁在干什么」→ 出图信息量不足、每镜空棚、动态照片、硬切拼接。
**方案**：编译时/单独跑 `director_enrich.py`，给每镜补齐导演层，并共享 scene bible。

### 每条镜必有的导演层字段
- `environment`（≥3 条具体环境细节）/ `weather` / `sky` / `time_of_day` / `light_dir`
- `layers{foreground,midground,background}`；`dynamic_elements`（≥1 动态次要元素）
- `action{start,end}`（起幅→落幅两拍）；`expression{eyes,brows,mouth,breath}`
- `camera{shot_size,angle,lens,move}`；`sound{ambience,sfx}`
- 自动重写 `first_prompt`/`i2v_prompt`/`negative_extra`；保留 `original_first_prompt`/`original_i2v_prompt`
- 顶层：`scene_bible`（每场景 location/architecture/props/weather/time_of_day/light_dir/ambience）+ `director_review`

### 命令
```bash
# P6：编译后自动导演化（LLM 优先；无 key 用确定性模板）
python app/tools/pro_script.py <ep_dir> --compile --strict --director-llm
# 单独跑 / 本地 demo 风格 storyboard 也能跑
python app/tools/director_enrich.py <ep_dir> --llm --strict
# 可读分镜表：<ep>/out/director_storyboard.md
```
- LLM key：`DEEPSEEK_API_KEY`（或 `LLM_API_BASE/LLM_API_KEY/LLM_MODEL`，OpenAI 兼容）。
- 无人驾驶也能用（`--director` 不加 `--llm`），但质量在 LLM 路径。

### 3D 灰模自动生成
```bash
python app/tools/blockout_gen.py <ep_dir> --force   # 按 scene location 选模板(courtyard/room/stair/street)
```
- 机位由 `shot_size/angle` 推算；模板几何必须落地贴墙（`check_floating` 会拦截）。
- 特写镜不挂 depth；`cn_strength` 默认 0.5。

### 评审/QC
- `director_review`：环境≥3 / 动态≥1 / 动作两拍 / 表情四要素 / 运镜四要素 / 同场景连续性 / 景别不全同 / 时长不全等；`--strict` 不过退出码 1。
- `pro_qc.py` 新增：导演化分镜完整度、成片重复帧（应=0）、以及基础项。

### 必读
- **流水线全景（给完全不懂的人）**：`docs/guides/pipeline-mental-model.md` —— 10 步流水线、每步技术解决什么问题、踩坑手册、目录地图、本地/DSW 映射。

---

## ⑫ 声音设计与情绪配音（2026-12-16）

- **声音设计文档**：`docs/guides/audio-sound-design.md`。分镜每镜写 `sfx_plan`：
  `[{"type":"slap","at_ratio":0.18,"gain_db":-12},{"type":"footsteps","at_ratio":0.28,"count":2},{"type":"breath","at":"speech","delta":-0.15}]`
  （支持 at 秒 / at_ratio / speech+delta / cut / end；kind：step footsteps breath slap thud door cloth rustle paper sword gunshot cup_clink cup_shatter whoosh heartbeat drum_hit bell wind rain）
- **命令**：`director_enrich.py <ep> --llm`（自动产 sfx_plan）→ `audio_design.py <ep> --auto`（补缺）→ 剪辑后 `audio_design.py <ep> --snap`（帧差峰值吸附）；混音时 `build_sfx_plan` 自动吸附（`SFX_SNAP=0` 关）。素材变体放 `assets/sfx/library/<kind>/*.wav`。
- **IndexTTS 情绪配音**（本地 `E:\AI\engines\IndexTTS`，venv；模型 `checkpoints/` + `hf_cache/`）：
  - 分镜字段：`voice_ref`（5~15s 参考 wav）、`emotion`（angry/happy/sad/afraid/disgusted/melancholic/surprised/calm 或中文）、`emo_text`（自由文本，优先于 vector）、`laugh: true`（句尾哈哈哈+happy）、`lipsync:true`。
  - 本地：`storyboard.json` 顶层 `"tts_engine":"indextts"`（或 env `TTS_ENGINE=indextts`）→ `pro_local.py <proj> --stage tts` 自动按 `voice_ref` 分组批量合成（模型只加载一次）。
  - 单测：`python tts_indextts.py --ref refs/voice/qinyu.wav --text "..." --out a.wav --emotion angry`；`--laugh` 试笑声。
  - 输出已做 80ms 淡出 + 150ms 静音尾（48k mono），不会突然切断；不要再二次淡出。
  - 参考音色可用 `E:\LQD2.2.8\TTS\aigc\model\ref-audio\默认\`（秦禹=砂金/齐麟=卢卡/李司长=罗刹/老三=刃/旁白=云溪）。
- DSW 接入说明：`DSW/CLAUDE_TASK_2026-12-16_audio-indextts.md`。

---

## 附：2026-12-18 起的分镜前置阶段（shuohao-skills + h3drama）

- 小说改编先跑 `skills/shuohao/` 的 `novel-outline → novel-characters / novel-art / novel-script → novel-staging → novel-storyboard`（分镜 18 道质量门：节拍认领、2–5 秒切、H3 提示词逐字对账、禁角色名、构图量化字段）。
- 分镜产出 `storyboard.json` 后用 `app/tools/h3drama/storyboard_bridge.py` 转成 `shots_spec_bridge.json` + `assets_spec_bridge.json`，过 `spec_gate.py` 硬门禁（画面左/右、轴线、承接、枪口指向、人群差异、禁穿模、因果 cause）。
- 画面与视频：krea2 关键帧（`assets_batch.py`）→ MiniMax H3 视频（`h3_run.py`，480×864 24fps 原生带声音）→ `assemble.py` 拼接。
- 完整说明：`docs/guides/novel-to-video-pipeline.md`、`docs/pipelines/P7-h3drama.md`、`docs/guides/shuohao-storyboard-integration.md`。


---

## 更新 2026-12-18 22:30 · h3drama v6（写实漫剧·专业流程，用户锁定版）

> 规则全文：`app/tools/h3drama/PIPELINE_RULES.md`（R1–R11，锁定不可跳过/擅改）
> 白话流程：`docs/pipelines/P8-h3drama-v6-白话版.md`；技术版：`docs/pipelines/P8-h3drama-v6.md`

**流程（固定）**：plan → scenes → props → quads_ref → prompts → video(Ref2V) → assemble

- **分工**：shuohao(7 skill) 只管 大纲/角色/场景/道具/剧本/站位/分镜 + 提示词/关键词/门禁；出图=krea2，出视频=H3 参考生视频。
- **画风**：全流程写实电影感；prompt 禁用「国漫/2D/二次元/动漫」字样。
- **资产图**：
  - 定妆图 `charrefs/sheet01-07.png`（krea2 双采，写实四视图）
  - 场景图 `sceneviews/S0x_{front,side,far}.png`（4 场景×3=12，无人无字；**同场景同图**，sceneIndex→S0x 不重出）
  - 道具图 `props/P0x_<名>.png`（白底、无人无手）
- **四宫格（quads_ref/）**：`v6_quad_ref.py`，krea2 双图编辑（api05_double）：图1=该场景 front；图2=设定参考板（上排出场角色定妆图横拼 + 下排该段道具图）。
  - 四格 = 一段分镜的 4 个**独立**关键帧：景别至少含 远景/全景+特写+中景；机位/朝向不同；站位按 blocking；角色固定；场景统一；
  - 禁止：两格雷同、一图切两半、跨格延续、格内 P01–P04 编号文字；只用于推提示词，不进成片、不管竖屏。
  - 兜底：4 格分开生成（05 单图编辑）→ 代码拼 2×2 加黑线。
- **提示词（prompts_v6.json）**：LLM（LiteLLM :4000 pipe-brain=M4；max_tokens 4000~12000；空 content+finish=length → 轮换 pipe-fast/mm-m4/mm-deepseek）；输入=quads_plan 四格 + 原 h3Prompt（台词/音效/时间）+ blocking。
- **视频（clips_ref2v/）**：`h3_ref2v_run.py`，模板 `templates/h3_ref2v_api.json`（`MiniMaxH3ReferenceToVideo`，`ref_images` 必须接线），480×864 24fps 带音频。
  - 每段参考图 = 出场角色定妆图(≤3) + 该场景 front/side/far + 该段道具图；prompt 头部自动加参考图说明；时长=段 cuts seconds 和 → `h3lib.length_for()`。
- **首帧彻底废弃**：不再生成 firstframes、不用 h3_seg_run.py/h3_i2v_api.json（旧首帧 I2V）；旧 `quads/`（纯文生图）作废。
- **不中断**：`v6_auto.py` watchdog（按产物齐全度补齐 ≤4 轮、单点 try/except、ComfyUI :8000 探活重启、模型轮换）。
- 脚本清单（`app/tools/h3drama/`）：`v6_run.py`(plan/scenes/prompts/spec/assemble) · `v6_assets.py`(scene_views/quad旧) · `v6_props.py` · `v6_quad_ref.py` · `h3_ref2v_run.py` · `v6_auto.py`。
