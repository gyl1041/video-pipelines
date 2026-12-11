---
name: video-science
description: 科普视频流水线（SD 出图为主 + Remotion 图解叠加）。当用户说"做个科普视频/讲清原理/为什么XXX/知识视频/机制拆解"时使用。必须交互式：需求→文本→SD 模型选择+样片确认→批量出图→配音渲染→质检。
---

# 科普视频流水线（P2 · 一句一画 + 图解）

> 引擎：**ComfyUI 出图（默认写实底模 Juggernaut-XL-v9）** + Remotion 叠加图解/数据 + 本地 TTS + ffmpeg。
> 工程根目录：`E:\AutoVideo`；模型清单：`E:\AutoVideo\tools\models.json`；**完整安装/模型下载地址：`E:\AutoVideo\INSTALL.md`**
> Python：`D:\APP\python\python.exe`
> 🎨 2026-12-10：用户反馈 animagine 类动漫底模"粗糙线条"，**写实题材/现代/末世默认改用 Juggernaut-XL-v9**（光滑细腻）；半写实 2.5D 靠 prompt + 抗线稿负词。出图服务须 `main.py --disable-dynamic-vram`（8G 开 aimdo 会色块/发黑）。

**硬性规则：7 步逐步确认，一次只做一步。交付只给本地路径。**

## 科学内容的三条底线

1. **一句一画**：每幕至少一张专属画面，禁止连续两幕纯文字。
2. **画面必须与字幕同义**：讲分裂就画分裂，不许用抽象色块糊弄。
3. **关键概念用矢量图解，不靠 SD 猜**：数字/箭头/流程/坐标 → Remotion 叠加层（`elements`）；SD 只负责氛围底图。

## 步骤 0 · 采集需求

topic / audience / duration（分钟）/ resolution / 风格（写实 `realistic`、2.5D `2.5d`、古风 `gufeng`、动漫 `anime`）/ output_dir。

## 步骤 1 · 文本来源

问：**「你提供文案，还是我按主题生成？」**
生成时先给**分镜表**：每幕 = 一句口播 + 画面描述 + 是否需要图解叠加。确认后再落地配置。

## 步骤 2 · SD 模型选择（必须给推荐）

读 `E:\AutoVideo\tools\models.json` 的 `sd_models`，按题材给 2~3 个候选并说明理由，例如：

| 场景 | 推荐 |
|---|---|
| **现代/末世/写实题材** | **Juggernaut-XL-v9（写实底模，最细腻，6.62GB，P2写实首选）** |
| 通用/2.5D | 黑暗寿司 2.5D v4.0（SD1.5，2.24GB，最快最稳，手部偏弱） |
| 古风/东方题材 | niji-v5 古风（2.03GB，最省显存） |
| 写实人像 | 麦橘写实 v7 / 林鹤写实（3.84GB，慢但质感最好） |
| 二次元 | niji 动漫古装 v2 |

默认：写实题材用 `Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors`（engine=sdxl，1216×704，steps 40，cfg 5.0，hires 1.5x/0.45）；2.5D 用 `黑暗寿司 2.5D 大颗寿司2.5D - v4.0_V4.0.safetensors`（896x504，steps 28，cfg 6.5，放大到 1920x1080）。下载地址见 `INSTALL.md` §5.1。

## 步骤 2.5 · 模型对比（强制关卡，不许跳过）

**一次出 2~3 个候选模型，让用户横向对比，而不是只给一个。**

> 写实题材默认把 `Juggernaut-XL_v9` 摆进候选（用户已确认写实底模才细腻，动漫底模"粗糙线条"）。下载见 `INSTALL.md` §5.1。

```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\preview_compare.py `
  --prompt "<本片最具代表性的一句画面>" `
  --models "Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors;黑暗寿司 2.5D 大颗寿司2.5D - v4.0_V4.0.safetensors;majicMIX realistic 麦橘写实_v7.safetensors"
```

产出 `E:\AutoVideo\out\preview\compare-sheet.png`（横向拼图）+ 各模型单张图，把路径给用户。

**用户不满意时的处理（必须做，不能只问"要不要换"）：**
1. 明确给出你的判断：是**风格不对**、**主体缺失**还是**画质不够**；
2. 给出 2~3 条具体改法（换哪个模型 / 加哪个 LoRA 及权重 / 改写哪段提示词 / 调整步数cfg）；
3. 按用户选择重出对比图，**最多 3 轮**；3 轮仍不满意就建议改走全 Remotion 图形方案。
4. 每轮只改一个变量，便于判断效果来源。

## 步骤 3 · 配音引擎与音色选择（Edge-TTS 与 IndexTTS 都要摆出来让用户选）

读 `E:\AutoVideo\tools\models.json` 的 `voice_engine_guide` 和 `voices`，**把两个引擎一起列出**，按本片题材给推荐，再用 AskUserQuestion 让用户拍板。**不许自己选一个就直接跑。**

