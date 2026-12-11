# 🎬 video-pipelines · 本地零 API 费视频流水线

把 **Claude Skills** 变成一套任何人都能下载、安装并运行的开源**视频自动生产流水线**。四套流水线共用一套引擎：

> **Remotion（代码出画面 / 逐帧渲染） + 本地 TTS 配音 + ffmpeg 合成/烧字幕 + SD 出图 + ComfyUI 图生视频 + MuseTalk 口型 + Real-ESRGAN 超分**

每支视频只需写一份 `video.json`，剩下全自动。默认全部跑在**本机**，不花 API 钱，不上传素材。

| 流水线 | 用途 | 画面来源 |
|---|---|---|
| **P1 Intro** | 介绍 / 讲解 / 汇报 / 课程 / 产品 PPT 风 | Remotion 图形（零出图） |
| **P2 Science** | 科普 / 原理 / 机制拆解 | ComfyUI 出图（一句一画）+ Remotion 图解叠加 |
| **P3 Novel** | 小说推文 / 连载剧情 / 多角色 | ComfyUI 角色一致出图（FaceID+修手）+ 多角色配音 + 运镜 |
| **P4 Shortdrama** | 类红果一分钟全动态短剧 | 每镜都 i2v + MuseTalk 口型 + 超分 |
| ⭐ **i2v 增强层** | 以上四套均可选 | 把静态图变**真动态**片段（Wan2.1 图生视频） |
| ⭐ **超分层** | 转了 i2v 就必做 | i2v 只出 832×480，Real-ESRGAN 重建到 1080p |

> **出图/视频统一走 ComfyUI**：`sd_gen.py` 默认 `--backend auto` —— ComfyUI 在线就用它（P2 无参考→hires+LoRA；P3 有角色参考→IP-Adapter FaceID + FaceDetailer 修脸/修手），否则自动回退 SD WebUI(A1111)。图像 / i2v / 超分共用同一套 ComfyUI 服务。装法见 [INSTALL.md](INSTALL.md) 第 4.3 节。

配套的四份交互式 Claude Skill 在 [`docs/skills/`](docs/skills)：`video-intro` / `video-science` / `video-novel` / `video-shortdrama`。

---

## ✨ 特性

- **零 API 费**：配音用 Edge-TTS（免费云端）或本地 GPT-SoVITS / IndexTTS；画面用本地 SD / ComfyUI。
- **一句话一画**：科普/推文按句出图，关键数据用矢量叠加（清晰、不糊）。
- **角色一致性**：IP-Adapter FaceID + 固定 seed + LoRA，跨集保持同一张脸。
- **真动态**：Wan2.1 I2V + lightx2v 4 步蒸馏，把关键镜头从"假运镜"升级为真动态。
- **字幕对齐**：可选用本地 whisper 逐词对齐，字幕不漂移。
- **即用即走**：所有 GPU 进程（SD / TTS / ComfyUI）脚本自动启停，8G 显存也能跑。

---

## 🚀 快速开始

> 完整安装见 **[INSTALL.md](INSTALL.md)**（含各工具下载链接与命令）。

```powershell
# 1) 安装依赖（Node 包 + Python 包）
cd app
npm install
pip install -r ..\installer\requirements.txt

# 2) 复制配置并按自己的安装路径修改（工具在哪里、ffmpeg 在哪）
copy ..\config.example.json ..\config.json

# 3) 自检（打印解析到的各工具路径）
python tools\paths.py

# 4) 跑一个 demo（P1：纯 Remotion + Edge-TTS，最快）
python tools\make_video.py projects\demo\video.json
```

产物：`app/projects/demo/out/final.mp4`。

---

## 🧱 仓库结构

```
video-pipelines/
├─ README.md              # 本文件
├─ INSTALL.md             # 详细安装（各工具下载链接 + 命令）
├─ config.example.json    # 路径/端口配置模板（复制为 config.json）
├─ installer/             # 安装与依赖
│  ├─ install.ps1         # 一键脚手架（生成 config、装 pip/npm 依赖、自检）
│  └─ requirements.txt    # Python 依赖
├─ app/                   # 主程序（Remotion + Python 工具）
│  ├─ src/                # Remotion 场景（React/TSX）
│  ├─ tools/              # 编排脚本（make_video / sd_gen / i2v_gen / qc ...）
│  │  ├─ paths.py         # 统一路径解析（env > config.json > 自动探测）
│  │  └─ _vendor/         # 内置外部模块（sd_lineart / comfy_client / wan21_i2v ...）
│  ├─ package.json        # Remotion 依赖
│  └─ PIPELINES.md        # 流水线方案细节
├─ docs/
│  ├─ README.md           # 文档索引
│  ├─ models/MODELS.md    # 模型总账（模型 + 参数）
│  ├─ pipelines/          # P0~P4 每条流水线的详细流程
│  ├─ guides/             # 分镜设定书 / 运镜一致性 / 提示词技巧 / 生成器
│  ├─ pipelines.md        # 四套流水线方案（旧版）
│  └─ skills/             # 四份交互式 Claude Skill
│     ├─ video-intro.md
│     ├─ video-science.md
│     ├─ video-novel.md
│     └─ video-shortdrama.md
└─ models/README.md       # 模型清单 + 下载命令（ComfyUI / SD / TTS）
```

