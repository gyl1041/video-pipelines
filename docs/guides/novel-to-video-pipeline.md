# 从小说到成片：AI 短剧全流程复刻手册

> 目标：别人拿到这个仓库，能按步骤搭出**一模一样的流水线**——每个阶段用什么工具/开源项目、为什么用它、模型参数是多少、门禁卡什么、在哪跑命令。
> 两条主线：**P6 写实竖屏短剧（`pro_local.py`，8G 本地）** 和 **P7 国漫短剧（`app/tools/h3drama/`，MiniMax H3 本地）**。两条线共用前半段「小说 → 分镜」。

---

## 0. 全流程一览

```mermaid
flowchart TD
  N[小说原文] --> O[大纲 novel-outline]
  O --> C[角色设定 novel-characters + character-refs]
  O --> A[美术设定 novel-art]
  O --> S[剧本 novel-script]
  C --> S
  A --> S
  S --> ST[开场站位 novel-staging]
  ST --> SB[分镜 novel-storyboard<br/>18 道门 + H3 提示词]
  SB --> BR[storyboard_bridge.py<br/>storyboard.json → shots_spec + assets_spec]
  BR --> G[spec_gate.py 硬门禁]
  G --> KF[关键帧 krea2 / SDXL+FaceID / ControlNet-depth]
  KF --> V{视频}
  V -->|P7 国漫| H3[MiniMax H3 I2V 本地<br/>480x864 24fps 带声音]
  V -->|P6 写实| WAN[Wan2.2 5B + Turbo LoRA / Wan2.1 14B]
  WAN --> LS[LatentSync 1.5 口型]
  H3 --> CUT[剪辑/拼接 ffmpeg]
  LS --> CUT
  CUT --> AU[声音设计 sfx_mix / IndexTTS]
  AU --> SUB[字幕 libass]
  SUB --> QC[QC + regression_gate]
  QC --> FIN[final.mp4]
```

---

## 1. 用到的开源项目 / 工具总表

