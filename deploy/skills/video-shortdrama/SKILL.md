---
name: video-shortdrama
description: 短剧/短视频流水线（P4 · 全动态 · 约1分钟 · 带情绪多角色配音 · 紧凑节奏，类似红果短剧）。当用户说"做短剧/短视频/一分钟剧情/红果那种/全动态视频/剧情短视频/拍个短剧"时使用。必须交互式：需求→分镜(每镜≤5s)→角色+音色确认→关键帧→全镜图生视频→口型同步→超分→合成渲染→质检→回写。
---

# 短剧短视频流水线（P4 · 全动态 · ~1 分钟）

> 引擎：**每镜都是图生视频**（不是静图运镜）：ComfyUI 写实底模 Juggernaut-XL-v9 + IP-Adapter FaceID 出关键帧 → **Wan2.2 TI2V-5B fp16 + Wan22-Turbo 4步**（1280×704 / 24fps）把每一镜转成动态片段 → 多角色配音（IndexTTS 带情绪 / Edge 旁白）→ **LatentSync 1.6（512）重绘嘴型** → **Real-ESRGAN x4plus 重建到 1080p** → Remotion `ShotScene` 播 clip 拼接（换景闪白 + 声音跨切点）+ 烧字幕 → ffmpeg。
> 工程根：`E:\AutoVideo`；模型/下载/安装：`E:\AutoVideo\INSTALL.md`；方案：`PIPELINES.md`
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
| `i2v_prompt` | ✅ | **中文运动描述（本流水线核心）**：谁/怎么动/情绪落到微表情。按 Seedance 短剧写法：一镜一个主动作 + 可画的微表情，≤80 字；不要写成连续剧式多段。运镜由 `camera_moves.py` 自动补，环境/光/服装/口型由 `seedance_prompt.py` 自动补 |
| `on_screen` | 建议 | 这一镜画面是谁（旁白拍角色时填角色名，才锁脸/套外貌） |
| `scene` | ✅ | 场景标签（对应 series.json 的 `locations` 键，如 `loc-rain-street`）；**同地点必须同 scene，保证背景一致**；**换 scene 的那一刀会自动闪白**（同 scene 的正反打保持硬切，别乱填） |
| `cast` | 可选 | 这一镜出场角色列表；不写就取 `on_screen`/`speaker`。**决定哪些 `wardrobe` 被拼进 prompt** |
| `lip` | 可选 | `false` = 这一镜不跑口型（空镜、纯环境背影、后脑勺）。默认 true；没嘴的镜头跑 MuseTalk 纯属浪费时间 |
| `camera` | 可选 | 兜底运镜（有 clip 时以 i2v 为准） |

**分镜表先列给用户确认**（镜数/预计时长/每镜一句话）。

## 步骤 1.5 · 提示词体检（Seedance 短剧写法）

写完 shots.json 先跑体检，再进 TTS/出图：

```bash
python tools/seedance_prompt.py --check <ep01>/shots.json
```

它按 Seedance 2.0 短剧样例的五条规则检查并拼出最终 i2v 提示词：

1. **顺序**：风格 → 景别 → 人物/服装 → 动作 → 环境/光 → 运镜 → 口型 → 画质锚点；
2. **一致性**：`人物面部、发型和服装与首帧完全一致`，服装取 `series.json` 的 `wardrobe`（具体单品）；
   双人镜分别写两人服装；
3. **口型**：有台词的镜头自动加 `开口说“台词”，口型自然，表情随台词变化`；
4. **可画**：情绪必须落到微表情/动作，禁止「氛围感、高级感」这类抽象词；
5. **文字道具**：文件/档案/招牌要读内容时，写「只需看清大字/印章，不要密集小字」。

体检会报：台词 >30 字、缺 `i2v_prompt`、没有动作动词、缺 `scene`/`locations`、i2v_prompt >80 字、
文字道具没写「不要密集小字」。这些 warning 不阻塞，但**建议在批量 TTS 前改掉**。
`i2v_gen.py` 默认已接入这套提示词（`--prompt-style plain` 可退回旧拼法）。

没填 `cast` 但动作里明明有人的镜头，可先 dry-run 再补：

