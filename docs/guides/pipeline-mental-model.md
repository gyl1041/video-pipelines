# 视频流水线全景 · 给完全不懂的人看的技术地图

> 本文目的：任何人读完都能回答三个问题——
> 1) 一个 AI 短/短视频到底是怎么一步步生成的？
> 2) 每一步用了什么技术、是为了解决什么问题？
> 3) 项目里踩过哪些坑、为什么踩、怎么修的？
>
> 配套：`docs/guides/blockout-depth-gobo.md`（3D 灰模细节）、`docs/guides/pro-short-video-pipeline.md`（P6 全流程参数）、
> `docs/skills/video-shortdrama.md`（操作手册）、`DSW/`（云端 A10 部署与升级款模型工具映射）。

---

## 0. 一分钟看懂：从小说到成片的 10 步

```
小说/剧本  ──①导演化分镜──▶  storyboard.json（每镜都有 环境/动作/表情/运镜/声音）
                                  │
        ┌─────────────────────────┼──────────────────────────┐
        ▼                         ▼                          ▼
  ②场景圣经+分层母版         ③3D 灰模 blockout          ④配音 TTS / 节拍
  (同一空间、同一光)         (depth/light/previz)        (音频先行定镜头时长)
        │                         │                          │
        └───────────┬─────────────┘                          │
                    ▼                                        ▼
             ⑤关键帧 stills ◀── ControlNet-depth / FaceID / IP-Adapter
                    │
                    ▼
             ⑥图生视频 i2v（Wan2.2）
                    │
                    ▼
             ⑦口型同步 lipsync（LatentSync）
                    │
                    ▼
             ⑧剪辑 edit（帧率归一/光斑/调色/字幕/混音/转场）
                    │
                    ▼
             ⑨成片 final.mp4  ──⑩质检 QC（重复帧/悬空/亮斑/稳定性/16 项）
```

每条流水线（白板/介绍/科普/小说推文/短剧）共用这 10 步的骨架，差别只在出图引擎与风格。

---

## 1. 每一步：做什么、用什么、为什么、产出什么

### ① 导演化分镜（`pro_script.py` + `director_enrich.py`）
- **做什么**：把小说/剧本拆成镜头，并给每个镜头补齐「导演层」：
  - `environment`（≥3 条具体环境细节：建筑、材质、陈设、植物、器物）
  - `weather / sky / time_of_day / light_dir`（天气、天空、时辰、光线方向）
  - `layers`（前景/中景/背景三层）
  - `action{start,end}`（动作起幅→落幅两拍）
  - `expression{eyes,brows,mouth,breath}`（表情四要素，用可画的具体词）
  - `camera{shot_size,angle,lens,move}`（景别/角度/焦段/运镜）
  - `dynamic_elements`（≥1 个动态次要元素：落叶/尘土/云影/远处行人）
  - `sound{ambience,sfx}`（环境声/事件音）
  - 自动重写 `first_prompt` / `i2v_prompt` / `negative_extra`
  - 生成 `scene_bible`（每个场景的建筑/陈设/天气/光线/声音，所有镜头共享）
  - 生成可读分镜 `out/director_storyboard.md` + 导演评审（丰富度/连续性/景别变化/节奏）
- **用什么**：`director_enrich.py`；`--llm` 调 DeepSeek（OpenAI 兼容）逐镜富化，无 key 用确定性模板兜底。
- **为什么**：分镜只写「谁在干什么」时，出图模型没有信息可画 → 每镜空棚、动态照片、硬切拼接感。
  导演层把「空间、天气、光、动作、表情、镜头语言」写死，模型才有东西画、后续环节才有约束可依。
- **产出**：`storyboard.json`（含 `director:true`、`scene_bible`、`director_review`）、`out/director_storyboard.md`。
- **命令**：
  ```bash
  python app/tools/pro_script.py <ep_dir> --compile --strict --director-llm   # 编译+导演化(LLM)
  python app/tools/director_enrich.py <ep_dir> --llm --strict                # 单独跑导演化
  ```
- **硬规则**：每镜环境细节≥3、动态元素≥1、动作起落两拍、表情四要素、运镜四要素；
  同场景 `weather/time_of_day/light_dir` 必须一致（scene bible 口径）；所有镜头不能同一景别/等长。