| 名称 | 是什么 | 在流水线里解决什么 | 关键参数 / 版本 |
|---|---|---|---|
| **shuohao-skills**（Apache-2.0，`github.com/eternityspring/shuohao-skills`，已 vendor 在 `skills/shuohao/`，pin commit `d40251d`） | 面向 Agent 的 AI 短剧 skill 集合（7 个：outline / characters / character-refs / art / script / staging / storyboard） | **小说 → 大纲/角色/美术/剧本/站位/分镜** 的确定性工作流 + 质量门；分镜的「节拍认领 + 2–5s 切 + H3 提示词逐字对账」比手写分镜可控得多 | Node ≥18，仅用标准库；每个 skill 有 `scripts/*.mjs` + `selftest.mjs`（storyboard 336 条断言） |
| **ComfyUI** | 节点式扩散模型界面/服务 | 出图（krea2/SDXL）、出视频（H3/Wan）、跑 ControlNet/FaceID/LoRA | 本地 `:8188`（写实线）/ `:8000`（P7 h3drama 实例）；P7 启动加 `--disable-pinned-memory` |
| **MiniMax H3**（本地权重，int8/nvfp4 量化） | 视频+音频联合生成（I2V / 参考图→视频） | P7 一条龙：10 秒内直接出画面 + 音效 + 对白 | UNET `minimax_h3_fl2va_pruned_int8_convrot`；CLIP `qwen3vl_32b_minimax_h3_nvfp4_awq`；turbo LoRA 8step strength 0.75；steps 10；`res_multistep`；24fps |
| **krea2（Krea 2 社区转换版）** | 文生图（双采） | 角色/场景/关键帧（国漫 2D 半写实） | `krea2_turbo_fp8_scaled` + `qwen3vl_4b_fp8_scaled` + LoRA 0.7–1.0；7 步 + 2x + 10 步；cfg 1.0；euler simple；768×1376→1536×2752；~190s/张（8G） |
| **SDXL 系底模**（Juggernaut-XL-v9 / 林鹤-人像写实 V2.6.1） | 写实出图 | P6 写实关键帧 | 1344×768；steps 40 cfg 5.0 dpmpp_2m karras；hires 1.5× denoise 0.45–0.5 |
| **IP-Adapter FaceID plusv2** | 人脸一致性 | 角色在每镜保持同一张脸 | weight 0.62 / faceidv2 0.85（出图调 0.55/0.80）；需 insightface + buffalo_l |
| **ControlNet-depth SDXL**（`controlnet-depth-sdxl-1.0` 2.5GB fp16） | 深度约束 | 用 3D 灰模（`blockout.py`）锁定多机位同一空间 | **cn_strength 0.45**；特写不用 depth 改 FaceID |
| **Wan2.2 TI2V-5B / Wan2.1 I2V-14B** | 图生视频 | P6 动态镜头 | 5B：fp8_e4m3fn + Turbo LoRA（4–8 步 cfg1.0）；14B：普通 fp8 + lightx2v 4 步 |
| **LatentSync 1.5** | 唇形同步 | 写实线给对话镜头补口型 | `.venv\Scripts\python.exe -m scripts.inference`，10 步，256 人脸；**不要设 `PYTORCH_CUDA_ALLOC_CONF`** |
| **IndexTTS-2.5**（本地 :16861） | 情绪 TTS | 配音（带情绪向量） | `POST /tts {ref_wav,text,lang,duration_factor,emo_alpha,emo_vector}` |
| **GPT-SoVITS**（本地 `E:\LQD2.2.8`） | TTS 备选 | 角色音色克隆 | v1/v2 权重；：16860 |
| **ffmpeg** | 视频处理 | 拼接、裁切、字幕（libass）、混音、转码 | libx264 crf18、aac 160k、24fps、yuv420p、`+faststart` |
| **Remotion**（P1–P3 旧线） | React 渲染 | 图文类视频/动态 PPT | `--browser-executable msedge` |
| **Ollama / LiteLLM / CCR** | 本地 LLM 路由 | 剧本/分镜 LLM 调用（qwen3.5:4b 等） | LiteLLM :4000（master key `sk-local-4000`），fallback 到 DeepSeek 官方 |

> 安装说明见 `INSTALL.md`；模型下载见 `deploy/models.manifest` + `deploy/fetch_models.py`；模型参数总账见 `docs/models/MODELS.md`。

---

## 2. 阶段详解（每一步：为什么 + 工具 + 输入/输出 + 参数 + 门）

### S0 大纲 — `novel-outline`
- **解决**：长篇不能照搬，需要先决定改什么、分几集、爽点在哪。
- **工具**：shuohao `novel-outline`（+ 我们 `docs/guides/adaptation.md` 的取舍原则：留主线节点/关系变化/伏笔/情绪重音；删重复/过程动作/说明文字/弱支线；四问判断法）。
- **产出**：`outline.json`（改编说明 / 人物表 / 爽点表 / 分集梗概 / 资产清单 / 叙事道具表）。
- **门**：14 道 script 检查。
- **命令**：按 `skills/shuohao/novel-outline/SKILL.md`。

### S1 角色设定 — `novel-characters` + `character-refs`
- **解决**：同一角色跨镜头长相一致（AI 视频最大的不稳定源）。
- **工具**：`novel-characters` 写人物画像/形象提示词/音色提示词；`character-refs` 真出参考图（正面全身锚点 → 侧/背/细节只参考锚点）。
- **出图**：krea2（国漫）或 SDXL+FaceID（写实）。
- **产出**：`cast.json` + `assets/char_*.png`。

### S2 美术设定 — `novel-art`
- **解决**：场景/道具跨镜头一致，避免「墙会变、门会跑」。
- **工具**：`novel-art`（锚点 + 光照/状态变体 + 尺度参照 + 无人无手白底提示词），10 道门。
- **产出**：`art.json` + `assets/scene_*.png` + `assets/prop_*.png`。
- **为什么用「无人无手白底」**：避免角色先入图导致后续 FaceID/参考图冲突；下游按需贴人。

