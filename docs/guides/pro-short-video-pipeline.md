# P6 专业短视频流水线改造记录（jimeng_pro）

> 2026-12-15 落地。需求蓝本：`docs/guides/jimeng-ai-drama-canvas-study.md`
> 目标：把现有「先出图/分镜，再配音」的短剧流水线，改造成参考即梦方案的
> **音频驱动反向创作** 专业竖屏短剧流水线：9:16、台词 ≤15 字、90 秒、卡点剪辑、
> 古风电影调色、分式字幕、分镜归档、量化 QC、模板批量扩展。
>
> **更新（2026-12-15）**：旧 P4/P5 短剧独立入口与旧 skill 流程已删除；
> `app/tools/short_drama.py` 默认且只运行 P6 `jimeng_pro`，旧的 `shots.json` 会直接报错。
> 本文中的 P4/P5 对比仅作改造历史记录。

---

## 1. 现状差距分析（改造前 vs 参考方案）

| 维度 | 改造前（P4/P5） | 参考方案 / P6 目标 | P6 落地 |
|---|---|---|---|
| 创作顺序 | 先分镜/出图/时长，TTS 只填空 | 音频先行：先台词+情绪 TTS+BGM/SFX 拼 90s，再反推分镜 | `pro_script.py` → `pro_audio.py` → `--from-audio` 回写 `audio_sync` |
| 台词长度 | 无硬限制，可长句 | 每句 ≤15 字 | `script.json` 编译 + `pro_qc` 双卡口，超限直接拒绝 |
| 画幅 | 横屏 1920×1080 | 9:16 竖屏（参考 4K，本地先 1080×1920 交付） | 共享画布 `pro_canvas.py` 全链路竖屏，关键帧/i2v 720×1280 |
| 时长/节奏 | 逐镜自由时长 | 约 90s，卡点剪辑 | 25ms? 否：0.25s 节拍网格重定时；QC 检查总时长与切点 on_beat |
| 声音设计 | 旧 mix 单轨环境底噪 | 大鼓/古琴/烛火/耳光/银针/脉冲；BGM/环境随人声闪避 | `pro_audio.py` 古风程序化 SFX/BGM + sidechaincompress 闪避 + -14 LUFS |
| 转场 | 硬切 | 硬切、烛火闪屏、黑屏、风声等 | 9 种合法转场，真实 ffmpeg 过渡滤镜 |
| 字幕 | 40 号白字黑描边，统一底部 | 古风楷/宋；台词底部居中；内心独白侧边小字 | ASS 动态 PlayRes；`Default` + `Inner` 双样式；无底框；单行 ≤16 字 |
| 调色 | 简单 eq/noise | 复古胶片暗调、暗金高光、黛青阴影、朱红点缀 | `retro_film_dark` 调色预设（curves/colorbalance/eq/vignette/grain） |
| 归档 | 仅 final.mp4 | `01_反杀动态`、`02_对峙动态` 分镜归档 | `out/archive/NN_<档案名>.mp4` + `index.json` |
| QC | `drama_qc` 基础项 | 逐镜检查稳定/闪烁、风格、字幕、音频 | `pro_qc.py` 16 项专项验收 + 保留基础 QC |
| 量产 | 单集手工复制 | 先样片，再模板批量到 10 集 | `pro_template.py init` / `batch` + 内置 `gufeng_zhaidou` 模板 |

> 注：节拍网格为 **0.25s**（`beat_s=0.25`）。

---

## 2. 新流水线总览

