---
name: video-intro
description: 内容介绍/讲解/汇报/产品介绍/课程类视频流水线（动态 PPT 风格）。当用户说"做个介绍视频/讲解视频/汇报视频/产品介绍/课程视频/PPT 风格视频"时使用。必须交互式确认：需求→文本来源→（如需）模型→样片→批量生成。
---

# 内容介绍视频流水线（P1 · 动态 PPT 风格）

> 引擎：Remotion 逐帧渲染 + 本地 GPT-SoVITS 配音 + ffmpeg 烧字幕。**零 API 费用**。
> 工程根目录：`E:\AutoVideo`；详细文档：`E:\AutoVideo\PIPELINES.md`；**安装/模型下载：`E:\AutoVideo\INSTALL.md`**
> Python：`D:\APP\python\python.exe`（PowerShell 里 `py` 会命中占位符，勿用）

**硬性规则：以下 6 步必须逐步停下来等用户确认，不得跳步、不得把"没回复"当默认同意。**
**交付只给本地路径，不要用消息工具发送视频文件。**

## 步骤 0 · 采集需求（AskUserQuestion）

一次性收集：

| 参数 | 说明 | 默认 |
|---|---|---|
| topic | 视频主题 | — |
| audience | 目标受众 | 泛技术/业务人员 |
| style | 视觉风格：`flat`（浅色扁平）/ `dark`（暗色科技） | flat |
| duration | 目标时长（分钟） | 2 |
| resolution | 1920x1080（B站横屏） | 1920x1080 |
| output_dir | 输出目录，默认 `E:\AutoVideo\projects\intro\<slug>` | — |

## 步骤 1 · 文本来源

问用户：**「你自己提供完整文案，还是我按主题生成？」**

- 用户提供 → 直接用；过长先做压缩，把压缩稿给用户确认。
- 由你生成 → 先输出**大纲 + 分镜表**（每幕：类型/标题/要点/口播稿），确认后再写配置。
- 单句口播建议 ≤ 30 字（字幕会按 16 字切成单行）。

## 步骤 2 · 配音引擎选择（Edge-TTS 与 IndexTTS 都要摆出来让用户选）

- **画面**：本流水线不用 SD，纯 Remotion 绘制 → 无需选模型。
- **配音**：读 `E:\AutoVideo\tools\models.json` 的 `voice_engine_guide` 和 `voices`，**把 Edge-TTS 和 IndexTTS-2.5 两个引擎一起列出**，按本片场景给推荐，再用 AskUserQuestion 让用户拍板。**不许自己选一个就直接跑。**

| 引擎 | 成本 / 显存 | 启动 | 强项 | 弱项 |
|---|---|---|---|---|
| **Edge-TTS** | 免费 / **0**（云端，不起本地进程） | 秒级 | 正式旁白、长文案、跨集稳定、快出片 | 不能克隆，情绪平，角色辨识度一般 |
| **IndexTTS-2.5** | 本地免费 / **约 5~6G 显存** | 起服务 **30~90 秒**（首次更久） | 零样本克隆、情绪强度可调、语速/时长可控 | 吃显存，必须与渲染错开；逐句串行，比 Edge 慢 |

**按场景给推荐**（推荐项给 Edge 音色，同时把 IndexTTS 作为进阶选项一并列出）：

| 场景 | 推荐（Edge） | 进阶选项（IndexTTS） |
|---|---|---|
| 产品介绍 / 发布会 / 汇报 | `edge:zh-CN-YunyangNeural` 云扬（新闻播报腔，正式） | `it_narrator_m` 云溪解说（更有情绪） |
| 课程 / 知识讲解 / 培训 | `edge:zh-CN-YunjianNeural` 云健（解说） | `it_narrator_f` 静静（女声讲解） |
| 品牌片 / 温柔叙事 | `edge:zh-CN-XiaoxiaoNeural` 晓晓 | `it_march7` 三月七（年轻女声） |
| 工业 / 金融 / 权威感 | `edge:zh-CN-YunyangNeural` 云扬 | `it_zhongli` 钟离（成熟男低音） |
| 客户指定"像某个真人" | ——（做不到） | IndexTTS 零样本克隆，需 10 秒以上参考音频 |

**全量音色清单**（先定引擎，再定音色）：

