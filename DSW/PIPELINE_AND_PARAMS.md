# DSW 流水线工具链与全参数记录

> 与 [README.md](README.md)（安装流程）和 [MODELS.md](MODELS.md)（模型清单）配套。
> **2026-12-15 起**：短视频/短剧唯一流程为 P6 `jimeng_pro`；旧 P4/P5 独立入口与 cinema-v2 流程已删除/停用，`short_drama.py` 默认且只运行 P6。下文 P4/P5 段落仅作共享工具与历史参数参考。
> 记录当前仓库实际使用的工具、默认参数、环境变量、阈值与产物；默认值来自代码（`app/tools/`、`deploy/avconf.py`、`deploy/env.example`），环境变量可覆盖。

---

## 1. 四条流水线模式总览

| 模式 | 启用方式 | 入口 | 默认画布 | 说明 |
|---|---|---|---|---|
| P4 `short_drama` | 已删除 | — | — | 旧横屏短剧（shots.json）独立入口已移除；底层工具仅供 P1–P3/P6 内部使用 |
| P5 `drama_anime` | 已删除独立入口 | — | — | 动漫短剧工具仍供 P6 内部（plates/keyframes/drama_i2v/lipsync/edit/qc）；不得单独作为短视频流程调用 |
| **P6 `jimeng_pro`** | **默认且唯一**（`app/tools/short_drama.py`；`PIPELINE_MODE=jimeng_pro`） | `app/tools/short_drama.py`、`pro_script/pro_audio/...` | **1080×1920@25fps（9:16）**，关键帧/i2v 720×1280 | 音频先行反向创作、节拍重定时、古风调色/字幕/混音、分镜归档、16 项 pro_qc、模板批量 |
| cinema-v2 | 已归档停用 | — | — | 旧空景 plate + BiRefNet_lite 流程，不得用于短视频；旧产物保留不覆盖 |

> 规则：短视频只解析为 P6 9:16 竖屏；`short_drama.py` 不再接受旧 `shots.json`/`video.json`，传入会直接报错；旧 P4/P5/cinema 流程不再有入口。
> 默认 `PIPELINE_MODE=jimeng_pro`（`.env`/env.example/avconf 均一致），旧值会被忽略。

### 1.1 `short_drama.py` 阶段

- 唯一阶段（P6 `jimeng_pro`）：`script | audio | plates | stills | i2v | dc | lipsync | edit | qc`；别名 `tts→audio`、`render→edit`、`sfx→audio`；支持 `--from <stage>` 续跑、`--only`、`--force`、`--script`；`--mode` 仅兼容显式 `jimeng_pro`。
- 旧 P4/P5 阶段列表已随独立入口删除；下面 P5 工具参数仅作为 P6 共享组件参考。

---

## 2. P6 `jimeng_pro` 详细改造与参数

设计/验证全文见 `docs/guides/pro-short-video-pipeline.md`，快速命令见 `docs/pipelines/P6-jimeng-pro.md`；需求蓝本 `docs/guides/jimeng-ai-drama-canvas-study.md`。

### 2.1 共享画布与常量（`pro_canvas.py`）

| 项目 | 默认值 | env 覆盖 | 说明 |
|---|---|---|---|
| 画面比例 | `9:16` 竖屏 | `PRO_ASPECT` | 旧项目无 canvas 时回落横屏 |
| 成片画布 | `1080×1920` | project/storyboard `canvas` | 分辨率、fps 合并顺序：project.canvas → storyboard.canvas → 顶层简写 |
| 帧率 | `25` | `PRO_FPS` | 全链统一 |
| 关键帧 / i2v | `720×1280` | canvas `keyframe_width/height` | 竖屏自动按比例推导 |
| 台词硬上限 | `15` 字/句 | `PRO_MAX_LINE_CHARS` | `pro_script` 编译 + `pro_qc` 检查 |
| 目标总时长 | `90` 秒 | `PRO_TARGET_DURATION` | 容差 ±8%（QC） |
| 节拍网格 | `0.25` 秒 | project/script `beat_s` | 时长吸附与卡点检查 |
| 合法转场 | `cut, match_action, dissolve, fade, fade_black, black, candle_flash, flash, wind` | — | 9 种；QC 要求至少使用 3 种 |
| 调色预设 | `retro_film_dark` | project/storyboard `color_grade` | 另含 `guofeng_soft`、`none` |
| 字幕默认 | 见 2.5 | project/storyboard `subtitle` | ASS `Default` + `Inner` |
| 归档名 | `NN_<安全名>` | shot `archive_name` | 重复自动加后缀 |

**`retro_film_dark` 滤镜链（完整参数）**：
`curves` r=`0/0 0.25/0.21 0.5/0.50 0.75/0.81 1/0.98`，g=`0/0 0.25/0.23 0.5/0.50 0.75/0.77 1/0.95`，b=`0/0.04 0.25/0.25 0.5/0.51 0.75/0.71 1/0.86`；
`colorbalance` shadows `rs=-0.04 gs=0 bs=0.07`，midtones `rm=0.03 gm=0 bm=-0.01`，highlights `rh=0.06 gh=0.03 bh=-0.05`；
`eq=contrast=1.07:saturation=0.94:brightness=-0.005`；`vignette=PI/5`；`noise=alls=4:allf=t+u`。
`guofeng_soft`：柔和曲线 + `eq=contrast=1.02:saturation=0.96:brightness=0.004` + `noise=alls=3`。