```
script.json + bible/{style,characters,scenes}.json + project.json
        │  ① script  pro_script.py --compile --strict
        ▼
storyboard.json（jimeng_pro：每镜 first/i2v prompt、negative、refs、转场、sfx、energy、archive_name）
        │  ② audio   pro_audio.py
        │     ├─ drama_tts（角色音色/emotion，逐句）
        │     ├─ 0.25s 节拍重定时 + 目标 90s 分配 + 旁白占比 ≤20%
        │     ├─ pro_script --from-audio 反推 audio_sync（停顿/语速/能量/卡点）
        │     └─ sfx_plan + 古风 BGM/环境/事件音闪避混音 → audio/master_preview.wav（-14 LUFS）
        │  ③ plates  scene_plates.py（横版广角底图 → 竖屏 A/B/OTS 608×1080 裁切，缓存可离线重裁）
        │  ④ stills  make_keyframes.py（720×1280 关键帧 + 场景板 img2img + 角色引用）
        │  ⑤ i2v     drama_i2v.py（Wan2.2 A14B，720×1280）
        │  ⑥ dc      dynamic_comic.py（2.5D 动态漫/定格，如镜头 mode=dc）
        │  ⑦ lipsync lipsync.py --mode drama_anime（画外音/内心独白跳过口型）
        │  ⑧ edit    edit.py
        │     ├─ 每镜 conform 到画布 + 转场滤镜 + retro_film_dark 调色
        │     ├─ pro_audio 混音（回退旧 mix）
        │     ├─ ASS 字幕（Default 底部 / Inner 侧边小字）
        │     ├─ 分镜归档 out/archive/NN_<名>.mp4 + index.json
        │     └─ out/final.mp4 + out/edit_report.json
        │  ⑨ qc      pro_qc.py（基础 drama_qc + 16 项 P6 专项验收）
        ▼
out/pro_qc_report.md / .json（验收清单）
```

### 阶段与工具映射

| 阶段 | 入口 | 产物 | 关键点 |
|---|---|---|---|
| `script` | `pro_script.py` | `storyboard.json` | `script.json` + bible；严格校验台词 ≤15、角色/场景引用、转场合法、镜数 6–12；从旧 storyboard 保留已生成片段路径 |
| `audio` | `pro_audio.py` | `audio/{sXX.wav,timeline.json,beats.json,sfx_plan.json,master_preview.wav,audio_report.json}` | 台词先出；按 0.25s 对齐时长；旁白 ≤20%；古风 SFX/BGM/环境 + 闪避 + -14 LUFS；`--from-audio` 回写 `audio_sync` |
| `plates` | `scene_plates.py` | `scenes/<sid>/plates/` | 横版 1920×1080 生成一次；竖屏裁 A/B/OTS 各 608×1080；画幅变化可离线从 wide 重裁不调 ComfyUI |
| `stills` | `make_keyframes.py` | `shots/<sid>/first.png`（720×1280） | 画布感知；已有尺寸不符会重出；竖屏 contact sheet |
| `i2v` | `drama_i2v.py` | `shots/<sid>/clip_*.mp4` | 宽高取画布 keyframe 尺寸 720×1280 |
| `dc` | `dynamic_comic.py` | 动态漫片段 | 画布/帧率/缩放按 canvas |
| `lipsync` | `lipsync.py` | 口型片段 | 画外音/内心独白/旁白不跑口型 |
| `edit` | `edit.py` | `out/final.mp4`、`subtitle.ass`、`edit_report.json`、`archive/` | 转场/调色/字幕/混音/归档一体 |
| `qc` | `pro_qc.py` | `out/pro_qc_report.md/.json` | 16 项专项 + 可选基础 `drama_qc` |

---

## 3. 逐项改造内容

### 3.1 共享画布与项目配置（新增 `app/tools/pro_canvas.py`）
- 统一解析 `project.json` / `storyboard.canvas` / 环境变量：
  - 竖屏默认 `1080x1920 @25fps`（`aspect=9:16`），关键帧/i2v `720x1280`；
  - 旧项目（无 canvas 且非 jimeng_pro / 无 `script.json`）严格回落 `1920x1080 @25fps`、关键帧 `1280x720`，保证 P4/P5 不变；
  - 环境变量：`PRO_ASPECT=9:16`、`PRO_FPS=25`、`PRO_TARGET_DURATION=90`、`PRO_MAX_LINE_CHARS=15`、`PRO_QC_STAB_MEDIAN_MAX=26`、`PRO_QC_STAB_P95_MAX=62`。