### S3 剧本 — `novel-script`
- **解决**：把大纲变可拍场次，**每拍有台词的确定时长**（按语速折算，不靠估）。
- **工具**：`novel-script`；10 道门；产出 `script.json`（场次 + 节拍流 + 台词本带音色提示词，直接对接 TTS）。
- **要点**：钩子前 3 拍冷开场是门。

### S4 开场站位 — `novel-staging`
- **解决**：每场人物在哪、朝哪、谁左谁右、群演几人——**分镜之前先定死**（否则视频模型自由发挥 → 站反/越轴）。
- **工具**：`novel-staging`（读场景图认物件 → 俯视平面 → `staging.json` + 可拖动 HTML 报告 + `blocking` 走位句），8 道门。
- **交接**：把 `blocking` 走位句复制到分镜每场第一段的 `blocking`。

### S5 分镜 — `novel-storyboard`（+ 本地 `spec_gate.py`）
- **解决**：镜头不是生硬拼装，而是**一场戏的连续切分**：每个镜头认领剧本节拍，秒数可对账，H3 提示词切点逐字对账。
- **工具**：shuohao `novel-storyboard`（三层：集 → 段 ≤15s → 切 2–5s；每切一张分镜图提示词 + 6 个构图量化字段；每段一条 H3 提示词）。
- **18 道门**（节拍全覆盖/段≤15s/切 2–5s/台词装得下/集时长±15%/同框≤3人/景别词/运镜词在各自 Shot 段/对齐指令逐字对账/切点时刻/台词逐字进 `<d>`/语言一致/禁角色名/构图字段/Seedance 正文/场次人物道具对账/可选配方卡）。
- **命令**：
  ```bash
  node skills/novel-storyboard/scripts/novel-storyboard.mjs seed <script.json> --eps 1-3 --aspect 9:16 > storyboard.json
  node skills/novel-storyboard/scripts/novel-storyboard.mjs validate storyboard.json --script <script.json> ...
  ```
- **串联脚本**：`app/tools/h3drama/run_novel_pipeline.py --demo <proj> --name <剧名> --eps 1-3 --aspect 9:16`（validate 各 skill → 分镜 18 门 → bridge → spec_gate，全过才往下）\n- **本地补充**：`app/tools/h3drama/storyboard_bridge.py` 把 `storyboard.json` 转成生成端 spec；`spec_gate.py` 再加 12 类硬检查（画面方位/轴线/承接/枪口/人群差异/穿模/左右冲突/因果）。
- **规则正文**：`app/tools/h3drama/STORYBOARD_RULES.md`（含长篇改编取舍 + 因果硬规则）。

### S6 关键帧 / 分镜图 — `assets_batch.py`（krea2）或 SDXL+FaceID/ControlNet
- **解决**：给每个 shot 一张构图锚（首帧），视频模型才不会自由发挥。
- **国漫线（P7）**：`assets_batch.py <assets_spec.json> <proj>`，模板 `krea2_double_api.json`：7 步 + bislerp 2× + 10 步，cfg 1.0，euler simple，LoRA 0.7–1.0，768×1376，~190s/张。
- **写实线（P6）**：Juggernaut-XL / 林鹤 + FaceID 0.6（双人 0.4–0.45）+ 需要空间约束时 ControlNet-depth 0.45（3D 灰模 `blockout.py` 出 depth）。
- **提示词纪律**：krea2 模板 negative 是 `ConditioningZeroOut` → **不写负向词**；写实线才写 negative。