- **Edge**：`edge:zh-CN-YunjianNeural` 云健 / `edge:zh-CN-YunyangNeural` 云扬 / `edge:zh-CN-XiaoxiaoNeural` 晓晓 / `edge:zh-CN-XiaoyiNeural` 晓伊 / `edge:zh-CN-YunxiNeural` 云希 / `edge:zh-CN-liaoning-XiaobeiNeural` 晓北
- **IndexTTS**：`it_narrator_m` 云溪解说 / `it_narrator_f` 静静 / `it_zhongli` 钟离 / `it_kafka` 卡芙卡 / `it_march7` 三月七

**本流水线只有旁白、没有角色台词**，所以推荐一律先给 2~3 个 Edge 音色（零显存、秒级、长文案稳）；用户说"要真人感 / 要情绪 / 指定声线 / 客户听腻了播音腔"再起 IndexTTS。GPT-SoVITS 只在**本系列以前用过某个克隆音色、必须保持一致**时才提。

生成单条样片试听：

```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\voice_sample.py --voice edge:zh-CN-YunyangNeural
```

## 步骤 2.5 · 音色对比（强制关卡）

**同一句话，按引擎分组出多版，让用户直接挑。**

按步骤 2 用户选定的方向跑：**选了 Edge 就只出 Edge 全音色**（免费、秒级、零显存）；**选了 IndexTTS 或还没定，就一次跑完 Edge + IndexTTS**（只启一次 IndexTTS 服务，最省）：

```powershell
# 第一轮：Edge 全音色（默认，零显存）
D:\APP\python\python.exe E:\AutoVideo\tools\voice_compare.py `
  --text "<片中最有代表性的一句台词/旁白>" --engine edge

# 用户要克隆音色：Edge + IndexTTS 一起出（会起 IndexTTS，占 5~6G 显存）
D:\APP\python\python.exe E:\AutoVideo\tools\voice_compare.py `
  --text "<同一句>" --engine edge,indextts
```

`voice_compare.py` 跑完会自动关掉 IndexTTS。若显存吃紧，也可以只比 IndexTTS：`--engine indextts`。

产出 `E:\AutoVideo\out\voice-samples\<voice>.wav` + 按引擎分组的时长表，把路径和时长一并给用户。
用户选定后写入配置的 `voice`；Edge 音色可直接写 `edge:zh-CN-XXXNeural`，也可用预设名 `edge_yunjian` 等。

**不满意时**：给出建议（换音色 / 换引擎 / 调 speed 0.85~1.05），再出一轮。每轮只改一个变量。

## 步骤 3 · 写配置 + 样片（10 秒试渲染）

在 `projects\intro\<slug>\video.json` 写 2~3 幕，先做试渲染：

```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\make_video.py E:\AutoVideo\projects\intro\<slug>\video.json --limit 2
```

把 `out\final.mp4` 路径与抽帧 `out\qc-sheet.png` 给用户看，**等确认风格/字号/配色**。

`--limit N` 只跑前 N 幕：TTS 只给这 N 幕配音，`props`/字幕/成片也都只含这 N 幕，看到的就是最终成片的开头。
需要改风格时只改 `E:\AutoVideo\src\theme.ts`（暗色）或 `src\flat\theme.ts`（扁平）；字幕每行字数改配置里的 `subtitle.max_chars`（默认 16）。

## 步骤 3.5 · 可选：真动态英雄镜头（i2v）

> 说明：P1 为 **纯 Remotion 图形、不出图**，因此不涉及 SD / ComfyUI 出图后端。本节仅在你想让片头/片尾有一段真动态背景时使用（基于 i2v，不是出图）。

本流水线默认是纯 Remotion 图形、不出图、不用 i2v。**只有**片头/片尾想要一段真动态背景（云飘、光影流动、镜头推进）时才用；正文的图表/要点仍是 Remotion 图形。