**景别/运镜映射**：`V_SEQ=("远","全","中","中近","近","特")` → `extreme wide/full/medium/medium close-up/close-up/extreme close-up shot`；运镜中英映射含 固定/static、推/push_in、拉/pull_out_slow、摇/pan、左摇/右摇、移/横移、跟、手持、微震。

### 2.2 剧本编译（`pro_script.py`）

- 输入：`script.json` + `bible/{style,characters,scenes}.json` + `project.json`。
- 命令：`python tools/pro_script.py <ep_dir_or_script.json> --compile [--strict]`；`--from-audio` 读取 `audio/beats.json` 回写 `audio_sync`；`--script` 显式指定。
- 每镜生成：`first_prompt`、`i2v_prompt`、`negative`、`refs`、`archive_name`、`sfx`、`energy`、`keywords`。
- `--strict` / 校验硬规则：台词每句 ≤15 字（逐句报错）；speaker 必须在角色表（旁白/画外音/内心/内心独白/narrator 等走旁白轨）；`transition` 必须在 9 种合法集合；场景/角色引用必须存在；镜头数 6–12；编译遇任何错误/告警退出码 1。
- 能量/运镜：高能词（冷笑/嘲讽/愤怒/爆发/震惊/狠/厉/哽咽/嘶/怒/急）与低能词（平静/克制/低沉/温和/压抑/沉默/冷淡）影响运镜提示；`--from-audio` 把语音起止、停顿、语速、情绪能量写入 `audio_sync` 并设置 `cut_on_beat`。
- 保留旧 storyboard 已生成片段路径（重编译不丢已出素材）。

### 2.3 音频先行（`pro_audio.py`）

- 命令：`python tools/pro_audio.py <ep>/storyboard.json [--no-tts] [--no-mix] [--retime-only] [--keep-tts]`。
- TTS：复用 `drama_tts.run`，角色音色来自 `characters.json.voice`；旁白默认 `edge:zh-CN-YunjianNeural`（`DRAMA_NARRATOR_VOICE`）；采样 24 kHz；`LEAD_IN=0.30s`；逐句 `emotion`。
- 节拍重定时 `retime_to_beats(beat=0.25)`：
  - 语音尾 + 约 0.24–0.30s 余量，向上取整到 0.25s 拍；
  - 时长模式 `duration_mode`：`planned`（按分镜计划）/ `audio`（纯语音驱动）/ `target`（按计划占比分配到 `target_duration`，最后微调使总长精确到拍）；
  - 裁剪/补齐每镜 wav，写回 storyboard `duration`；
  - 旁白占比上限 `NARRATION_MAX=0.20`，超限直接中止；
  - 输出 `audio/timeline.json`、`beats.json`、`sXX.wav`、`audio_report.json`。
- 反向分镜：`pro_script --from-audio` 生成每镜 `audio_sync`（语音起止、停顿、语速、能量、卡点）。
- 古风程序化音效库（`SFX_ALIASES` 中文/英文别名）：`slap`(耳光 0.45s)、`cup_clink`(酒杯碰撞 0.7)、`cup_shatter`(碎裂 1.1)、`strings_tension`(弦乐 4.0)、`heartbeat`(2.0)、`candle`(烛火 2.5)、`drum_hit`(大鼓/爆发鼓点 0.9)、`drum_roll`(3.0)、`pulse`(电子脉冲 3.0)、`needle`(银针破空 0.55)、`bell`(钟鸣 2.6)、`wood_break`(木门碎裂 0.9)、`sword`(利刃 0.9)、`paper`(纸张 1.0)、`rain_drop`(雨滴 2.0)、`guqin`(古琴 6.0)、`room`(20)、`wind`(20)、`rain`(20)、`whoosh`(0.9)、`footsteps`(10)、`door`(1.6)。
- BGM 预设：`tense_guqin`(24s)、`dark_drum`(24)、`suspense_pulse`(20)、`bgm_pad`(20)，中文别名 古琴/压抑/暗黑鼓/悬疑脉冲/pad。
- `build_sfx_plan`：项目/分镜 `audio_design` + 每镜台词触发事件 + 转场 `wind/whoosh`（默认 `gain_db=-18`）+ 高能镜兜底鼓点（`-18`）；事件默认 -11 dB（重音 slap/cup_shatter/drum_hit）否则 -15 dB（可配 -14）。
- 混音 `mix_audio`（48k 立体声）：
  - 对白先 `loudnorm=I=-12:TP=-1.5:LRA=7`；
  - 环境床默认 `room -34 dB`（fade 1500ms，duck）+ 项目覆盖如 `rain -31 dB`；BGM 默认 `bgm_pad -30 dB`（项目模板 `tense_guqin -29 dB`），循环淡入淡出；
  - 环境床 duck：`sidechaincompress=threshold=0.03:ratio=6`；BGM duck：`threshold=0.02:ratio=8`；
  - 事件音按时间 `adelay` + 增益；
  - 总混 `amix=inputs=N:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=9,alimiter=limit=0.95`；
  - 输出 `audio/master_preview.wav`（90s 实测 -13.8 LUFS）。