### S7 视频生成
- **P7 国漫**：`h3_run.py shots_spec.json clips/`；MiniMax H3 I2V，首帧 = S6 关键帧；每镜 10s ≈ 12 分钟（8G）；模板参数见 `docs/pipelines/P7-h3drama.md §3.1`；产出带音频的 mp4。
- **P6 写实**：Wan2.2 5B fp8 + Turbo LoRA（4–8 步 cfg1.0，720p/81 帧，shift 8.0）或 Wan2.1 I2V-14B plain fp8 + lightx2v 4 步；每镜重启 ComfyUI 防 OOM、采样前 `/free`。
- **共同纪律**：所有视频镜（禁止静图入片，黑底字幕卡除外）；提示词写「闭口」（口型留给 S8）；25fps（P6）/24fps（P7）；重复帧 = 0 硬检。

### S8 口型同步（仅 P6 写实；P7 由 H3 自带）
- **工具**：LatentSync 1.5（256 人脸，8G 可跑；1.6=512 需 18G）。
- **命令**：`E:\AI\engines\LatentSync\.venv\Scripts\python.exe -m scripts.inference --... `（**不要经 powershell 子进程**；**不要 `PYTORCH_CUDA_ALLOC_CONF=expandable_segments`** — Windows 必崩 0xC0000005）。
- **输入**：`lip-*.mp4` + wav `apad -t <整镜时长>`（不许 tpad 冻结末帧）。

### S9 剪辑 / 拼接 — `assemble.py` / `pro_local.py edit`
- **P7**：`assemble.py clips out/final.mp4` → ffmpeg concat（libx264 crf18 preset medium yuv420p r 24 aac 160k faststart）。
- **P6**：`pro_local.py` 的 edit 阶段：逐镜裁切到帧数、跨镜亮度目标 ≤8–15、场边界淡入淡出、字幕卡、`os.replace` 原子写。
- **纪律**：25fps 全链；`frames_for` 向上取整 4n+1；不许 tpad 冻结末帧；短镜用 minterpolate 补帧或 ≤1.15× 慢放。

### S10 声音 / 字幕
- **声音设计**：`audio_design.py`（sfx_plan / motion_curve / scene_reverb）+ `sfx_mix.py`（环境床 + 事件音 + BGM，11 类程序化音效在 `E:\AI\assets\sfx\generated`）；目标 -14/-16 LUFS；环境床可闻；无旁白（只对白 + 内心话）。
- **TTS**：IndexTTS-2.5（情绪，:16861）或 GPT-SoVITS（音色克隆，:16860）或 Edge-TTS（免费旁白）。
- **字幕**：ffmpeg libass；单行 ≤16 字按标点切；FontSize 18@1080p / MarginV 40（竖屏项目 68 / 190）。

### S11 QC
- **P7**：`assemble.py` 打 probe；人工/脚本查：时长、画幅、音轨存在、重复帧、黑帧、过曝（`ffmpeg signalstats,metadata=print` 看 YAVG）、音画同步。
- **P6**：`qc.py` / `drama_qc.py` / `regression_gate.py`（每次出片必跑；不变量台账 `docs/guides/pipeline-invariants.md` 只许叠加）。
- **门**：`adapt_check.py`（改编质检：特写占比/连续同场景/节奏）、`director_review.py`（DR-01…DR-11）。

---

## 3. 两条生产路线对照

| | P6 写实（`pro_local.py`） | P7 国漫（`app/tools/h3drama/`） |
|---|---|---|
| 画面风格 | 写实摄影感（Juggernaut / 林鹤） | 2D 国漫半写实（krea2） |
| 出图 | SDXL + FaceID + depth ControlNet + 灰模 | krea2 双采 |
| 视频 | Wan2.2 5B / Wan2.1 14B（静音） | MiniMax H3（带声音+对白） |
| 口型 | LatentSync 1.5 | 无（H3 原生） |
| 声音 | IndexTTS + sfx_mix | H3 提示词里的 Audio 段 |
| 单镜时长 | 5–10s，25fps | 9–15s 段 / 2–5s 切，24fps |
| 单镜耗时（8G） | 5B 4 步快；14B 慢 | 10s ≈ 12 分钟 |
| 分镜输入 | `shots.json`（director_enrich 产出） | `shots_spec.json`（手写或 bridge 生成）+ `spec_gate` |
| 适用 | 都市/写实/对白多 | 末世/国漫/爽剧/快产 |