- 提供合法转场集合、调色预设、字幕配置、归档安全名、内心/旁白判定。

### 3.2 音频先行与反向分镜（新增 `app/tools/pro_audio.py` + `pro_script.py --from-audio`）
- `pro_script.py`：
  - `script.json` + bible → `storyboard.json`；
  - 每镜生成 `first_prompt` / `i2v_prompt` / `negative` / `refs` / `archive_name` / `sfx` / `energy` / `keywords`；
  - `--compile --strict` 遇任何校验错误退出码 1（台词 >15、speaker 不存在、转场非法、场景/角色引用缺失等）；
  - `--from-audio` 读 `audio/beats.json`，把每镜语音起止、停顿、语速、情绪能量写入 `audio_sync`，并在高/低能量镜头追加运镜提示；设置 `cut_on_beat`。
- `pro_audio.py`：
  - 复用 `drama_tts.run` 做角色音色 + 情绪 TTS；
  - `retime_to_beats`：语音尾 + 0.30s 余量向上取整到 0.25s 拍；支持 `planned` / `audio` / `target` 时长模式；目标 90s 在拍点网格上分配/回收；裁剪/补齐每镜 wav；写回 storyboard duration；旁白占比超 `NARRATION_MAX`（默认 0.20）直接中止；
  - 古风程序化音色库：耳光、酒杯碰撞/碎裂、压抑/悬疑弦乐、烛火、大鼓、鼓点、电子脉冲、银针破空、钟鸣、木裂、利刃、纸张、雨滴、古琴泛音等（复用 `sfx_mix` 的环境/风/雨/心跳/门/脚步等）；
  - `build_sfx_plan`：项目/分镜 `audio_design` + 每镜台词触发事件 + 转场风声 + 高能镜兜底鼓点，输出 `sfx_plan.json`；
  - `mix_audio`：对白 -12 LUFS → 环境床与 BGM 循环淡入淡出 + `sidechaincompress` 随人声闪避 → 事件音 → amix → loudnorm -14 LUFS + alimiter，48k 立体声。

### 3.3 竖屏出图 / i2v / 动态漫链路
- `scene_plates.py`：保留 1920×1080 广角底图；竖屏从 wide 裁 A/B/OTS 各 608×1080，映射 720×1280 关键帧；缓存记录 `crop_aspect`，画幅变化时离线重裁，无需重跑大图。
- `make_keyframes.py`：`OUT_W/OUT_H` 动态取画布（竖屏 720×1280）；检查尺寸不一致重出；contact sheet 竖屏布局。
- `drama_i2v.py`：生成尺寸取画布关键帧宽高。
- `dynamic_comic.py`：画布宽高、FPS、局部缩放与 meta 分辨率跟随 canvas。
- `lipsync.py`：扩展跳过口型发言人：`画外音/内心/内心独白/narration` 等，匹配“内心独白侧边小字、不动嘴”的演出。

### 3.4 专业剪辑、字幕、调色、归档（改造 `app/tools/edit.py`）
- 竖屏/横屏画布动态 `W/H/FPS`；
- 转场：`cut`、`match_action`（硬切）、`dissolve`、`fade`、`black/fade_black`、`flash`、`candle_flash`（暖色闪屏）、`wind`（冷色风闪）；
- 调色 `retro_film_dark`：暗调复古胶片、暗金高光、黛青阴影、暗角与颗粒；单镜阶段一次完成，成片只烧字幕；
- ASS 字幕：动态 PlayResX/Y；`Default` 底部居中大字、`Inner` 左侧小字淡金；`BorderStyle=1` 无底框；单行 ≤16 字按标点切分；字体优先 `LXGW WenKai/AR PL UKai/Noto Serif CJK/Source Han Serif`，缺失回落系统字体（本次环境回落文泉驿正黑）；
- 混音：pro 模式直接调用 `pro_audio.mix_audio`，失败才回落旧混音并记日志；
- 分镜归档：按 `archive_name` 输出 `out/archive/NN_<安全名>.mp4`，重复自动后缀；写 `index.json`（镜号/片段/起止/时长/转场/模式/场景/角色/尺寸/能量/音效）；
- `out/edit_report.json`：记录画布、调色是否生效、转场、卡点、混音模式、字幕配置、归档列表、成片时长；
- 编码：pro 非 draft 单镜 CRF 18 + maxrate 18M/bufsize 36M；成片 CRF 18 + maxrate 20M/bufsize 40M，避免胶片颗粒导致体积失控。