---

## 🖥️ 环境要求

| 组件 | 必需 | 说明 |
|---|---|---|
| Windows 10/11（PowerShell）| 推荐 | 渲染/TTS 在 Linux/macOS 也可；GPU 工具以 NVIDIA 为准 |
| Node.js ≥ 18 | ✅ | Remotion 渲染 |
| Python ≥ 3.10 | ✅ | 编排脚本 |
| ffmpeg | ✅ | 合成/烧字幕（`winget install Gyan.FFmpeg`）|
| Edge-TTS | ✅（免费）| 默认配音，零显存、云端 |
| NVIDIA GPU ≥ 8G | 出图/图生视频 | SD、ComfyUI i2v |
| ComfyUI | 可选 | i2v 图生视频 |
| SD WebUI (A1111) | 可选 | P2/P3 出图 |
| GPT-SoVITS | 可选 | 本地克隆音色 |
| IndexTTS | 可选 | 本地情绪配音（进阶）|

只用 P1（图形视频）+ Edge-TTS 时，**装 Node + Python + ffmpeg 即可**，不需要 GPU。

---

## 🧩 四套流水线一句话说明

- **P1 内容介绍**：写 `video.json`（标题/要点/流程/图表/四宫格/时间轴场景），Remotion 直接渲染成片。无需出图。
- **P2 科普**：写分镜（每幕 narration + visual prompt）→ `sd_gen.py` 批量出图 → `make_video.py` 渲染 + 叠加图解（标注/箭头/数字/射线/粒子）。
- **P3 小说推文**：`shots.json`（每镜 speaker/text/visual/camera）→ 多角色配音 `tts_multi.py` → 角色一致出图 `sd_gen.py` → 渲染 → `novel_close.py` 回写 `series.json`。**跨集一致性**靠 series.json。
- **P4 短剧**：`shots.json` → 配音 → 每镜出关键帧 → **每镜都 i2v** → **MuseTalk 口型** → **Real-ESRGAN 超分** → Remotion 拼接 + 烧字幕。
- **i2v 增强**：在 `video.json` 给关键镜头加 `"i2v": true`，出图后 `i2v_gen.py --only N` 把这些图转成真动态片段，Remotion 自动播放。P1~P3 **只给英雄镜头用**（每片 3~6 个），P4 每镜都用。
- **超分**：`upscale.py` 把 i2v 的 832×480 重建到 1920×1080。**只要转了 i2v 就必须跟一步超分**，否则整张脸糊一档。P4 里必须排在 MuseTalk 之后（MuseTalk 嘴部贴图固定 256×256）。

细节见 [`docs/pipelines.md`](docs/pipelines.md)。

---

## 🧠 分镜设定 + 提示词自动生成（2026-12 新增）

写分镜不再手写两套提示词：**你只写中文，工具生成 English `visual`（给 SDXL）+ 中文 `i2v_prompt`（给 Wan2.1）**。

```powershell
# 预览（不落盘）
python tools\prompt_builder.py --fill projects\shortdrama\<项目>\ep01\shots.json --dry-run
# 落盘（只补缺失字段；--force 全量重写）
python tools\prompt_builder.py --fill projects\shortdrama\<项目>\ep01\shots.json --apply
# 反馈 → 模板自学习（版本号自动 +1）
python tools\prompt_builder.py --feedback --shot 3 --rating 5 --add "wet hair strands"
python tools\prompt_builder.py --learn
```

- 自动带入：角色 `appearance / wardrobe / seed`、场景 `env / light / palette`、A 级运镜（`camera_moves.py` 39 条分级库）
- 模板 `tools/prompt_templates.json` **热更新**：改词表保存即生效，不用重启
- 反馈学习：≥2 次采纳且均分≥4 才沉淀；≥3 次且均分≥4.5 才注入（最多 2 条），防污染