- 素材根：`$SFX_ASSETS` 或 `$AV_DATA/assets/sfx`，生成缓存 `generated/pro/`；`library/` 可放真实素材优先使用。

### 2.4 场景板 / 竖屏关键帧 / i2v / 动态漫 / 口型

- `scene_plates.py`：
  - 生成 `wide` 广角 1920×1080（SDXL Checkpoint，`dpmpp_2m` + `karras`，默认 steps 28、cfg 5.5、denoise 1.0；scene 可写 `plate_steps/plate_cfg/plate_seed`）；
  - 竖屏裁切：A/B/OTS 各 **608×1080** 竖条（映射 720×1280 关键帧），输出 `scenes/<sid>/plates/{wide,A,B,OTS}.png` + `plates.json`；
  - 缓存记录 `crop_aspect`；画幅变化可从 wide 离线重裁，不重跑大图；`--force` 才重出；`--only scene_id`、`--seed`、`--keep-comfy`。
- `make_keyframes.py`：
  - 画布感知输出 720×1280（旧 1280×720）；已有尺寸不符自动重出；
  - 参数：`--denoise 0.55`、`--steps 28`、`--cfg 5.5`、`--seed 20261215`、`--ref-weight` 默认 `KEYFRAME_REF_WEIGHT=0.28`、`--lora path:weight`（可多次）、`--control TYPE IMG`、`--only`、`--force`、`--no-gate`、`--no-regional-ipa`、`--keep-comfy`；
  - 场景板 img2img：`IPAdapterAdvanced`，`weight_type=linear`，`end_at=IPADAPTER_END 0.5`，`embeds_scaling=K+V`，方案板 ref 实际加载 `KEYFRAME_REF_WEIGHT`；无角色镜 denoise ≤0.45，有角色镜未指定时 `KEYFRAME_DENOISE=0.80`；有脸镜 seed 重试最多 `KEYFRAME_TRIES=8` 次直到检测到人脸（每次 seed +7919），CLIP 相似度门禁 `KEYFRAME_CLIP_MIN=0.75`；多角色走区域 prompt/IP-Adapter。
  - 角色参考：`refs/<cid>.png`；FaceID 由 `sd_gen`/`make_charrefs` 提供。
- `drama_i2v.py`：
  - 画布尺寸取关键帧 720×1280；
  - 默认引擎 `WAN_ENGINE=wan22_a14b`（Wan2.2 A14B I2V high/low 双专家，`euler/simple`，`steps=WAN_STEPS=4`，`cfg=WAN_CFG=1.0`，`shift=8.0`，split=steps//2，LoRA `Wan22-A14B/lightx2v_{high,low}_noise_4step.safetensors` strength 1.0）；缺失/显存不足自动降级 `wan22_5b` 并打 `[warn] fallback wan22_5b`；
  - 帧数：默认 81 帧（fps=24），`4n+1` 对齐，17–121 帧（`--frames` 可覆盖）；A14B 负向默认 `deformed hands, extra fingers, extra limbs, text, watermark, face distortion, flicker`；
  - 候选 `WAN_CANDIDATES=2`（`--candidates` 覆盖），`--no-lowvram` 关闭低显存策略，`--only`、`--force`、`--keep-comfy`；
  - 输出 `shots/<sid>/clip_*.mp4`（libx264 crf16 yuv420p 24fps，去音轨）；FLF / end 帧按项目配置。
- `dynamic_comic.py`：`mode=dynamic_comic` 镜头；fps 25（跟随画布）；参数 `--steps 20`、`--guidance 1.5`、`--only`、`--force`；输出动态漫片段并写 meta 分辨率。
- `lipsync.py`：
  - `--mode drama_anime` 默认 LatentSync 1.6（512）：`LAT_CONFIG=configs/unet/stage2_512.yaml`，`LAT_RESOLUTION=512`，`LAT_CKPT=checkpoints/latentsync_unet.pt`，`LAT_VAE=.../sd-vae-ft-mse`；推理 `LS_WINDOW=16` 帧、每窗 20 步、guidance 1.5；`--tail 0.25`；`--steps 20`、`--guidance 1.5`、`--no-deepcache`、`--engine musetalk|latentsync`；
  - P5 规则：只对 `中近/近/特` 景别跑口型；跳过 `dynamic_comic`、无台词、旁白、`画外音/内心/内心独白/narration`、缺片段、未检出正面人脸；记录 skip_reason；
  - 混合嘴部蒙版（禁止整脸粘贴）；8G 下 MuseTalk `BATCH=4`。
- `normalize_clips.py`：25fps 口型片段光流补帧到项目 fps（`--fps 30` 默认，`--interp`）；P6 25fps 链通常无需改变帧率。

### 2.5 剪辑 / 调色 / 字幕 / 混音 / 归档（`edit.py`）