### 3.5 专项 QC（新增 `app/tools/pro_qc.py`）
先跑基础 `drama_qc`（可用 `--no-base` 跳过），再执行 P6 专项 16 项检查：
1. 竖屏画布 9:16 1080×1920@25fps（可配置 `allow_horizontal` 放行）；
2. 成片规格 h264/yuv420p/分辨率/fps；
3. 时长对齐 timeline ±0.5s；
4. 台词单句 ≤15 字；
5. 每镜 first/i2v/negative 提示词齐备；
6. 镜头数 6–12；
7. 目标时长（默认 90s，容差 8%）；
8. 转场合法且 ≥3 种；
9. 色板非空 + 调色生效；
10. 旁白占比 ≤20%；
11. 卡点：存在切点且全部在拍点；
12. 成片响度 -14±2 LUFS；
13. 音频为 pro_audio 混音且事件音计划存在；
14. 字幕 PlayRes/样式/无底框/底部/内心小字/单行 ≤16 字；
15. 分镜归档 index/文件/命名/分辨率/时长完整；
16. 逐镜闪烁/稳定性（2fps 灰度帧间 MAD，去首尾采样，中位数 ≤26 且 p95 ≤62，可调）。

输出 `out/pro_qc_report.md` / `.json`，含逐项 PASS/FAIL 与验收清单；`--strict` 时 FAIL 退出码 1。

### 3.6 模板与批量（新增 `app/tools/pro_template.py`）
- 内置 `gufeng_zhaidou` 模板（8 镜 / 90 秒 / 4 角色 苏清月·苏玉瑶·侯爷·神秘人 / 3 场景 苏府正厅·回廊·庭院）：
  - 项目配置：9:16 1080×1920@25、90s、≤15 字、`retro_film_dark`、古风字幕、环境床 `room -34` + `rain -31`、BGM `tense_guqin -29` 闪避；
  - 示例台词/转场/音效/归档名覆盖参考方案核心要素（反杀、泼茶、侯爷入场、密信反击、雨夜悬念等）。
- 命令：
  - `python tools/pro_template.py init <ep_dir> --template gufeng_zhaidou --episode 1 --title 片名`
  - `python tools/pro_template.py batch <pilot_dir> <out_root> --episodes 10 --start 2`
  - `python tools/pro_template.py list`
- `batch` 以样片为母版克隆 `project/script/bible`（若样片有）并重写 `_EPxx`，逐集编译；**正式量产前仍需用户确认每集剧本/角色/音色**。

### 3.7 总入口与配置
- `app/tools/short_drama.py`：
  - 新增 `--mode jimeng_pro`、`--script`；`PIPELINE_MODE=jimeng_pro` 可设默认；
  - 目标可传 ep 目录、`script.json` 或 `storyboard.json`；
  - 阶段 `script|audio|plates|stills|i2v|dc|lipsync|edit|qc`，兼容别名 `tts→audio`、`render→edit`、`sfx→audio`；支持 `--from` 续跑、`--only` 局部、`--force` 重出。
- `deploy/avconf.py`、`deploy/env.example`：补充 P6 环境变量与说明；`deploy/run_episode.sh` 用法补充 `--mode jimeng_pro`。