### ② 场景圣经与分层母版（`scene_plates.py` / `bible/scenes.json`）
- **做什么**：每个场景一份固定设定（location/time/weather/props/light/palette/prompt_en）；可另出一张宽幅母版（wide）供全镜头裁切 A/B/OTS 竖屏。
- **为什么**：同一场景换机位不能换世界——材质、光源、陈设要一致。母版复用比每镜重生成更稳更省。
- **产出**：`bible/scenes.json`、`scenes/<sid>/plates/`。

### ③ 3D 灰模（`blockout.py` / `blockout_gen.py`）
- **做什么**：用纯 numpy 渲染一个极简 3D 场景（墙/门/窗/树/道具/人物占位），每个机位输出：
  - `depth-*.png`：近白远黑深度图 → 喂 SDXL **ControlNet-depth** 锁空间结构。
  - `normal-*.png`：法线图（备用）。
  - `light-*.png`：**只含树冠投影的 gobo 遮罩**（0.40~1.0）→ 后期 multiply 压出树叶光斑。
  - `previz-*.png`：灰模预览，人工核对机位/构图（可带法线明暗）。
- **为什么**：纯文生图每镜独立采样，同一楼梯间/小院会被画成几个不同空间，硬切必割裂。
  3D 灰模 = **先锁死三维空间，只换机位相机**；太阳方位 `sun` 定死，光向所有机位一致。
- **自动生成场景**：`blockout_gen.py` 按 scene bible 的 location 选模板（courtyard/room/stair/street），按 `shot_size/angle` 推算机位，并自检悬空几何。
- **几何铁律**：门/窗/门框必须贴墙落地（z 落在墙厚区间、立柱 min.y=0），否则 `check_floating()` 报 `[warn] 悬空几何`。
- **关键参数**：`cn_strength` 默认 **0.5**（0.45~0.55；>0.7 灰模会被 SDXL 当雕塑，人物消失）；特写镜不上 depth，FaceID 直出。
- **命令**：
  ```bash
  python app/tools/blockout_gen.py <ep_dir> --force
  python app/tools/blockout.py <ep>/blockout.json --out <ep>/blockout
  ```

### ④ 配音与节奏（`pro_audio.py` / `tts`）
- **做什么**：角色音色 TTS → 逐句真实时长 → 按 0.25s 拍点重定时 → SFX/BGM/环境床混音 → -14 LUFS。
- **为什么**：**音频先行**才能避免「画面时长拍脑袋、字幕漂移、口型对不上」。镜头时长=语音+pad。
- **产出**：`audio/{sXX.wav, timeline.json, beats.json, sfx_plan.json, master_preview.wav}`。
- **坑**：多角色音色必须在批量 TTS 前由用户确认；对话镜 `voice_at=0`，旁白镜 0.12s。

### ⑤ 关键帧（`make_keyframes.py` / `pro_local.depth_txt2img`）
- **做什么**：SDXL 出每镜首帧（可选落幅帧 `last_prompt` 做 FLF 动作控制）。
  - 写实底模：**Juggernaut-XL**（`majicMIX realistic` 是 SD1.5，拉 832×1216 必出塑料感）。
  - 角色身份：IP-Adapter **FaceID**；场景风格：IP-Adapter Plus（style transfer）。
  - 空间结构：**ControlNet-depth**（`--control depth <img>` 或 shot `control` 字段），强度 `cn_strength` 0.5。
  - 角色参考：`refs/<cid>.png`（白底全身，不挂建筑 LoRA）。
- **为什么**：图生视频的「首帧」决定成片 70% 的观感；结构靠 depth、长相靠 FaceID、气质靠风格锚定。
- **坑**：ControlNet args 要用字符串（pydantic）；特写不挂 depth；FaceID 高权重会出双脸/怪异眼（0.4~0.6）。

### ⑥ 图生视频 i2v（`drama_i2v.py` / `i2v_gen.py`）
- **做什么**：首帧 + 提示词 + 动作编排 → 短视频片段。
  - 本地 8G：Wan2.2 **TI2V-5B**（8 步 Turbo LoRA，4n+1 帧，720×1280，**25fps**）。
  - DSW A10：Wan2.2 **A14B** high/low 双专家（4 步 lightx2v，720×1280，25fps）——升级款。
  - 支持 **FLF**（首尾帧控制动作起止）。