- 命令：`python tools/edit.py <storyboard.json> [--draft]`。
- 画布动态 `W/H/FPS`；片段首尾裁剪 `EDIT_TRIM_HEAD=3` 帧、`EDIT_TRIM_TAIL=5` 帧（按帧率换算秒）；不足目标时长轻微慢放（最多 1.6× `setpts`）再 `tpad clone` 补齐；过长直接裁。
- 转场（转场滤镜作用于片段头部/尾部）：
  - `cut` / `match_action`：无滤镜硬切；
  - `dissolve`：`fade=t=in:st=0:d=0.35`；
  - `fade`：`fade=t=in:st=0:d=0.60`；
  - `black` / `fade_black`：`fade=t=out`，时长 `min(0.65, max(0.2, dur*0.25))`；
  - `flash`：白闪 `fade=t=in:st=0:d=0.16:color=0xFFFFFF`；
  - `candle_flash`：暖色闪 `fade=t=in:st=0:d=0.24:color=0xFFD9A0`；
  - `wind`：冷色风闪 `fade=t=in:st=0:d=0.30:color=0xD6E4EE`。
- 调色：pro 模式在单镜 conform 阶段一次完成 `retro_film_dark`（`color_grade.preset` 可改），成片只烧字幕避免二次压缩。
- 编码：pro 非 draft 单镜 `libx264 -preset fast -crf 18 -maxrate 18M -bufsize 36M -pix_fmt yuv420p`；成片 `-preset medium -crf 18 -maxrate 20M -bufsize 40M`（防胶片颗粒体积失控）；draft `veryfast crf20`。
- ASS 字幕（`write_drama_ass`，动态 `PlayResX/Y = canvas W/H`）：
  - 字体优先 `LXGW WenKai → LXGW WenKai TC → AR PL UKai CN → AR PL UMing CN → Noto Serif CJK SC → Source Han Serif SC → Noto Sans CJK SC`，缺失回落 `fc-match :lang=zh`（本机为文泉驿正黑）；
  - `Default`：底部居中，字号 42（`dialogue_size`），白字 `&H00FFFFFF`，黑描边 3，粗体，`BorderStyle=1` 无底框，`MarginV=150`（竖屏）/108（横屏），左右 60；
  - `Inner`：左侧中上，字号 26（`inner_size`），淡金 `&H00F2F6FF`，描边 2，左对齐 `Alignment=4`，`MarginL=36`，无底框；
  - 单行 ≤16 字，按标点切分（`split_cue`），`WrapStyle=2`；内心/独白由 `pro_canvas.shot_is_inner` 判定。
- 混音：pro 模式调用 `pro_audio.mix_audio`（失败回落旧混音并记日志）；旧模式对白 -12 LUFS → room/pad duck → -14 LUFS。
- 分镜归档：`out/archive/NN_<archive_name 安全名>.mp4`（重复加后缀）+ `out/archive/index.json`（镜号/片段/起止/时长/转场/模式/场景/角色/尺寸/能量/音效）；`out/edit_report.json` 记录画布、调色是否生效、转场、卡点、混音模式、字幕配置、归档列表、成片时长。

### 2.6 专项 QC（`pro_qc.py`，16 项 + 基础 drama_qc）

命令：`python tools/pro_qc.py <storyboard.json> [--final <mp4>] [--no-base] [--strict]`；输出 `out/pro_qc_report.md` / `.json`。

1. 竖屏画布 9:16 1080×1920@25fps（可配置 `allow_horizontal` 放行）
2. 成片规格：h264 / yuv420p / 分辨率 / fps
3. 时长对齐 timeline ±0.5s
4. 台词单句 ≤15 字
5. 每镜 `first_prompt/i2v_prompt/negative` 齐备
6. 镜头数 6–12
7. 目标时长 90s ±8%
8. 转场合法且使用 ≥3 种
9. 色板非空 + 调色实际生效（`grade_applied`）
10. 旁白占比 ≤20%
11. 卡点：存在切点且全部在 0.25s 拍点
12. 成片响度 -14 ±2 LUFS
13. 音频为 `pro_audio` 混音且事件音计划存在
14. 字幕：PlayRes 正确、Default/Inner 样式、无底框、底部台词、内心侧边小字、单行 ≤16 字
15. 分镜归档：index/文件/命名/分辨率/时长完整
16. 逐镜闪烁/稳定性：2fps 灰度帧间 MAD，去首尾采样，中位数 ≤ `PRO_QC_STAB_MEDIAN_MAX=26` 且 p95 ≤ `PRO_QC_STAB_P95_MAX=62`

`--strict` 时任何 FAIL 退出码 1。

### 2.7 模板与批量（`pro_template.py`）

- 内置模板 `gufeng_zhaidou`：8 镜 / 90 秒 / 4 角色（苏清月、苏玉瑶、侯爷、神秘人）/ 3 场景（苏府正厅、回廊、庭院）；9:16 1080×1920@25，关键帧 720×1280；`duration_mode=target`、`beat_s=0.25`、`max_line_chars=15`；风格 `gufeng_zhaidou_dark`（东方古典、高对比、冷色暗金、negative 含现代服饰/赛博朋克/塑料感等）；调色 `retro_film_dark`；字幕字号 42/26、MarginV 150、Inner MarginL 36、outline 3、max_chars 16、box false、bold true；音频 `room -34` + `rain -31` + BGM `tense_guqin -29` duck。
- 命令：
  - `python tools/pro_template.py init <ep_dir> --template gufeng_zhaidou --episode 1 --title <片名> [--force] [--no-compile]`
  - `python tools/pro_template.py batch <pilot_dir> <out_root> --episodes 10 --start 2 [--prefix ep] [--template ...] [--title ...] [--force] [--no-compile]`
  - `python tools/pro_template.py list`