---

## 4. 操作步骤（从零到成片）

> 以下命令在代码根下执行（本仓库为 `/mnt/workspace/av`，工具在 `app/tools`；
> 若按部署目录 `AUTOVIDEO_ROOT` 放置，可 `cd app` 后使用 `python tools/...`）。
> 硬性约束：剧本/分镜/音色/角色必须经用户确认后才可批量 TTS 和出图；出图先做 1 个 hero shot。

### 步骤 0 · 初始化样片（模板）
```bash
PY=/mnt/workspace/venvs/av/bin/python   # 或部署环境 .venv/bin/python
$PY app/tools/pro_template.py init /data/projects/shortdrama/<剧>/ep01_pilot \
    --template gufeng_zhaidou --episode 1 --title <片名>
$PY app/tools/asset_bible.py /data/projects/shortdrama/<剧>/ep01_pilot --check
```

### 步骤 1 · 剧本与设定确认
- 修改 `bible/{style,characters,scenes}.json`、`script.json`（或用自己的 `script.json` + `project.json`）；
- 台词每句 ≤15 字，情绪/音色/角色关系与用户确认；
- 严格编译门禁：
```bash
$PY app/tools/pro_script.py <ep_dir> --compile --strict
```

### 步骤 2 · 音频先行（先确认音色再跑）
```bash
# 先确认音色/试听 1 镜可用 --only 思路在 script/audio 前人工审 script.json；
# 生成 TTS + 节拍重定时 + 反向分镜 + 音效/BGM 混音
$PY app/tools/pro_audio.py <ep_dir>/storyboard.json
# 检查 audio/audio_report.json、audio/beats.json、audio/master_preview.wav
```
- 若调整 TTS/时长后只需重排：`pro_audio.py <sb> --retime-only`；
- 跳过 TTS 复用已有：`--no-tts`；只重定时不混音：`--no-mix`。

### 步骤 3 · 场景板（plates）
```bash
$PY app/tools/scene_plates.py <ep_dir>/storyboard.json
```
- 先确认场景 wide 图与竖屏裁切；`--force` 才重出大图。

### 步骤 4 · 关键帧（先 hero shot 1 镜）
```bash
$PY app/tools/make_keyframes.py <ep_dir>/storyboard.json --only 1
# 用户确认 hero shot 后再全量：
$PY app/tools/make_keyframes.py <ep_dir>/storyboard.json
```

### 步骤 5 · 动态视频 / 动态漫 / 口型
```bash
$PY app/tools/drama_i2v.py <ep_dir>/storyboard.json --only 1
# 确认后全量；mode=dynamic_comic 的镜头：
$PY app/tools/dynamic_comic.py <ep_dir>/storyboard.json
$PY app/tools/lipsync.py <ep_dir>/storyboard.json --mode drama_anime
```
- 8G 显存按既有规则逐镜重启 ComfyUI；24G+ 可连跑；用完停服务。

### 步骤 6 · 剪辑 + 归档 + 字幕 + 调色 + 混音
```bash
$PY app/tools/edit.py <ep_dir>/storyboard.json
```
- 产物：`out/final.mp4`、`out/subtitle.ass`、`out/archive/NN_<档案名>.mp4` + `index.json`、`out/edit_report.json`。

### 步骤 7 · 专项 QC 验收
```bash
$PY app/tools/pro_qc.py <ep_dir>/storyboard.json
# 严格模式（FAIL 退出码 1）：
$PY app/tools/pro_qc.py <ep_dir>/storyboard.json --strict
# 只看 P6 专项、不跑基础 drama_qc：
$PY app/tools/pro_qc.py <ep_dir>/storyboard.json --no-base
```
- 查看 `out/pro_qc_report.md` 验收清单，全部 PASS 才交付。
- 样片通过并经用户确认后再 `pro_template.py batch` 扩到 10 集；批量前逐集复核剧本与设定。