- **为什么**：让画面真正动起来（呼吸/转头/衣角/落叶），否则就是 PPT。
- **坑**：8G 卡不能用 `_scaled` fp8 权重（必花屏）；必须普通 fp8；comfy-aimdo 新版要 `--disable-pinned-memory --disable-fast-disk`；
  手部畸形常是 i2v 幻觉（道具/空镜改静帧 zoompan）；帧数 `ceil(dur*25)` 对齐 4n+1 且 ≥镜头时隙。

### ⑦ 口型同步 lipsync（`lipsync.py` / `pro_local.stage_lipsync`）
- **做什么**：LatentSync 用语音 wav 重绘嘴部（本地 1.5/256，DSW 1.6/512）。
- **为什么**：对话镜头嘴型必须跟语音；`voice_at=0` 保证嘴/声/字幕对齐。
- **铁律**：**喂给 LatentSync 的 wav 必须 `apad -t <shot.duration>` 补到整镜时隙**（输出长度=音频长度，不补就会短 0.5s → 剪辑冻结末帧 → 切点卡顿）。
- **坑**：Windows 下 `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True` 必崩 0xC0000005；
  256/512 级模型嘴部天花板是架构限制，想根治需上云 512 级 + GFPGAN 后处理。

### ⑧ 剪辑 edit（`edit.py` / `pro_local.stage_edit`）
- **做什么**：统一画布与帧率 → 每镜 conform（裁剪/慢放/补帧）→ 叠 gobo 光斑 → 调色/高光 roll-off → 字幕 ASS → 混音/转场 → 归档 → `final.mp4`。
- **为什么**：把一堆独立片段变成「同一条片子」：连续声音床、同 LUT、同节奏、无冻结帧、无重复帧。
- **关键修复（2026-12-16）**：
  - 24→25fps 用 `minterpolate=fps=25:mi_mode=blend`（替代 `fps` 滤镜的每秒重复一帧）。
  - 非口型短片段先 `setpts` 慢放 ≤1.15x 再插帧；口型镜保持原速。
  - gobo：`gblur=sigma=6` + `lut=y='190+62*val/255'`（0.75~0.99，上限 252）+ `multiply 0.32`；**必须 `format=gbrp` 上 blend**（yuv420p 上 multiply 会偏青绿）。
  - 调色链首 `curves=all='0/0 0.8/0.78 1/0.96'` 高光 roll-off 压过曝亮斑。
  - 非口型镜绝不复用残留的 `lip-*.mp4`；`src=lip` 仅当 `sh.lipsync`。

### ⑨ 成片与 ⑩ 质检（`pro_qc.py` / `pro_local.stage_qc`）
- **做什么**：P6 16 项专项验收（画布/规格/时长/台词/提示词/转场/调色/旁白/卡点/响度/字幕/归档/稳定性…）+ 新增：
  - **导演化分镜完整度**（已导演化项目：env≥3/动态≥1/动作两拍/表情/运镜）；
  - **成片重复帧**（解码小图逐帧 MAD<0.5 记重复帧；应为 0，切点容差 ≤2/镜）；
  - 基础 `drama_qc`（曝光/稳定性等）。
- **产出**：`out/pro_qc_report.md/.json`；`--strict` 失败退出码 1。

---

## 2. 为什么一些技术被选上（问题 → 技术）