- `batch` 以样片为母版克隆 project/script/bible 并重写 `_EPxx`，逐集编译；**正式量产前每集剧本/角色/音色必须用户确认**。

---

## 3. P5 动漫短剧与通用工具参数（`drama_anime` / P4 共用）

### 3.1 工具一览

| 工具 | 作用 | 关键默认值 / 参数 |
|---|---|---|
| `asset_bible.py` | bible 校验 + prompt 拼装；`--check`、`--prompts` | 景别集合 `远/全/中/中近/近/特`；支持 `geography / wardrobe_lock / screen_direction / refs`；转场接 `pro_canvas.VALID_TRANSITIONS` |
| `scene_plates.py` | 每场 1 张 1920×1080 广角 → wide/A/B/OTS | SDXL `dpmpp_2m`+`karras`，steps 28、cfg 5.5、denoise 1.0；`--force/--only/--seed/--keep-comfy` |
| `make_charrefs.py` | 每角色生成 `refs/<cid>.png`（全身正面白底，无建筑 LoRA） | `--force`；供 IP-Adapter / FaceID 参考 |
| `make_keyframes.py` | 场景板 img2img + 角色参考 | `steps=28 cfg=5.5 denoise=0.55 seed=20261215`；IPA 权重 0.28、end 0.5、embeds K+V；有角色默认 `KEYFRAME_DENOISE=0.80`；无角色 ≤0.45；有脸重试 `KEYFRAME_TRIES=8`（seed+7919）；CLIP 门禁 `KEYFRAME_CLIP_MIN=0.75`；`--lora path:weight`、`--control TYPE IMG`、`--only/--force/--no-gate/--no-regional-ipa/--keep-comfy` |
| `sd_gen.py` | P4/P5 静帧生成（SDXL FaceID） | SDXL 底模 Juggernaut；`SDXL_FACEID_WEIGHT=0.68`、`SDXL_FACEIDV2_WEIGHT=0.85`；`--engine sd15|sdxl`、`--backend auto|comfy|a1111`、`--seed -1`、`--only`、`--plan`、`--skip-existing` |
| `make_depth.py` | Depth Anything V2 Small ONNX 深度图 | 模型 `DEPTH_ONNX`，输入 518，ImageNet mean/std；`image out --model` |
| `make_pose.py` | OpenPose 骨架图生成（ControlNet openpose） | 人物名/输出 + `--cx/--cy/--scale/--flip/--dx/--dy` |
| `drama_tts.py` | 逐句对白 TTS + timeline/cues | SR 24000；`LEAD_IN=0.30`、`TAIL_PAD=0.35`、`LINE_GAP=0.18`；旁白默认 `edge:zh-CN-YunjianNeural`（`DRAMA_NARRATOR_VOICE`）；`--only`、`--no-gate`；旁白轨占比 ≤20% |
| `drama_i2v.py` | Wan2.2 A14B / 5B 图生视频 | A14B：steps 4 / cfg 1.0 / shift 8.0 / euler+simple / 双专家 split steps//2 / LoRA strength 1.0 / 帧 81（4n+1，17–121）/ 负向 `A14B_NEG`；5B 回退 `uni_pc`+separate decode + Turbo LoRA；`WAN_CANDIDATES=2`；`--only/--force/--candidates/--frames/--keep-comfy/--no-lowvram` |
| `dynamic_comic.py` | 2.5D 动态漫/定格 | fps 25；steps 20、guidance 1.5；`--only/--force` |
| `lipsync.py` | 口型（LatentSync 1.6 512 / MuseTalk 回退） | 见 2.4；`--mode legacy|drama_anime`、`--engine musetalk|latentsync`、`--steps 20`、`--guidance 1.5`、`--tail 0.25`、`--no-deepcache`、`--only/--force/--dry-run` |
| `face_gfpgan.py` | GFPGAN v1.4 修脸 | 模型 `GFPGAN_PATH`；`blend=0.7`；`--only/--force`；支持 video.json 批量或单 clip |
| `upscale.py` | RealESRGAN 超分 | `--engine torch|esrgan|ffmpeg` 默认 torch；模型 `RealESRGAN_x4plus.pth`（可 `--model`）；目标默认 1920×1080（`--width/--height`）；`--only/--force/--batch/--fast/--dry-run` |
| `normalize_clips.py` | 光流补帧统一 fps | `--fps 30` 默认、`--only`、`--interp` |
| `edit.py` | 旧/新剪辑（P4/P5/P6/cinema 共用） | 见 2.5；`--draft` |
| `sfx_mix.py` | 旧 P4 音效混音/程序化库 | SR 48000；`--auto`、`--plan`、`--out`、`--in-place`、`--gen`、`--list`、`--dry-run`、`--assets`；`SFX_ASSETS` 默认 `/opt/assets/sfx`（部署 `.env` 可设到 `$AV_DATA/assets/sfx`） |
| `drama_qc.py` | 基础 QC（画布规格/黑帧/音轨等） | `--final`；被 `pro_qc --no-base` 跳过 |