### 一条龙（阶段已人工确认、需要自动顺序跑）
```bash
$PY app/tools/short_drama.py <ep_dir>/storyboard.json --mode jimeng_pro --stage all
# 或从某阶段续跑：
$PY app/tools/short_drama.py <ep_dir>/storyboard.json --mode jimeng_pro --from edit
# 局部：
$PY app/tools/short_drama.py <ep_dir> --mode jimeng_pro --stage stills --only 1,3
```
- 注意：`--stage all` 会把 TTS/出图/视频全跑一遍，量产前请遵守“先确认再量产 / 先试一镜”。

---

## 5. 配置速查

| 配置 | 位置 | 默认 | 说明 |
|---|---|---|---|
| canvas | `project.json` / `storyboard.canvas` | P6 9:16 1080×1920@25，kf 720×1280 | 画布、fps、关键帧/i2v 尺寸 |
| `duration_mode` | project/script | `target` | `planned/audio/target`，target 按目标总时长在拍点分配 |
| `target_duration` | project | 90 | 目标时长秒 |
| `beat_s` | project | 0.25 | 卡点网格 |
| `max_line_chars` | project | 15 | 台词硬上限 |
| `voice_speed` / `narrator_voice` | project | 模板默认 | TTS 语速/旁白音色 |
| `audio_design` | project/storyboard | ambience room/rain + bgm tense_guqin | 环境床/BGM/事件增益与闪避 |
| `subtitle` | project/storyboard | Default 42 / Inner 26 / 无底框 / MarginV 150 | ASS 样式 |
| `color_grade` | project/storyboard | `retro_film_dark` | 预设/自定义滤镜/LUT |
| `PRO_ASPECT/PRO_FPS/PRO_TARGET_DURATION/PRO_MAX_LINE_CHARS` | env | 9:16/25/90/15 | 全局默认 |
| `PRO_QC_STAB_MEDIAN_MAX/P95_MAX` | env | 26/62 | 稳定性阈值 |
| `NARRATION_MAX` | env | 0.20 | 旁白占比上限 |

---

## 6. 本次验证记录（2026-12-15）

环境：Python `/mnt/workspace/venvs/av/bin/python` 3.10.12，ffmpeg 4.4.2，无 GPU/ComfyUI 参与本轮合成测试。

1. **编译检查**：`py_compile` 全部新增/修改工具通过（pro_canvas/pro_script/pro_audio/pro_template/pro_qc/edit/drama_qc/dynamic_comic/drama_i2v/make_keyframes/scene_plates/asset_bible/short_drama/lipsync/avconf）→ COMPILE_OK。
2. **模板初始化 + 设定校验**：`pro_template.py init /tmp/pro_pilot_test --force` 生成 8 镜 / 90.00s / 9:16 1080×1920 / 台词 ≤15；`asset_bible.py --check` → CHECK OK（4 角色 / 3 场景 / 8 镜）；`pro_script.py --compile --strict` PASS。
3. **严格门禁反例**：将台词改成 27 字后 `pro_script.py --compile --strict` 退出码 1，逐句报「台词 27 字 > 15 字」。
4. **音频先行实测（真实 edge TTS）**：8 镜 13 句；旁白 2.95s 占比 3.3% ≤20%；`retime_to_beats` 目标总长 90.00s、7 个切点全在拍点；`reverse_from_audio` 写入 8 镜 `audio_sync`；生成 17 个事件音、2 条环境床、1 条 BGM；混出 90s `audio/master_preview.wav`；`pro_qc` 测响度 **-13.8 LUFS**。
5. **剪辑合成测试（合成 720×1280 24fps 动态素材替代 GPU i2v）**：`edit.py` 跑完 8 镜 90s，耗时 5m27s（CPU，1080×1920 胶片颗粒调色偏慢；非 GPU 生成耗时）；ffprobe 成片 `1080x1920 / 25fps / h264 / yuv420p / aac 48k stereo / 90.000s`，`audio_mode=pro_audio`；`out/archive/01_反杀动态.mp4 ... 08_雨夜独行.mp4` + `index.json` 8 条；`subtitle.ass` PlayRes 1080×1920、`Default` + `Inner`、1 条 Inner 事件、单行最长 11 字；`edit_report.json` 记录 5 种转场（fade/candle_flash/wind/dissolve/fade_black + cut/match_action）与 beat cut。
6. **P6 QC**：`pro_qc.py /tmp/pro_pilot_test/storyboard.json --no-base` → **PASS 16/16**（画布/规格/时长/台词/提示词/镜头数/目标时长/转场/调色/旁白/卡点/响度/混音/字幕/归档/逐镜稳定性中位≤26且p95≤62）。
7. **模板批量**：`pro_template.py batch /tmp/pro_pilot_test /tmp/pro_batch_test --episodes 2 --start 2` 生成 ep02/ep03，均 `jimeng_pro` 8 镜 90s，编译 PASS。
8. **总入口调度**：`short_drama.py /tmp/pro_pilot_test/storyboard.json --mode jimeng_pro --stage script` 正常调用编译器；`--from` 切分逻辑按阶段表。
9. **旧流程兼容**：`pro_canvas.resolve_canvas` 对无 canvas 的旧项目 `drama_pilot` 返回 `1920x1080 16:9 @25fps`、关键帧 1280×720，行为不变。