| 引擎 | 成本 / 显存 | 启动 | 强项 | 弱项 |
|---|---|---|---|---|
| **Edge-TTS** | 免费 / **0**（云端，不起本地进程） | 秒级 | 讲解旁白、长文案、快出片 | 不能克隆，情绪平 |
| **IndexTTS-2.5** | 本地免费 / **约 5~6G 显存** | 起服务 **30~90 秒**（首次更久） | 纪录片感、情绪起伏、克隆指定声线 | 占显存，与 SD 绝不能同开；逐句串行，比 Edge 慢 |

**按题材给推荐**（推荐项给 Edge 音色，同时把 IndexTTS 作为进阶选项一并列出）：

| 题材 | 推荐（Edge） | 进阶选项（IndexTTS） |
|---|---|---|
| 一般科普 / 原理讲解 / 课程 | `edge:zh-CN-YunjianNeural` 云健（解说） | `it_narrator_m` 云溪解说 |
| 知识区投稿 / 新闻感 / 数据类 | `edge:zh-CN-YunyangNeural` 云扬（播报） | `it_zhongli` 钟离（男低音，显权威） |
| 温柔/自然/生命科学 | `edge:zh-CN-XiaoxiaoNeural` 晓晓 | `it_narrator_f` 静静（女声讲解） |
| 灾难 / 悬疑 / 宇宙 / 深海 | `edge:zh-CN-YunjianNeural`（降速 0.9） | `it_narrator_f` 静静（悬疑感最强） |

**全量音色清单**（先定引擎，再定音色）：

- **Edge**：`edge:zh-CN-YunjianNeural` 云健 / `edge:zh-CN-YunyangNeural` 云扬 / `edge:zh-CN-XiaoxiaoNeural` 晓晓 / `edge:zh-CN-XiaoyiNeural` 晓伊 / `edge:zh-CN-YunxiNeural` 云希 / `edge:zh-CN-liaoning-XiaobeiNeural` 晓北
- **IndexTTS**：`it_narrator_m` 云溪解说 / `it_narrator_f` 静静 / `it_zhongli` 钟离 / `it_kafka` 卡芙卡 / `it_march7` 三月七

**硬约束：8G 卡要留给 SD**。SD 出图阶段绝不能起 IndexTTS；配音放在出图之前（或出图全部结束后）做，两段之间必须 `cleanup.py`。

```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\voice_sample.py --voice edge:zh-CN-YunjianNeural --text "光进入大气层后，会撞上无数空气分子。"
```

## 步骤 3.5 · 音色对比（强制关卡）

**同一句、按引擎分组出多版，让用户直接挑。**

按步骤 3 用户选定的方向跑：**选了 Edge 就只出 Edge 全音色**（零显存、秒级）；**选了 IndexTTS 或还没定，就一次跑完 Edge + IndexTTS**：

```powershell
# 只比 Edge（零显存，出图阶段也能跑）
D:\APP\python\python.exe E:\AutoVideo\tools\voice_compare.py `
  --text "<本片最有代表性的一句旁白>" --engine edge

# Edge + IndexTTS 一起出（会起 IndexTTS，占 5~6G 显存）
D:\APP\python\python.exe E:\AutoVideo\tools\voice_compare.py `
  --text "<同一句>" --engine edge,indextts
```

⚠️ 出图阶段（SD 在跑）**不要**跑带 `indextts` 的对比，会 OOM。

产出 `E:\AutoVideo\out\voice-samples\<voice>.wav` + 分组时长表，把路径和时长一并给用户。
用户选定后写入 `video.json` 的 `voice`（写 `edge:zh-CN-XXXNeural` 或预设名）。

**不满意时**：给出建议（换音色 / 换引擎 / 调 speed 0.85~1.05），再出一轮，每轮只改一个变量。

## 步骤 4 · 样片确认（关键关卡）

先用**低步数**出 1~2 张代表镜头：

```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\preview_sample.py `
  --model "黑暗寿司 2.5D 大颗寿司2.5D - v4.0_V4.0.safetensors" `
  --prompt "sunlight entering earth atmosphere, volumetric rays, cinematic, no text" `
  --count 2
```

把 `E:\AutoVideo\out\preview\preview-01.png` 等路径给用户看，**等确认**。
用户不满意 → 换模型/改提示词/加 LoRA（`--lora 名称:权重`）再出一张，直到确认。
`preview_sample.py` 跑完会自动关闭 SD 释放显存。

## 步骤 5 · 批量出图 + 配音 + 渲染

先写 `projects\science\<slug>\video.json`（scenes 里带 `visual`，可选 `elements`），然后：

```powershell
# ① 全量出图（写实题材加 --engine sdxl 走 Juggernaut；默认 --backend auto：ComfyUI 在线即走 ComfyUI）
D:\APP\python\python.exe E:\AutoVideo\tools\sd_gen.py E:\AutoVideo\projects\science\<slug>\video.json --engine sdxl