1. 准备一张图放到 `public/images/<slug>/hero.png`，加一幕 scene `type: "image"`（或 `"shot"`），`src` 指过去，底部留 190~210px 安全区。
2. 该幕加 `"i2v": true`（可选 `"i2v_prompt"` 写运动描述），然后：
```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\i2v_gen.py E:\AutoVideo\projects\intro\<slug>\video.json --only 1
```
3. **超分（转了 i2v 就必须做）**：i2v 只有 832×480，不超分这段动态背景会明显比 Remotion 绘制的图形糊：
```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\upscale.py E:\AutoVideo\projects\intro\<slug>\video.json --only 1
```
模型 `RealESRGAN_x4plus.pth` 走 ComfyUI，本机已在 `E:\sd-webui-aki-v4.10\models\RealESRGAN`（经 `extra_model_paths.yaml` 共享，无需下载）；约 3.6 秒/帧（3.5 秒镜头 ≈ 6 分钟），原地覆盖 `clip` 到 1920×1080。
4. 生成后该幕多出 `clip` / `clipFrames`，Remotion 自动播 `<OffthreadVideo>`；照常跑步骤 4 渲染，无需改代码。

引擎已内置：**Wan2.1 I2V-14B-480P 普通 fp8 + lightx2v 4 步蒸馏**（832×480，steps 4 / cfg 1.0 / shift 8.0，自动启停 ComfyUI，约 3.8 分钟/镜头）。
⚠️ **8G 卡 + comfy-aimdo 绝对禁用 `_scaled` 权重**（画面全花）；i2v 与 IndexTTS 也要串行（都吃 8G 显存），所以**先配音、再 i2v、最后渲染**。
⚠️ i2v 要 aimdo 开（`main.py` 不加 `--disable-dynamic-vram`）；SDXL 出图才关 aimdo。`i2v_gen.py` 自起自停。
🔴 若动态背景里有人脸，注意 **Wan I2V 近脸特写会眨眼闪烁**——英雄背景优先选环境/空镜（云、光、废墟、延时感），别用正脸特写。详细模型/下载见 `INSTALL.md`。

## 步骤 4 · 全量生成

```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\make_video.py E:\AutoVideo\projects\intro\<slug>\video.json --align
D:\APP\python\python.exe E:\AutoVideo\tools\qc.py E:\AutoVideo\projects\intro\<slug>\out\final.mp4
```

`--align` 用本地 whisper 做**逐词**强制对齐并把字幕换到**视频时间轴**；QC 输出时长/空白/贴边检查与拼版。
TTS 进程由脚本自动拉起并关闭，无需手工处理。

**字幕同步不变量（改配置时必须守住）**

`cues.json` 的幕间固定 150ms（`make_whiteboard.build_audio` 写死），而画面幕间是本配置的 `gap_ms`。
两者不等就会让字幕每幕落后 `gap_ms-150` 毫秒，且**线性累积**（本流水线 gap_ms=300 → 每幕 0.15s，10 幕即 1.5s）。

- `make_video.py` 的 `retime_to_video()` 会自动把 cues 重算到 `dur+gap_ms` 轴上，再用该轴写/对齐字幕 → **不要**改回用 `cues.json` 原始 `start` 写字幕。
- 因此**改 `gap_ms` 不需要重跑 TTS**：字幕会自动换轴，只有画面时长变。
- `align_srt.py` 必须同时收到 `gap_ms` 参数（`make_video.py` 已自动传），否则它会退回 150ms 旧轴，累积偏差重现。
- 抽检方法：`final.mp4` 时长应 ≈ 字幕末条结束时间 + `gap_ms`；不满足就是轴错了。

## 步骤 5 · 交付

只回复**本地路径** + 时长 + 镜头数 + 一句要点，例如：

```
E:\AutoVideo\projects\intro\demo\out\final.mp4  （2分10秒 / 8 幕 / 12MB）
```

## video.json 结构

```json
{
  "title": "...", "voice": "edge:zh-CN-YunjianNeural", "speed": 1.0, "fps": 30, "gap_ms": 300,
  "subtitle": { "font_size": 18, "margin_v": 42, "box": true },
  "scenes": [
    { "type": "ftitle", "narration": "...", "title": "...", "subtitle": "..." },
    { "type": "quad",    "narration": "...", "title": "...", "items": [{ "title": "", "desc": "", "color": "" }] },
    { "type": "flow",    "narration": "...", "title": "...", "steps": [{ "title": "", "desc": "" }] },
    { "type": "fbars",   "narration": "...", "title": "...", "unit": "%", "total": 100, "data": [{ "label": "", "value": 30, "color": "" }] },
    { "type": "timeline","narration": "...", "title": "...", "items": [{ "label": "", "desc": "" }] },
    { "type": "foutro",  "narration": "...", "title": "...", "cta": "..." }
  ]
}
```

