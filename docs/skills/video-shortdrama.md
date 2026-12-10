---
name: video-shortdrama
description: 短剧/短视频流水线（P4 · 全动态 · 约1分钟 · 带情绪多角色配音 · 紧凑节奏，类似红果短剧）。当用户说"做短剧/短视频/一分钟剧情/红果那种/全动态视频/剧情短视频/拍个短剧"时使用。必须交互式：需求→分镜(每镜≤5s)→角色+音色确认→关键帧→全镜图生视频→配音→合成渲染→质检→回写。
---

# 短剧短视频流水线（P4 · 全动态 · ~1 分钟）

> 引擎：**每镜都是图生视频**（不是静图运镜）：ComfyUI 写实底模 Juggernaut-XL-v9 + IP-Adapter FaceID 出关键帧 → **Wan2.1 I2V-14B(plain fp8) + lightx2v 4步** 把每一镜转成动态片段 → 多角色配音（IndexTTS 带情绪 / Edge 旁白）→ Remotion `ShotScene` 播 clip 拼接 + 烧字幕 → ffmpeg。
> 工程根：`E:\AutoVideo`；模型/下载/安装：`E:\AutoVideo\INSTALL.md`；方案：`PIPELINES.md`
> Python：`D:\APP\python\python.exe`（PS 里 `py` 会命中占位符，勿用）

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
| 节拍 | gap 260ms | **gap 180ms，紧凑** |
| 入口 | `make_video.py` 链 | **`tools/short_drama.py` 一条命令串全流程** |

## 步骤 0 · 采集需求

- 题材/一句话剧情、角色数（2~3 个最佳）、是否反转/钩子
- 时长：默认 ~60 秒（硬上限 90 秒）
- 画面方向：**默认横屏 16:9**（当前可跑）；若要**竖屏 9:16（红果标准）**见「竖屏须知」，需先加 Composition，属改造项
- 目录：`E:\AutoVideo\projects\shortdrama\<名>\ep01\`
- **若已有 series.json → 直接读，沿用角色/音色/画风**

## 步骤 0.5 · 文案 → 多条短剧 + 场景表（本流水线核心）

用户通常给**一整段文案/小说**，要拆成**多条独立一分钟短剧**，且**背景连贯、同一场景跨镜头一致**。

**0.5.1 机械拆分（脚本打底）**
```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\short_split.py 文案.txt --name <项目> --series <片名> --secs 60
```
生成 `projects\shortdrama\<项目>\series.json`（含 `locations` 场景表骨架）+ `ep01..epNN\shots.json` 骨架（按段落/字数在段落边界切，角色名“X：…”自动拆 speaker）。

**0.5.2 AI 语义加工（必做，脚本做不到连贯）**
1. **连贯性**：检查每集是否自身完整（起→冲突→钩子），过长/过短就手动并/拆集；一条文案默认按 `ceil(字数/(60*4.2*0.85))` 集，但**以剧情节点为准**，宁可少切。
2. **场景表 locations（背景连贯的关键）**：把全片出现的地点归并成若干 `loc-N`，每个写：
   ```json
   "loc-rain-street": { "env": "rainy night street, neon reflections, wet asphalt, cinematic", "seed": 204815, "palette": "冷蓝+霓虹暖光" }
   ```
   **同一地点只登记一次**；所有发生在该地点的镜头 `scene` 都填同一个 `loc-*` → 出图时自动套同 env 前缀 + 同 seed，背景就一致了（`short_drama` 已实现）。
3. **人物**：`characters` 里补外貌 + ref_images（FaceID 锁脸）+ voice（带语气）。
4. **细化分镜**：每集 `shots.json` 把段落拆成 ≤5s/镜，补 `visual`(英文) + `i2v_prompt`(中文运动) + `scene` 标签。

> 说明：背景“像素级一致”更强做法是**每个 location 先出一张背景 plate**，再在其上局部重绘人物；本流水线默认用“同 env+同 seed”近似，够用且省时。需要更强一致性再上 plate。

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
| `scene` | ✅ | 场景标签（对应 series.json 的 `locations` 键，如 `loc-rain-street`）；**同地点必须同 scene，保证背景一致** |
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
D:\APP\python\python.exe E:\AutoVideo\tools\voice_sample.py --voice it_march7 --text "快走……别管我。"
```
⚠️ IndexTTS 与 SD/ComfyUI 都吃 8G 显存，必须串行（脚本已按阶段串行）。

## 步骤 3 · 角色参考图（锁脸，可选但强烈建议）

```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\sd_charref.py E:\AutoVideo\projects\shortdrama\<名> --only 陈默
```
产出 `ref\<名>-face.png` 并写进 series.json 的 ref_images。**先看性别/年龄对不对**再继续。没有 ref 也能跑（角色镜头退化为 plain txt2img，但跨镜脸会飘）。

## 步骤 4 · 一条命令跑全流程

```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\short_drama.py E:\AutoVideo\projects\shortdrama\<名>\ep01\shots.json
```
内部依次：`tts_multi`（多角色配音→video.json，并回填 i2v_prompt/style/negative）→ `sd_gen --engine sdxl`（每镜关键帧，静帧阶段自动关 aimdo）→ `i2v_gen --all`（**所有镜头**转动态，自动开 aimdo）→ `make_video --no-tts --align` → `qc`。

分阶段/局部重跑：
```powershell
... short_drama.py <shots.json> --stage tts|stills|i2v|render|qc
... short_drama.py <shots.json> --stage i2v --only 3,5 --force
```
**关3→关4（先样图再全量）**：先 `--stage tts`，再只出 1 张样例图 `sd_gen --engine sdxl --only <代表镜>` 给用户确认；确认后再 `--stage stills` 全量关键帧，然后 `--stage i2v --only 1,2` 看 2 镜样片（动态/人脸），都 OK 才整片 i2v（否则整片重转很费时）。

## 步骤 5 · 质检 + 交付

看 `out\qc-sheet.png` 抽帧；确认后只给路径：
```
E:\AutoVideo\projects\shortdrama\<名>\ep01\out\final.mp4  （约 1 分钟 / 13 镜 / xxMB）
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
- **手部近景别当主角**（掏米/握刀特写 SDXL 会崩，FaceDetailer 救不回）→ 中景/半身/遮挡。
- **脸部大特写做 i2v 会眨眼闪烁/脸变形** → 人脸特写镜头尽量短、动作小，或改中景；环境/中景最稳。
- **两套 ComfyUI 模式不能共用**：静帧关 aimdo（`--disable-dynamic-vram`），i2v 开 aimdo；`short_drama.py` 已自动切换，别手动并行。

## 资源纪律（8G 强制）
`配置 → 配音(TTS) → 关键帧(SDXL) → 图生视频(Wan) → 渲染`，严格串行。每步结束 `tools\cleanup.py`；异常中断先清理 ComfyUI/TTS 进程再重试。i2v 全片耗时 ≈ 镜数 × ~3.8 分钟，13 镜约 50 分钟，务必先样片再整片。

## 省 token 纪律（DeepSeek 计费，强制）
- 不开 auto 权限模式（项目 `.claude\settings.json` 已关）。
- 不派子代理/不用后台任务跑脚本。
- 命令输出收窄（`| tail`），局部重跑用 `--only`；别 `cat` 整份 shots/video/cues。
- 抽帧复核只看 `qc-sheet.png` 一张。