### 3.2 质量卡口（P4/P5/cinema-v2）

| 卡口 | 工具 | 默认阈值/规则 |
|---|---|---|
| 动态完整性 | `check_motion.py` | 320×176 灰度相邻帧中位差与 p99 **都 <0.8** 才算静帧；全片静帧时长占比上限 `--max-static-share 0.10`（10%）；`--warn-only`；`short_drama --stage all` 在 render 前自动跑，FAIL 不渲染 |
| 身份一致性 | `check_cast.py` | insightface buffalo_l；参考脸相似度阈值 `--threshold 0.45`，混淆 margin `--margin 0.05`；`--mode stills|clips|both`；片段只对正脸/微侧脸（`|yaw|<=0.35` 且 `pitch<=0.72`）比对；双人镜按人匹配；低头/转头不误报 |
| 场景一致性 | `check_scene_consistency.py` | 静帧/末帧 mask 外背景与 plate 裁切缩放后 MAE ≤ `--mae 6.0`（0–255）；`--clips` 检查 5%/50%/95% 帧低频背景（缩 64×36）MAE ≤ `--clip-mae 26.0`；`--warn-only` |
| 旁白比例 | `drama_tts.py` / `pro_audio.py` | 旁白轨占比 ≤ `NARRATION_MAX=0.20` |
| KEYFRAME 门禁 | `make_keyframes.py` | CLIP 相似度 ≥0.75、人脸存在；`--no-gate` 可关 |
| 关键帧审批 | `short_drama --stage review` | `approvals.json` 状态 待检查/已确认/用户否决 + 版本号；i2v 默认只跑已确认；重出 stills 自动置回待检查并版本 +1 |

### 3.3 cinema-v2（`cinema_prep.py` + `cinema_stills.py` 及 FLF 链）

- `cinema_prep.py`：
  - 输入 `screenplay.json` + 上级 `series.json`；`--compile --strict` / `--check` / `--json`；同步 `end_src/end_crop/end_compose/camera_move` 等到 `video.json`；
  - 校验：禁止旁白/解说镜；对白台词建议 ≤16 字（硬上限 30）；无台词动作/反应/空镜须 `duration_s`（建议 1.0–4.0s，允许 0.8–5.0s）；`lip=true` 必须有台词且说话人在 cast；口型镜动作禁止 `回头/转身/背对/背向/侧对/侧身/转过头/转过去/走开/离开画面/夺门而出/扭头`；相邻镜头不得 plate/crop/景别完全相同（防跳切）；同场必须换景别；`end_crop` 必须合法四元数；估算台词时长 `CPS=4.2` 字/秒；
  - FLF：未给 `end_crop` 时末帧=首帧（固定机位）；给了则推/拉镜，末帧复用首帧 `out/gens/` 人像生成图。
- `cinema_stills.py`：
  - 生成分辨率 `W=1344,H=768`，输出画布 1920×1080；SDXL 底模 Juggernaut；风格 `photorealistic cinematic film still, 35mm...`；plate negative 排除人物/车辆/西方建筑；
  - 每场一张空景 plate；人像 SDXL img2img 默认 `steps=30, cfg=5.5, denoise=0.62, dpmpp_2m+karras`，HiRes 1.35× / denoise 0.32；
  - FaceID + masked latent inpaint：`IPAdapterUnifiedLoaderFaceID preset=FACEID PLUS V2 lora_strength=0.6`，`IPAdapterFaceID weight`（初次 `max(0.44,min(0.50, faceid_weight*0.68))`，默认 faceid_weight 0.70）、`weight_faceidv2=0.85/0.9`；mask 形状/默认 bbox 按景别；BiRefNet_lite 抠像后按 bbox 贴回 plate，背景逐像素锁定；生成 2 个 seed 按脸大/朝向/参考脸相似度选优；头部放大 768 FaceID 二次固化；3/4 侧脸/低头允许避免“证件照”；
  - 默认 bbox 示例：establishing `[0.42,0.28,0.58,0.95]`、medium `[0.24,0.06,0.76,1.0]`、close `[0.16,0.0,0.84,1.0]`、ots `[0.34,0.02,0.82,1.0]`；
  - 命令：`--plates-only [--force]`（每场空景 plate）、`--hero N`（先试一镜）、`--only 1,3`、`--scenes S1,S2`、`--skip-existing`、`--force`；
  - 已知边界：只有 `--plates-only --force` 才重出 plate；不覆盖用户旧 ep01，试片在 `data/projects/shortdrama/第九特区/ep01_cinema/out/final.mp4`。

---

## 4. 环境变量总表（`.env` / `avconf.py`）