**先写片级设定书再写分镜**（`docs/guides/storyboard-bible.md`）：
人物与资产 → 场景与光线 → 站位与连续性 → 分镜与台词 → 声音与剪辑。

| 文档 | 管什么 |
|---|---|
| [docs/guides/storyboard-bible.md](docs/guides/storyboard-bible.md) | 片级设定书（写什么） |
| [docs/guides/camera-and-consistency.md](docs/guides/camera-and-consistency.md) | 运镜 39 条 + 人物/背景一致性（怎么拍） |
| [docs/guides/prompt-techniques.md](docs/guides/prompt-techniques.md) | 提示词公式与图片/视频差异（怎么描述） |
| [docs/guides/prompt-builder.md](docs/guides/prompt-builder.md) | 生成器用法 |
| [docs/models/MODELS.md](docs/models/MODELS.md) | 模型与参数总账 |

**目录规范**：项目产物与临时文件只写在项目目录（`stills/ clips/ audio/ out/ _tmp/`），引擎目录不放项目文件。

---

## ⚠️ 8G 显存硬坑

- 图生视频请用 **Wan2.1 I2V-14B 普通 fp8（`fp8_e4m3fn`）** + **lightx2v 4 步蒸馏 LoRA**。
- **千万别用 `_fp8_scaled` 权重**：在 comfy-aimdo 动态显存下会读出乱码，画面全花屏。详见 INSTALL「图生视频模型」。
- SD / TTS / i2v / 口型 / 超分 **严格串行**（都是 8G 显存）；脚本会自动启停，勿手动并发。
- **MuseTalk 实测吃 7.7/8.2G**，起它之前必须先杀掉 ComfyUI（`lipsync.py` 会自动做）。
- **顺序死规矩**：`i2v → lipsync → upscale → render`。反了超分就白做。

---

## 📜 许可

MIT。第三方工具（ComfyUI / SD WebUI / GPT-SoVITS / IndexTTS / Remotion / 各模型）遵循其各自许可证，请遵守原项目条款与模型授权。

## 流水线一览（P1–P4）

| 流水线 | 用途 | 出图 | 动态 | 入口 |
|---|---|---|---|---|
| P1 内容介绍 | 讲解/汇报/PPT 风 | 否（纯 Remotion 图形） | 可选 i2v 背景 | `tools/make_video.py` |
| P2 科普 | 原理图解 | ComfyUI/写实底模 | 可选英雄镜 i2v | `tools/sd_gen.py` + `make_video.py` |
| P3 小说推文 | 连载/多角色/跨集一致 | ComfyUI + FaceID | 少量英雄镜 i2v | `make_video.py` 链 |
| **P4 短剧** | **类红果一分钟全动态短剧；文案可自动拆多集** | **ComfyUI + FaceID** | **每镜 i2v + 口型 + 超分** | **`tools/short_drama.py`** |

### P4 短剧（全动态 · ~1分钟）

```powershell
# 1)（可选）长文案自动拆成多集 + 生成场景表 locations + 各集 shots 骨架
python tools/short_split.py 文案.txt --name <项目> --series <片名> --secs 60
# 2) AI 细化 shots.json（每镜≤5s、visual/i2v_prompt/scene）后，一条命令出片：
python tools/short_drama.py projects/shortdrama/<项目>/ep01/shots.json
# 只重跑某一段（例：改了台词 → tts → i2v → lipsync → upscale）
python tools/short_drama.py <shots.json> --stage lipsync --only 2,3
```

链路：`tts → stills → i2v → lipsync → upscale → render → qc`，单跑用 `--stage tts|stills|i2v|lipsync|upscale|render|qc`。

- **背景/场景一致**：series.json 的 locations 表，同地点镜头共用 scene 标签 → 同 env 前缀 + 同 seed。
- **服饰一致**：`series.json` 每个角色必须写 `wardrobe`（颜色 + 材质 + 位置写具体），会被拼进每镜 prompt。FaceID 只锁脸、锁不住帽子和衣服。
- **转场不硬**：`video.json` 里写 `"gap_ms": 260, "overlap_ms": 150` —— 声音先过切点、画面后换；换 `scene` 的那一刀自动加 4 帧白闪（`WhiteFlash`，同场景连切不闪）。
- 底模 **Juggernaut-XL-v9 写实 + IP-Adapter FaceID(权重0.62)**；图生视频 Wan2.1 I2V + lightx2v 4步；口型 MuseTalk v15；超分 Real-ESRGAN。
- 详细安装/模型/下载：INSTALL.md；方案：docs/pipelines.md；技能：docs/skills/video-shortdrama.md。