```bash
python tools/seedance_prompt.py --infer-cast <ep01>/shots.json          # 只看会补哪几镜
python tools/seedance_prompt.py --infer-cast <ep01>/shots.json --apply  # 只补缺失的 cast/on_screen
```

它只看 `i2v_prompt`/`visual`，不拿旁白里的名字硬套（否则袋子特写会被当成人像）。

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
内部依次：`tts_multi`（多角色配音→video.json，并回填 i2v_prompt/style/negative/wardrobe）→ `sd_gen --engine sdxl`（每镜关键帧，静帧阶段自动关 aimdo）→ `i2v_gen --all`（**所有镜头**转动态，自动开 aimdo）→ `lipsync`（LatentSync 重绘嘴型，先杀 ComfyUI 腾显存）→ `face_gfpgan`（GFPGANv1.4 整帧重建，根治嘴糊）→ **默认跳过 upscale，直接渲染 720p 预览** → `make_video --no-tts --align` → `qc`。

**画质模式（2026-12 起）**
- 默认 `--preview`：跳过超分，Remotion 按 `--scale 0.666667` 出 1280×720。63 秒整集约 **1 小时**。
- `--final`：RealESRGAN 超分到 1920×1080 再渲染，交付用；19 镜约 +1 小时（torch 整帧引擎）。
- 超分默认走 `--engine torch`：直接加载权重整帧 FP16 推理 + GPU area 缩放，A10 实测 **2.0~2.6 秒/帧**（旧 ComfyUI tile 约 5.2 秒/帧）。`--batch 1` 最快也最省显存（约 8 GB），调大 batch 不提速。想走 ComfyUI 用 `--engine esrgan`。
- 只重渲染：`--stage render --preview` 或 `--stage render --final`。

分阶段/局部重跑：
```powershell
... short_drama.py <shots.json> --stage tts|stills|i2v|lipsync|face|upscale|render|qc
... short_drama.py <shots.json> --stage i2v --only 3,5 --force
... short_drama.py <shots.json> --stage lipsync --only 3,5 --force
... short_drama.py <shots.json> --stage face --only 2,3,5 --face-engine gfpgan
```

> ⚠️ **`lipsync` → `face` → `upscale` 顺序不能反**：MuseTalk v15 的嘴部贴图**固定 256×256**，先超分（或先 face）再贴嘴等于把糊盖回 1080p。正确是 lipsync 定嘴 → face 用 GFPGAN 整帧补锐嘴 → upscale 放大。`--stage all` 已按此顺序串联。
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

## 步骤 4.6 · 清晰度（嘴糊根治：face_gfpgan 重建 + 超分）

**"人物对口型但嘴巴模糊"的根因：i2v 只有 832×480 + MuseTalk 贴图固定 256×256。**
根治分两步，且都必须放在 lipsync 之后：

**① face 阶段（默认 engine=gfpgan，~0.7s/帧）：整帧重建人脸，把 256 嘴糊补锐。**
```powershell
# 用 SD WebUI 的 python 跑（装了 gfpgan + insightface + torch）
E:\sd-webui-aki-v4.10\python\python.exe E:\AutoVideo\tools\face_gfpgan.py <video.json> --only 2,3,5 --blend 0.7
# 或直接走总编排： short_drama.py <shots.json> --stage face
```
- 原理：insightface SCRFD 检测 → 5 点仿射对齐 512 → GFPGANv1.4 重建 → 逆变换羽化贴回整帧。
  RealESRGAN 只是放大造不出唇纹，**GFPGAN 才是真正补嘴部细节那一步**。
- `blend 0.7`（修复脸×原脸融合）：1.0 最锐但磨皮/塑料感重，0.7 锐度与皮肤纹理平衡。实测嘴部清晰度 4→7.5，无重影变形、身份一致。
- 依赖：`pip install gfpgan basicsr`（basicsr 需 patch `functional_tensor`→`functional`）+ insightface + `GFPGANv1.4.pth` 放 `<SD_HOME>/models/GFPGAN/`。检测用 insightface，**不下载** facexlib retinaface/parsenet。

**② upscale 阶段：把重建后的整帧放大到 1080p。**
```powershell
python tools/upscale.py projects/shortdrama/<名>/ep01/video.json --only 3,5
```