---

## 4. 从零复刻（最短路径）

```bash
# 1) 代码
git clone https://github.com/gyl1041/video-pipelines.git && cd video-pipelines

# 2) 环境
#   Windows: powershell installer/install.ps1
#   裸机 Linux: sudo bash deploy/bootstrap.sh
#   Docker: docker compose --profile core up -d
#   依赖: Python 3.10 (D:\APP\python) + Node >= 18 (v24) + ffmpeg

# 3) 模型（约 55–60 GB）
python deploy/fetch_models.py            # 按 deploy/models.manifest 拉
#   或手动放：ComfyUI/models/{diffusion_models,text_encoders,vae,loras,checkpoints,...}
#   MiniMax H3 权重按 P7 文档 §3.1 放到 D:\ComfyUI\ComfyUI\models\MiniMaxH3\...

# 4) 自检
python app/tools/paths.py && python deploy/check_env.py

# 5) skill（shuohao 已 vendor，可直接拷）
#   ~/.claude/skills/ 或 ~/.openclaw/workspace/skills/  ← skills/shuohao/*
node skills/shuohao/novel-storyboard/scripts/selftest.mjs   # 336 断言

# 6) 跑一集
#   前半段：按 skills/shuohao/*/SKILL.md 依次跑 outline→characters/art/script→staging→storyboard
python app/tools/h3drama/storyboard_bridge.py storyboard.json --out <proj>
python app/tools/h3drama/spec_gate.py <proj>/shots_spec_bridge.json
python app/tools/h3drama/assets_batch.py <proj>/assets_spec_bridge.json <proj>
python app/tools/h3drama/h3_run.py <proj>/shots_spec_bridge.json <proj>/clips
python app/tools/h3drama/assemble.py <proj>/clips <proj>/out/final.mp4
```

---

## 5. 不变量与坑（详见 `docs/guides/pipeline-invariants.md`）

- 流水线不变量只许叠加；每次出片跑 `regression_gate`。
- 8G 显存：ComfyUI / IndexTTS / LatentSync / Wan **串行**，跑前杀干净。
- 分镜 spec 必须过 `spec_gate`，不过门不生成（`--skip-gate` 仅调试）。
- 视频镜不许静图；重复帧=0；P6 全链 25fps；禁止 tpad 冻结末帧。
- LatentSync 不要设 `PYTORCH_CUDA_ALLOC_CONF=expandable_segments`；不要经 powershell 子进程启动。
- krea2 不写负向词；H3 prompt 写死左右站位；关键帧路径要绝对路径。
- 模型路由：`pipe-brain`（MiniMax M4）/ `pipe-fast`（DeepSeek-Flash）经 LiteLLM :4000，fallback 官方 DeepSeek。

---

## 6. 文档索引

| 文档 | 内容 |
|---|---|
| `docs/pipelines/P0`–`P3` | 白板/介绍/科普/小说推文（旧线） |
| `docs/pipelines/P6-jimeng-pro.md` | 写实短剧单入口 |
| `docs/pipelines/P7-h3drama.md` | 国漫短剧 H3 本地线 |
| `docs/guides/shuohao-storyboard-integration.md` | shuohao-skills 接入说明与评估 |
| `docs/guides/pipeline-mental-model.md` | 流水线心智模型 |
| `docs/guides/adaptation.md` | 改编规范 |
| `docs/guides/audio-sound-design.md` / `sfx-and-audio.md` | 声音设计 |
| `docs/guides/blockout-depth-gobo.md` | 3D 灰模 / depth / gobo |
| `docs/guides/pipeline-invariants.md` | 不变量台账（INV-00…） |
| `docs/models/MODELS.md` | 模型参数总账 |