暗色风格可用：`title` / `bullets` / `step` / `chart` / `compare` / `code` / `quote` / `outro`。

## 常见问题

| 现象 | 处理 |
|---|---|
| 渲染报 `durationInFrames missing` | 每个 scene 必须有 `durationInFrames`，由脚本自动算，改配置时别手删 |
| **字幕比语音慢、越往后越不同步** | 双时间轴问题：cues 幕间 150ms vs 画面 `gap_ms`。已由 `retime_to_video()` 修好；若复现，先确认 `--align` 是否传到了 `gap_ms`，再查字幕末条结束时间是否 ≈ 视频时长 − `gap_ms` |
| 幕内单条字幕偏早/偏晚 | 说明走的是按字数均分（未 `--align`）。加 `--align` 走逐词对齐；仍偏就查该幕 `cue-NN.wav` 是否静音或太短 |
| 字幕太长 | 改 `subtitle.max_chars`（默认 16，下限 4，改完不用重跑 TTS），或缩短 narration |
| `final.mp4` 被占用 | 脚本会重试 8 次，仍失败则输出 `final-new.mp4` |
| 风格不一致 | 只改 theme 文件，不要逐幕改内联样式 |

## 资源管理（强制）

本机 GPU 只有 **8G（RTX 4060 Laptop）**，而桌面环境（Chrome、微信、Windows 组件）平时就吃掉 4~6G。**IndexTTS 一旦起来，只剩不到 2G 给别的**。

**起 IndexTTS 之前先查空闲显存，不够就先让用户关掉浏览器等占显存的程序：**

```powershell
nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader
```

空闲显存 < 5G 时不要硬上 IndexTTS，改用 Edge，或先让用户关程序。

每完成一个吃 GPU 的步骤，立刻执行：

```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\cleanup.py
```

它会关掉残留的 GPT-SoVITS(`api.py`)、IndexTTS(`server.py`)、SD WebUI(`launch.py`)、Remotion 进程，并打印显存占用。

| 步骤 | 显存占用 | 谁来关 |
|---|---|---|
| Edge-TTS（配音、对比） | 0（云端） | 不用管 |
| IndexTTS 配音 / 对比 | 约 5~6G | `voice_sample.py` / `voice_compare.py` / `make_video.py` 自动 kill；中断时 `cleanup.py` |
| Remotion 渲染 | 0（CPU） | 渲染完进程自行退出；卡住用 `cleanup.py` |
| i2v 图生视频（`i2v_gen.py`，ComfyUI，仅步骤3.5选用） | 8G 显存 + 约 15.6G 内存 | `i2v_gen.py` 跑完自动 kill ComfyUI；中断时 `cleanup.py` |

**顺序固定：配音 →（可选 i2v）→ 渲染**，严禁并行；任何一步报错中断，先 cleanup 再重试。

## 省 token 纪律（DeepSeek 计费相关，强制）

本机 Claude Code 走本地路由：免费档失败会 **fallback 到 deepseek-flash**，所以**请求次数直接等于钱**。更糟的是 **auto 权限模式会给每一次工具调用额外发一次分类请求**（实测一次会话 50 次请求里 15 次是它，白烧 30%）。

- **不开 auto 权限模式**。项目 `.claude\settings.json` 已写 `CLAUDE_CODE_ENABLE_AUTO_MODE=0`；如果发现工具调用前有"正在检查"的提示，说明 auto 还开着，先让用户关掉再继续，不要带着 auto 跑完一整片。
- **不要为跑脚本派子代理、不要用后台任务**（Task、`run_in_background`、并行 agent）。每个子代理都会把上下文重发一遍，比直接跑贵得多。
- **命令输出必须收窄**：只放行摘要行（`| tail -n 20`），要局部重跑就用 `--limit N`；不要 `cat` 整份 `video.json`、`cues.json`、渲染日志。
- **一个步骤一个回合**：做完不要为了"确认没问题"把产物全读一遍。QC 只看 `qc-sheet.png` 一张图。
- 长片拆步跑，失败点重跑局部，不要整片重来。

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