- 默认引擎 `torch`：本机直接加载 `RealESRGAN_x4plus.pth`，整帧 FP16 推理，再用 GPU `area` 缩到 1920×1080；不经过 ComfyUI，也不占用 tile 推理的额外开销。torch/basicsr 不可用时自动回退 `esrgan`（ComfyUI）。
- 备选 `--engine ffmpeg`：lanczos + 轻锐化，秒级但细节软，只适合赶时间的预览。
- 流程：抽帧 → 整帧超分 → GPU 降到目标尺寸 → PNG 序列回编码 `libx264 -crf 16`，原地覆盖 `clip`。
- 跑完写 `upscaled: true` + `upscaleModel`；已超分的镜头不会再跑（要重跑加 `--force`）。
- 耗时：Wan2.2 源 1280×704，A10 实测 **2.0~2.6 秒/帧**，100 帧镜头 ≈ 4~5 分钟；19 镜约 1 小时。默认 `--batch 1` 即可，调大 batch 不提速且更吃显存（batch 4 峰值约 20 GB）。

> 别指望超分救回错误的结构（手指、歪脸）——它只恢复细节和锐度。手部崩了的镜头还是得重出。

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

`配置 → 配音(TTS) → 关键帧(SDXL) → 图生视频(Wan) → 口型(MuseTalk) → 超分(RealESRGAN) → 渲染`，严格串行。

单张 GPU 上这个顺序是**依赖关系**决定的（后一步要吃前一步的产物），GPU 阶段 CPU 占用低是正常的，不是没利用好机器；实测超分时 GPU 100%、CPU 15%、显存 4.5/23G。真正能重叠的只有「本集的渲染/字幕/sfx/QC」（CPU）和「下一集的 i2v/lipsync」（GPU），即跨集流水；单集内强行并行只会抢显存。

每步结束 `tools\cleanup.py`；异常中断先清理 ComfyUI / MuseTalk / TTS 进程再重试。

**Linux 部署注意**
- Remotion 自带 chrome-headless-shell 需要 NSS 库；若报 `libnspr4.so` 缺失，运行时加 `LD_LIBRARY_PATH=/etc/dsw/runtime/dynamic_libs/lib`（本机库已就位）。
- `make_video.py` / `tts_block.py` 不再强依赖 `USERPROFILE`；ASR 环境用 `ASR_PY=/path/to/python` 指定。

耗时估算（RTX 4060 8G 实测）：i2v ≈ 3.1~3.3 分钟/镜（13 镜约 45 分钟）；MuseTalk ≈ 55 秒/镜（5 镜约 5 分钟）；超分 ≈ 3.6 秒/帧，3.5 秒镜头 ≈ 6 分钟/镜（13 镜约 70 分钟）。**务必先 6 镜样片再整片。**

## 省 token 纪律（DeepSeek 计费，强制）
- 不开 auto 权限模式（项目 `.claude\settings.json` 已关）。
- 不派子代理/不用后台任务跑脚本。
- 命令输出收窄（`| tail`），局部重跑用 `--only`；别 `cat` 整份 shots/video/cues。
- 抽帧复核只看 `qc-sheet.png` 一张。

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
预览：tts → stills → facestill → i2v → lipsync → face → render(720p) → sfx → qc
成片：同上，但在 face 后加 upscale(1080p)，render 按 1:1 输出
```
- 逐帧修脸仅在特写仍糊时用：`--per-frame-face`（当次 +30min/镜）
- 超分默认 torch 整帧引擎，`--batch` 保持 1；`--fast-upscale` 需要本机已装 `RealESRGAN_x4plus_anime_6B.pth`（当前只有 x2/x4plus）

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

2) **超分引擎演进（历史记录，2026-12-14 已被 torch 引擎取代）**
   - 早期逐帧 ERSGAN：7 秒/帧 → 15 分钟/镜；后来用 ffmpeg lanczos 兜底（1 秒/镜，但细节软）。
   - 现在默认 `upscale.py --engine torch`：整帧 FP16 推理，**2.0~2.6 秒/帧**，质量等同 RealESRGAN 原版（无 tile 拼接感）。
   - `--engine ffmpeg` 仅保留给“先出一个能看的预览”；`--engine esrgan` 保留兼容旧环境。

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