| 变量 | 默认（DSW/代码） | 作用 |
|---|---|---|
| `AUTOVIDEO_ROOT` | 仓库/app 或 `/opt/autovideo` | Remotion 引擎根（含 src/public/package.json） |
| `AV_DATA` / `AV_SCRATCH` | `/data/projects` / `$AV_DATA/_scratch` | 产物 / 临时 |
| `AV_MODELS` | `/models`（DSW `/mnt/workspace/models`） | 模型根 |
| `COMFY_DIR` / `COMFY_ROOT` / `COMFY_URL` / `COMFY_PY` | `/opt/ComfyUI/ComfyUI` / ... / `http://127.0.0.1:8188` / 空 | ComfyUI 源码、服务 URL、解释器 |
| `LAT_ROOT` / `LAT_PY` / `LAT_WORK` | `/opt/LatentSync` / `$LAT_ROOT/.venv/bin/python` / ... | LatentSync 代码/venv/工作目录 |
| `LAT_CONFIG` / `LAT_CKPT` / `LAT_RESOLUTION` / `LAT_VAE` | `configs/unet/stage2_512.yaml` / `checkpoints/latentsync_unet.pt` / `512` / `/models/LatentSync/sd-vae-ft-mse` | LatentSync 1.6 512 配置 |
| `SD_PY` / `DEPTH_ONNX` / `GFPGAN_PATH` | 空 / `/models/depth/dav2_small/model_fp16.onnx` / `/models/GFPGAN/GFPGANv1.4.pth` | 工具路径 |
| `PIPELINE_MODE` | `short_drama` | 默认流水线模式 |
| `SD_CKPT` / `SD_STYLE_LORA` | `illustrious_xl` / 空 | 动漫底模 `Illustrious-XL-v2.0.safetensors`；国风 LoRA `guofeng` → `GuoFengChaHua_sdxl.safetensors` |
| `WAN_ENGINE` / `WAN_STEPS` / `WAN_CFG` / `WAN_CANDIDATES` | `wan22_a14b` / `4` / `1.0` / `2` | i2v 引擎与采样 |
| `NARRATION_MAX` | `0.20` | 旁白时长占比上限 |
| `KEYFRAME_REF_WEIGHT` / `IPADAPTER_END` / `IPADAPTER_EMBEDS` | `0.28` / `0.5` / `K+V` | IP-Adapter Plus 关键帧控制 |
| `KEYFRAME_DENOISE` / `KEYFRAME_TRIES` / `KEYFRAME_CLIP_MIN` | `0.80` / `8` / `0.75` | 关键帧重绘/人脸重试/CLIP 门禁 |
| `AV_MAX_STATIC_SHARE` | `0.10` | 动态完整性静帧占比上限 |
| `EDIT_TRIM_HEAD` / `EDIT_TRIM_TAIL` | `3` / `5` 帧 | 剪辑首尾裁剪 |
| `PRO_ASPECT` / `PRO_FPS` / `PRO_TARGET_DURATION` / `PRO_MAX_LINE_CHARS` | `9:16` / `25` / `90` / `15` | P6 全局默认 |
| `PRO_QC_STAB_MEDIAN_MAX` / `PRO_QC_STAB_P95_MAX` | `26` / `62` | P6 逐镜稳定性阈值 |
| `DRAMA_NARRATOR_VOICE` | `edge:zh-CN-YunjianNeural` | 旁白音色环境变量补充 |
| `SFX_ASSETS` | `/opt/assets/sfx`（旧）或 `$AV_DATA/assets/sfx`（pro） | 音效素材根 |
| `FFMPEG` / `FFPROBE` / `GFPGAN_PATH` | PATH / 上述 | 外部程序与权重 |
| `LLM_BASE` / `LLM_MODEL` / `LLM_KEY` | `http://127.0.0.1:8000/v1` / `Qwen3-30B-A3B-Instruct-AWQ` / `sk-local-0000` | vLLM OpenAI 兼容（写剧本可选） |
| `GFPGAN_MODEL` / `REALESRGAN_MODEL` / `WAN22_5B_LORA` | 默认权重名 | 工具覆盖 |
| `MUSE_ROOT` / `MUSE_PY` | `/opt/MuseTalk/app` / `/opt/MuseTalk/venv/bin/python` | 旧 MuseTalk 回退（云上默认 LatentSync） |

> `.env` 为机器本地文件，不入库；模板见 `deploy/env.example`；安装脚本生成 DSW 实际路径与 P5/P6 默认值。

---

## 5. 输出产物结构

### P6 `<ep>/`
```
project.json / script.json / storyboard.json
bible/{style,characters,scenes}.json
audio/{sXX.wav,timeline.json,beats.json,sfx_plan.json,master_preview.wav,audio_report.json}
scenes/<sid>/plates/{wide,A,B,OTS}.png + plates.json
shots/<sid>/{first.png,last.png?,clip_*.mp4}
out/
  final.mp4
  subtitle.ass
  edit_report.json
  archive/NN_<档案名>.mp4 + index.json
  pro_qc_report.md / pro_qc_report.json
```

### P5 / cinema-v2 `<ep>/`
```
bible/..., storyboard.json / screenplay.json / video.json
scenes/<sid>/plates/...
shots/<sid>/first.png, clip_*.mp4
out/{final.mp4, audio/, qc-report.md, masks/, gens/}
```

---

## 6. 验证状态与已知限制（如实记录）