### 尚未在本环境验证（需 GPU 主机人工确认）
- 真实模型链路的 `plates`（SDXL）→ `stills`（img2img/IP-Adapter）→ `i2v`（Wan2.2 A14B，720×1280）→ `lipsync`（LatentSync）端到端画质与显存/耗时；本轮仅验证画布参数传递与合成素材剪辑。
- 古风楷/宋字体：当前主机仅有文泉驿字体，ASS 回落 `文泉驿正黑`；部署机建议安装 LXGW WenKai / Noto Serif CJK 以获得古风观感。
- 模板内置《宅斗》为演示脚本；正式生产必须替换为用户确认的原创/授权剧本，且逐集复核台词与角色设定。
- 真实 GPU 出的片段若需身份卡口，可在 `i2v`/`lipsync` 后按现有 `check_cast`（P5）或补充 P6 参考图比对；当前 `pro_qc` 只做技术/节奏/稳定性/归档验收。

---

## 7. 改动文件清单

新增：
- `app/tools/pro_canvas.py`
- `app/tools/pro_script.py`
- `app/tools/pro_audio.py`
- `app/tools/pro_template.py`
- `app/tools/pro_qc.py`
- `docs/guides/jimeng-ai-drama-canvas-study.md`（按粘贴缓存还原的参考方案）
- `docs/guides/pro-short-video-pipeline.md`（本文件）
- `docs/pipelines/P6-jimeng-pro.md`

修改：
- `app/tools/short_drama.py`（`--mode jimeng_pro`、阶段/续跑/别名）
- `app/tools/asset_bible.py`（转场校验接 `pro_canvas.VALID_TRANSITIONS`）
- `app/tools/scene_plates.py`（竖屏裁切/离线重裁/缓存）
- `app/tools/make_keyframes.py`（画布感知关键帧）
- `app/tools/drama_i2v.py`（画布尺寸）
- `app/tools/dynamic_comic.py`（画布尺寸/帧率）
- `app/tools/lipsync.py`（内心/画外音跳过口型）
- `app/tools/edit.py`（pro 剪辑/转场/调色/字幕/混音/归档/报告）
- `app/tools/drama_qc.py`（画布规格）
- `deploy/avconf.py`、`deploy/env.example`、`deploy/run_episode.sh`（P6 配置与用法）
- `docs/README.md`、`PROGRESS.md`、`CLAUDE.md`（文档与规则）

未改动任何用户既有成片/旧 ep01；未 commit/push。