| 要解决的问题 | 采用的技术 | 为什么是它 |
|---|---|---|
| 每镜背景像不同世界（空间割裂） | 3D 灰模 + **ControlNet-depth** | 深度只约束几何构图，不抢人物外观；0.45~0.55 刚好锁空间又让 SDXL 自由画 |
| 人物长得不像同一个人 | **IP-Adapter FaceID** + 角色 LoRA/参考图 | 身份与场景解耦；只锁脸不锁衣服 → 服装写进 wardrobe prompt |
| 场景风格/材质一致 | IP-Adapter Plus style transfer + scene bible | 风格加权不锁死构图；材质词必须同时写进 prompt |
| 光斑/树影跟机位一致 | blockout `light`（树冠投影遮罩）+ gobo multiply | 太阳在 3D 里定死；阴影遮罩随相机变化天然正确 |
| 口型对不上 | LatentSync + `voice_at=0` + 音频补到整镜 | 输出=音频长度；补长后剪辑无需冻结末帧 |
| 切点卡顿 | 全链 25fps + minterpolate + 音频补长 | 消灭重复帧和冻结帧 |
| 剧情干瘪/拼接感 | **导演化分镜（director_enrich）** | 每镜写清环境/天气/光/动作/表情/运镜/声音 + 景别节奏 + 连续性 |
| 场景不丰富 | scene bible + 分层母版 + 动态次要元素 | 所有镜头共享具体陈设/建筑/活物；每镜至少 1 个动态细节 |
| 悬浮门窗/怪异亮斑 | `check_floating()` + light 不含法线明暗 | 几何错误在 3D 阶段拦住；gobo 只压暗不造白斑 |
| 画面偏青/偏紫 | blend 前 `format=gbrp` | yuv420p 做 multiply/screen 会把色度平面一起混合 |
| 过曝亮斑 | curves 高光 roll-off + 逆光镜 prompt 负向 | 源已 clip 时只能重出；轻度过曝靠 roll-off |

---

## 3. 踩坑手册（按现象查）

| 现象 | 根因 | 修法（已写入代码） |
|---|---|---|
| 切点明显卡顿 | 口型片段=语音长度，比镜头时隙短 ~0.5s → `tpad clone` 冻结末帧 | lipsync 前 `-af apad -t dur` 补音频到整镜 |
| 全片每秒微顿挫 | 24fps 片段用 `fps=25` 滤镜 → 每 24 帧重复 1 帧 | i2v/still 全链 25fps；旧片源 `minterpolate=blend` |
| 画面中间白色球/横亮线 | blockout light 混了 `ndl` 法线明暗（头球/墙顶水平面） | light 只保留树冠投影遮罩；gobo lut 上限 252 |
| 门框/窗悬空 | blockout.json 门框 z 写错；手动摆几何无校验 | `check_floating()` 报 `[warn] 悬空几何`；`blockout_gen.py` 模板贴墙落地 |
| 地面过曝白斑 | i2v 逆光镜过曝 clip | 调色 curves roll-off + 改 prompt（去 flaring/加 overexposed 负向） |
| 人物消失/变雕塑 | `cn_strength` 太高（>0.7） | 默认 0.5；特写镜不上 depth |
| 整片发青绿 | ffmpeg 在 yuv420p 上做 multiply/screen | blend 前 `format=gbrp`，最后 `format=yuv420p` |
| i2v 花屏 | 用了 `fp8_scaled` 权重（comfy-aimdo 不支持逐层 scale） | 用普通 `fp8_e4m3fn` 或 GGUF |
| 口型对不上/漂移 | 口型片段短于时隙 → 后续镜头整体提前 | 音频补长 + trim 精确 + `voice_at=0` |
| 字幕溢出 | libass FontSize 按 288 行缩放，1080p 下 18≈67px | 单行 ≤16 字按标点切；FontSize 18 / MarginV 40 |
| 拼接帧率/时基乱 | 各片段 fps/timebase 不一致 | 统一 `fps=25` + `setpts=PTS-STARTPTS` + 同编码参数 |
| Cron 标着 ok 其实没送达 | `delivery.mode=announce` 无 target 解析到虚拟频道 `heartbeat` → 400 | 指定真实飞书 open_id 或 `mode=none`（见 TOOLS.md） |

---

## 4. 如何读一个项目（目录地图）

```
<project>/                     # 例如 E:\AI\projects\shortdrama\demo-courtyard
├─ storyboard.json             # 导演化分镜（含 scene_bible / director_review / 每镜全部字段）
├─ bible/{style,characters,scenes}.json   # 风格/角色/场景圣经（P6）
├─ blockout.json               # 3D 灰模场景 + 相机
├─ blockout/                   # depth/normal/light/previz 每镜图
├─ stills/                     # 关键帧（+ history 版本）
├─ clips/                      # raw-*.mp4（i2v）、lip-*.mp4（口型）、norm-*.mp4（剪辑归一）
├─ audio/                      # 每镜 wav/mp3、beats、timeline
├─ out/
│  ├─ director_storyboard.md   # 人可读导演分镜表
│  ├─ final.mp4                # 成片
│  ├─ subtitle.ass / qc_sheet.jpg / qc_report.md / pro_qc_report.md
│  └─ archive/                 # P6 分镜归档 NN_<名>.mp4 + index.json
└─ _tmp/                       # 临时产物（lipwav、lipsync 中间件、upscale 中间件）
```