# ② 配音 + 渲染 + 烧字幕（自动启停 TTS）
D:\APP\python\python.exe E:\AutoVideo\tools\make_video.py E:\AutoVideo\projects\science\<slug>\video.json --align

# ③ 质检
D:\APP\python\python.exe E:\AutoVideo\tools\qc.py E:\AutoVideo\projects\science\<slug>\out\final.mp4
```

**必须串行**：SD 与 TTS 都吃显存（8G），同时开会 OOM。两个脚本内部已保证"用完即关"。

## 步骤 5.5 · 图生视频增强（可选，i2v）

给**少数英雄镜头**把静态图变成真动态（云在飘、发丝/衣角在动、镜头真实推进），替代 Ken Burns 假运镜。**整片全转极慢，别贪，每片挑 3~6 个镜头即可。**

1. 在 `video.json` 给要动的镜头加 `"i2v": true`（可选 `"i2v_prompt"` 写运动描述，不写就用 `visual`）。
2. 先跑完步骤 5 的「①全量出图」，再把标记镜头转成动态：
```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\i2v_gen.py E:\AutoVideo\projects\science\<slug>\video.json --only 2,7,12
```
3. 完成后镜头会多出 `clip` / `clipFrames`，Remotion 自动改用 `<OffthreadVideo>` 播放；接着跑步骤 5 的「②配音+渲染、③质检」即可，**无需改任何代码**。

引擎已内置：**Wan2.1 I2V-14B-480P 普通 fp8 + lightx2v 4 步蒸馏**（832×480，steps 4 / cfg 1.0 / shift 8.0，约 3.8 分钟/镜头，自动启停 ComfyUI）。
⚠️ **8G 卡 + comfy-aimdo 绝对禁用 `_scaled` 权重**（`*_fp8_scaled.safetensors` 会让画面全花屏），只能普通 `fp8_e4m3fn` 或 GGUF；i2v 与 SD / TTS 严格串行（都吃 8G 显存）。
⚠️ 服务参数相反：i2v 要 aimdo 开（不加 `--disable-dynamic-vram`），SD 出图要关；`i2v_gen.py` 自起自停。
🔴 **别转 i2v 的镜头**：**脸部大特写会眨眼闪烁/脸变形**（用静帧或极小动作）；手部近景也别转。环境/中景/全景最稳。

## 步骤 5.6 · i2v 镜头超分（转了 i2v 就必须做）

**i2v 只有 832×480，静帧是 1920×1080。**不超分，动态镜头在成片里会比静态镜头明显糊一档，一眼看出画质跳变。

```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\upscale.py E:\AutoVideo\projects\science\<slug>\video.json --only 2,7,12
```

- 模型 `RealESRGAN_x4plus.pth`，走 ComfyUI `UpscaleModelLoader`；本机已在 `E:\sd-webui-aki-v4.10\models\RealESRGAN`，经 `extra_model_paths.yaml` 共享，**无需下载**。
- 抽帧 → `ImageUpscaleWithModel` → `ImageScale(lanczos, 1920×1080)` → 回编码 `libx264 -crf 16`，覆盖 `clip`，写 `upscaled: true`。
- 约 3.6 秒/帧（8G 卡实测），3.5 秒镜头 ≈ 6 分钟。**超分只恢复细节，救不回结构错误。**

## 步骤 6 · 抽帧复核

读 `out\qc-sheet.png`，逐帧确认：图解位置是否遮挡、有无文字乱码、字幕是否压住内容。有问题只重跑对应镜头的 `sd_gen --only N`。

## 步骤 7 · 交付

只给路径 + 时长 + 幕数。

## 图解叠加（elements）写法

```json
"elements": [
  { "kind": "label",  "text": "空气分子", "x": 0.62, "y": 0.35, "color": "#22D3A6" },
  { "kind": "num",    "text": "450", "unit": "nm", "x": 0.28, "y": 0.3, "color": "#4F8CFF" },
  { "kind": "arrow",  "x1": 0.5, "y1": 0.62, "x2": 0.62, "y2": 0.44, "color": "#FF6B35" },
  { "kind": "bar",    "label": "散射强度", "value": 100, "max": 100, "x": 0.14, "y": 0.56, "w": 1380 },
  { "kind": "rays",   "x": 0.5, "y": 0.5, "n": 8, "a0": -165, "a1": 25, "len": 0.42, "color": "#4F8CFF" },
  { "kind": "particles", "x": 0.5, "y": 0.5, "count": 14, "spread": 130 }
]
```

## 常见问题

| 现象 | 处理 |
|---|---|
| SD 出图带文字/印章 | 负面词加 `text, watermark, seal`；仍不行就用 Remotion 图形替代 |
| 画面与文案不匹配 | 改写 `visual`：写清主体+动作+景别+光线，别用抽象词 |
| 显存不足 | 确认没有残留进程：`Get-CimInstance Win32_Process \| ? {$_.CommandLine -match 'launch.py\|api.py\|IndexTTS.*server.py'}` |
| 风格漂移 | 整片锁定同一模型 + 统一 prompt 前缀（见 `style` 字段） |
| i2v 片段画面全花 | 用了 `_scaled` 权重。8G+aimdo 只能普通 `fp8_e4m3fn`；`i2v_gen.py` 默认已选对，别手改 |
| i2v 太慢 | 只转英雄镜头（`--only`），别整片全转；单镜头已封顶 81 帧(~5s) |
| i2v 人脸特写眨眼闪烁/脸变形 | Wan I2V 对近脸特写的通病；脸部特写别转，用静帧或极小动作 |
| 出图色块/发黑/重影 | SD 服务没加 `--disable-dynamic-vram`（aimdo 开导致），关掉重起 |
| 手部近景手指融合 | SDXL 对超大近景孤立手也会崩；构图让手在中景/半身/有遮挡，别当主角 |
| **i2v 镜头比静帧糊一档** | i2v 只有 832×480。跑 `upscale.py --only <i2v镜号>` 重建到 1080p（见步骤 5.6） |
| **反复出现的人物衣服/配饰不一致** | 给该人物在 `video.json` 或角色表里写 `wardrobe`（FaceID 只锁脸不锁衣服，服装必须每镜显式拼进 prompt） |
| 镜头切换生硬 | `video.json` 加 `"overlap_ms": 150` 做声音跨切点（音频会被拎成独立轨），换 `scene` 标签的那一刀会自动闪白 |

## 资源管理（强制）

本机 GPU 只有 **8G（RTX 4060 Laptop）**，桌面环境（Chrome、微信、Windows 组件）平时就占 4~6G。**SD 要 5G、IndexTTS 要 5~6G，两者物理上不可能同时存在。**

**起 SD 或 IndexTTS 之前先查空闲显存：**

```powershell
nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader
```

空闲 < 5G 时先让用户关掉浏览器/微信等占显存的程序，再继续；关不掉就退回 Edge（配音侧唯一零显存方案）。

每完成一个吃 GPU 的步骤，立刻执行：

```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\cleanup.py
```

它会关掉残留的 GPT-SoVITS(`api.py`)、IndexTTS(`server.py`)、SD WebUI(`launch.py`)、Remotion 进程，并打印显存占用。

| 步骤 | 显存占用 | 谁来关 |
|---|---|---|
| Edge-TTS（配音、对比） | 0（云端） | 不用管 |
| IndexTTS 配音 / 对比 | 约 5~6G | `voice_sample.py` / `voice_compare.py` / `make_video.py` 自动 kill；中断时 `cleanup.py` |
| SD 出图（`sd_gen.py` / `preview_sample.py`） | 约 5G | 脚本跑完自动 `stop_sd`；中断时 `cleanup.py` |
| i2v 图生视频（`i2v_gen.py`，ComfyUI） | 8G 显存 + 约 15.6G 内存 | `i2v_gen.py` 跑完自动 kill ComfyUI；中断时 `cleanup.py` |
| Remotion 渲染 / ffmpeg | 0（CPU） | 自行退出 |

**顺序固定：配音 → SD → i2v → 渲染**，严禁并行；任何一步报错中断，先 cleanup 再重试。

## 省 token 纪律（DeepSeek 计费相关，强制）

本机 Claude Code 走本地路由：免费档失败会 **fallback 到 deepseek-flash**，所以**请求次数直接等于钱**。更糟的是 **auto 权限模式会给每一次工具调用额外发一次分类请求**（实测一次会话 50 次请求里 15 次是它，白烧 30%）。

- **不开 auto 权限模式**。项目 `.claude\settings.json` 已写 `CLAUDE_CODE_ENABLE_AUTO_MODE=0`；如果发现工具调用前有"正在检查"的提示，说明 auto 还开着，先让用户关掉再继续，不要带着 auto 跑完一整片。
- **不要为跑脚本派子代理、不要用后台任务**（Task、`run_in_background`、并行 agent）。每个子代理都会把上下文重发一遍，比直接跑贵得多。
- **命令输出必须收窄**：只放行摘要行（`| tail -n 20`），局部重跑用 `--only N`；不要 `cat` 整份 `video.json`、`shots.json`、SD 逐张日志。
- **一个步骤一个回合**：做完不要为了"确认没问题"把产物全读一遍。抽帧复核只看 `qc-sheet.png` 一张图。
- 长片拆步跑，失败点重跑局部镜头，不要整片重来。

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