**已在当前 /mnt/workspace 环境验证**：
- 模型清单 33 行、大小合计 82,279,096,985 B；本地文件大小与 sha256 均与清单匹配（模型来源与 sha 已核对）。
- `deploy/install_dsw.sh` / `install_cloud_all.sh` / `fetch_models_ms.sh` / `check_env.py` 已更新为 33 模型、软链跟随（`stat -Lc%s`）、BiRefNet_lite 补丁、P5/P6 默认参数；脚本已通过 `bash -n` / `py_compile` 检查。
- P6 单元级/合成素材验证（详见 `docs/guides/pro-short-video-pipeline.md` 第 6 节）：模板 init、严格编译门禁、真实 edge-TTS 音频先行 + 重定时 + 混音（-13.8 LUFS）、合成 720×1280 素材剪辑 8 镜 90s（1080×1920@25）、归档/ASS、`pro_qc --no-base` PASS 16/16、模板 batch、总入口调度、旧项目画布回落兼容。
- `patch_comfy_birefnet.py` 在本机 ComfyUI 上应用并验证幂等。

**尚未在 GPU 主机端到端验证（部署后需人工抽样确认）**：
- 真实 SDXL 场景板 → IP-Adapter/FaceID/ControlNet 关键帧 → Wan2.2 A14B 720×1280 i2v → LatentSync 1.6 口型 → GFPGAN/RealESRGAN → P6 剪辑的完整画质、显存峰值与耗时；本轮 P6 验证使用合成素材。
- 古风字体（LXGW WenKai / Noto Serif CJK）在当前主机缺失，字幕回落文泉驿正黑；部署机建议安装。
- 角色 LoRA 未训练/未验证；当前 P5 使用 IP-Adapter Plus + ref 图，双人镜只挂单 ref 时另一角色仍可能漂移。
- 模板内置《宅斗》为演示脚本，不得未经用户确认直接正式生产。
- 未覆盖/删除用户旧 ep01 或既有成片。

---

## 7. 2026-12-16 修订：3D 灰模 / 拼接 / 光斑（P6 同步项）

- **3D 灰模 `app/tools/blockout.py`**
  - `light-XX.png` = 仅树冠投影的 gobo 遮罩（`0.40 + 0.60*blur(shadow_mask)`），**不再混入 ndl 法线明暗**（避免头球亮斑 / 墙顶亮线）；`previz` 才用 ndl。
  - 新增 `check_floating()`：`min.y>0.05` 且 ±0.05 内不接触其它 primitive 的 box/sphere 打印 `[warn] 悬空几何`；有告警必须修 `blockout.json`（门窗框贴墙落地）。
  - 深度归一：优先 `depth_near/depth_far` 场景级固定值，缺省才用帧内 2%~98%。
- **剪辑 `app/tools/edit.py`**
  - `conform_shot()`：帧率不一致（如 24→25）或慢放片段用 `minterpolate=fps=FPS:mi_mode=blend` 补帧，替代 `fps` 滤镜的重复帧顿挫。
  - 口型镜不做慢放（声画同步优先）；片段短于时隙先由 lipsync 阶段用 `apad -t <duration>` 把音频补到整镜时隙，剪辑端 `tpad clone` 只作 ≤2 帧兜底。
- **口型 `app/tools/lipsync.py`（DSW 待实现）**：LatentSync 输出长度=音频长度，比时隙短 ~0.5s 会造成切点冻结卡顿 → 推理前把音频补到 shot `duration`。
- 任务说明与验证清单：`DSW/CLAUDE_TASK_2026-12-16_3d-edit-fix.md`。

---

## 8. 2026-12-16 导演化分镜（P0）与流水线全景

- **导演化分镜**：`app/tools/director_enrich.py`（`pro_script.py --director / --director-llm` 编译后自动跑）
  - 每镜新增：`environment(≥3)`、`weather/sky/time_of_day/light_dir`、`layers{fg,mid,bg}`、`action{start,end}`、`expression{eyes,brows,mouth,breath}`、`camera{shot_size,angle,lens,move}`、`dynamic_elements(≥1)`、`sound{ambience,sfx}`、`negative_extra`；重写 `first_prompt`/`i2v_prompt`，保留 `original_first_prompt`/`original_i2v_prompt`。
  - 顶层：`scene_bible`（每场景不变量）与 `director_review`（满分 100，严格模式不过退出码 1）；可读分镜 `out/director_storyboard.md`。
  - LLM：`DEEPSEEK_API_KEY` 或 `LLM_API_BASE/LLM_API_KEY/LLM_MODEL`（OpenAI 兼容）；无 key 走确定性模板。
- **3D 灰模生成**：`app/tools/blockout_gen.py <ep> --force`（按 scene location 选模板 courtyard/room/stair/street；按 shot_size/angle 推机位；悬空自检）。
- **关键帧**：`make_keyframes.py` 支持 `cn_strength`（默认 0.5，env `KEYFRAME_CN_STRENGTH`）；特写（近/特）或 `depth_skip` 跳过 depth。
- **i2v**：`drama_i2v.py` 统一 25fps（帧数 `ceil(dur*25)`→4n+1，≤121）；DSW 用 Wan2.2 A14B，本地为 TI2V-5B。
- **QC**：`pro_qc.py` 新增「导演化分镜完整度」「成片重复帧(应为0)」。
- **新人必读**：`docs/guides/pipeline-mental-model.md`（全景流水线 + 技术选型原因 + 踩坑手册 + 目录地图 + 本地/DSW 映射）。
- 任务说明：`DSW/CLAUDE_TASK_2026-12-16_director-layer.md`。
