# 🎬 video-pipelines · 本地零 API 费视频流水线

把 **Claude Skills** 变成一套任何人都能下载、安装并运行的开源**视频自动生产流水线**。四套流水线共用一套引擎：

> **ComfyUI（出图 / i2v） + 本地 TTS + 口型 + ffmpeg/Remotion 渲染 + 调色/字幕/混音 + 量化 QC**

每支视频只需写一份 `video.json`，剩下全自动。默认全部跑在**本机**，不花 API 钱，不上传素材。

| 流水线 | 用途 | 画面来源 |
|---|---|---|
| **P1 Intro** | 介绍 / 讲解 / 汇报 / 课程 / 产品 PPT 风 | Remotion 图形（零出图） |
| **P2 Science** | 科普 / 原理 / 机制拆解 | ComfyUI 出图（一句一画）+ Remotion 图解叠加 |
| **P3 Novel** | 小说推文 / 连载剧情 / 多角色 | ComfyUI 角色一致出图（FaceID+修手）+ 多角色配音 + 运镜 |
| **P6 Shortvideo** | 专业竖屏短视频 / 短剧（9:16，音频先行，唯一短视频流程） | plates 场景板 + 关键帧 + i2v + LatentSync 口型 + 剪辑调色/归档 |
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

## 🧩 流水线一句话说明（P1–P3 / P6 短视频）

- **P1 内容介绍**：写 `video.json`（标题/要点/流程/图表/四宫格/时间轴场景），Remotion 直接渲染成片。无需出图。
- **P2 科普**：写分镜（每幕 narration + visual prompt）→ `sd_gen.py` 批量出图 → `make_video.py` 渲染 + 叠加图解（标注/箭头/数字/射线/粒子）。
- **P3 小说推文**：`shots.json`（每镜 speaker/text/visual/camera）→ 多角色配音 `tts_multi.py` → 角色一致出图 `sd_gen.py` → 渲染 → `novel_close.py` 回写 `series.json`。**跨集一致性**靠 series.json。
- **P6 短视频/短剧（唯一短视频流程）**：`script.json` + `bible/` → `pro_script --compile --strict` → **音频先行**（TTS + 0.25s 节拍重定时 + 古风混音 -14 LUFS）→ 竖屏 plates/关键帧/i2v/口型 → edit（9:16 1080×1920、转场、调色、ASS 字幕、归档）→ `pro_qc` 16 项。旧 P4 横屏 / P5 独立入口已删除。
- **i2v 增强**：P1~P3 在 `video.json` 给关键镜头加 `"i2v": true`，出图后 `i2v_gen.py --only N` 转成动态片段。
- **超分**：P1~P3 的 i2v 片段可用 `upscale.py` 重建 1080p。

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

## 流水线一览（P1–P3 / P6 短视频）

> 旧 P4 横屏短剧与 P5 独立入口已删除；做短视频/短剧只用 **P6 `jimeng_pro`**。

| 流水线 | 用途 | 出图 | 动态 | 入口 |
|---|---|---|---|---|
| P1 内容介绍 | 讲解/汇报/PPT 风 | 否（纯 Remotion 图形） | 可选 i2v 背景 | `tools/make_video.py` |
| P2 科普 | 原理图解 | ComfyUI/写实底模 | 可选英雄镜 i2v | `tools/sd_gen.py` + `make_video.py` |
| P3 小说推文 | 连载/多角色/跨集一致 | ComfyUI + FaceID | 少量英雄镜 i2v | `make_video.py` 链 |
| **P6 短视频** | **专业竖屏 9:16 短视频/短剧；音频先行 + 反推分镜 + 卡点剪辑 + 16 项 QC** | **ComfyUI（Illustrious-XL / IP-Adapter Plus / ControlNet）** | **Wan2.2 A14B i2v + 动态漫 + LatentSync 1.6 口型** | **`tools/short_drama.py`（默认 `jimeng_pro`）** |

### P6 短视频（`jimeng_pro` · 9:16 · ~90s）

```bash
PY=/mnt/workspace/venvs/av/bin/python
cd /mnt/workspace/av
$PY app/tools/pro_template.py init /data/projects/shortdrama/<剧>/ep01_pilot --template gufeng_zhaidou --episode 1 --title <片名>
$PY app/tools/pro_script.py <ep_dir> --compile --strict
$PY app/tools/pro_audio.py <ep_dir>/storyboard.json
$PY app/tools/make_keyframes.py <ep_dir>/storyboard.json --only 1   # 先试 hero shot
$PY app/tools/short_drama.py <ep_dir>/storyboard.json --stage all   # 用户确认后才一条龙
$PY app/tools/pro_qc.py <ep_dir>/storyboard.json --strict
```

链路：`script → audio → plates → stills → i2v → dc → lipsync → edit → qc`；
成片 1080×1920@25fps，台词 ≤15 字/句，旁白 ≤20%，单行字幕 ≤16 字无底框，调色 `retro_film_dark`，响度 -14 LUFS，
归档 `out/archive/NN_<名>.mp4` + `index.json`。

- 详细命令：`docs/pipelines/P6-jimeng-pro.md`；改造记录：`docs/guides/pro-short-video-pipeline.md`。
- 部署/模型/参数：`DSW/README.md`、`DSW/MODELS.md`、`DSW/PIPELINE_AND_PARAMS.md`。
- 技能：`docs/skills/video-shortdrama.md`（已改为 P6 唯一流程）。

- 流水线全景（新人必读，技术为什么这么选 + 踩坑手册）：`docs/guides/pipeline-mental-model.md`
- 声音设计（音效同步 + IndexTTS 情绪配音）：`docs/guides/audio-sound-design.md`

- [DSW 同步规范](DSW/LOCAL_SYNC.md)：本地 app/tools 为唯一主干；DSW 独有工具在 DSW/tools。

---

## 从小说到成片的完整手册（2026-12-18 新增）

- 全流程复刻：[docs/guides/novel-to-video-pipeline.md](docs/guides/novel-to-video-pipeline.md) —— 每个阶段用什么工具/开源项目、模型参数、门禁、复现命令。
- 国漫短剧本地线 P7：[docs/pipelines/P7-h3drama.md](docs/pipelines/P7-h3drama.md)（krea2 关键帧 + MiniMax H3 视频 + spec_gate 硬门禁）。
- 分镜层接入 shuohao-skills（[github.com/eternityspring/shuohao-skills](https://github.com/eternityspring/shuohao-skills)，Apache-2.0）：[docs/guides/shuohao-storyboard-integration.md](docs/guides/shuohao-storyboard-integration.md)，skill 已 vendor 在 `skills/shuohao/`。