术语速查：`shot`=镜头；`scene`=场景（同一地点的集合）；`plate`=场景母版底图；
`gobo`=投影光斑片（这里指树叶投影遮罩）；`keyframe`=关键帧（首帧）；`i2v`=图生视频；
`lipsync`=口型同步；`FLF`=首尾帧（first-last frame）控制动作；`depth`=深度图；`ControlNet`=给扩散模型加结构约束的网络。

---

## 5. 两条实现：本地 8G 与 DSW A10 24G

| 维度 | 本地 8G（`pro_local.py`） | DSW A10 24G（P6 `jimeng_pro`） |
|---|---|---|
| 写实底模 | Juggernaut-XL（SDXL） | 环境变量决定（如 illustrious_xl / Juggernaut） |
| 关键帧控制 | ControlNet-depth + FaceID + IP-Adapter Plus | `make_keyframes.py` 同源，`control` 字段/`--control depth` |
| i2v | Wan2.2 TI2V-5B（8 步 Turbo） | **Wan2.2 A14B**（4 步 lightx2v，升级款，支持 FLF） |
| 口型 | LatentSync 1.5（256） | **LatentSync 1.6（512）** |
| 配音 | edge-tts 逐句 | `pro_audio.py`（drama_tts + 节拍网格 + 古风 SFX/BGM + -14 LUFS） |
| 剪辑 | `pro_local.stage_edit` | `edit.py`（pro 调色/转场/字幕/归档 + 本轮同步的 gobo/minterpolate） |
| 导演化 | `director_enrich.py`（同一份） | 同左；`pro_script --director-llm` 编译时自动跑 |

**升级款也要守的规则**（详见 `DSW/CLAUDE_TASK_2026-12-16_3d-edit-fix.md`）：
25fps 统一、帧数 ≥ 时隙、口型音频补长、特写不挂 depth、`cn_strength` 0.5、gobo 参数、悬空校验、无重复帧。

---

## 6. 还没有解决 / 现实边界

- **精确微表情/手指细节/复杂多人打斗/真实物理接触**：本地 5B/A14B 做不到；靠镜头语言规避（特写/遮挡/快剪/空镜/声效）或云端大模型（Kling/Seedance/VACE）。
- **跨场景连续一致性**：scene bible 能锁材质/天气/光，但强一致性仍需每场景固定母版 + 参考图。
- **导演化分镜的「大师级」上限**：取决于 LLM 剧本理解 + 用户审片；`out/director_storyboard.md` 应人工过一遍再出图。

---

*本文与代码同步维护：改动流水线时请顺手更新此表的「踩坑手册」。*

---

## 7. 声音设计（2026-12-16 新增）

- **技术方案**：`docs/guides/audio-sound-design.md`（P0 分镜拍点→事件 / P1 动作吸附+场景混响 / P2 自动事件；IndexTTS-2 情绪配音）。
- **一句话**：声音和画面共用一套时间码——分镜 `sfx_plan`（at / at_ratio / speech+delta / cut / end）→ `audio_design.parse_events` 绝对时间事件 → 剪辑后用帧差峰值 `snap_events_to_motion` 把脚步/拍桌吸附到真实动作；环境床全片连续 + duck；每类音效可从 `library/<kind>/*.wav` 取变体。
- **配音**：`tts_indextts.py`（IndexTTS-2，零样本克隆 + emo_text/emo_vector/laugh + 句尾淡出 80ms + 150ms pad；批量一次加载）。本地装于 `E:\AI\engines\IndexTTS`。
- 新增踩坑：`pip` 在 7897 代理不可达时要 `NO_PROXY=*` 直连 tsinghua/aliyun；torch 只有 `2.8.0+cu128`（无 2.8.1）；ModelScope 直连 ~15-20MB/s 比代理快得多。
