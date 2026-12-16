# DSW Claude 任务：声音设计（P0/P1/P2）+ IndexTTS 情绪配音接入

> 日期：2026-12-16。本地已实现并测试；DSW（Linux A10 24G，P6 `jimeng_pro`）按本文件接入。
> 必读：`docs/guides/audio-sound-design.md`（完整技术方案）、`docs/guides/pipeline-mental-model.md`。

## 0. 拉代码 + 自检
```bash
cd /mnt/workspace/av && git pull && git log -1 --oneline
/mnt/workspace/venvs/av/bin/python -m py_compile app/tools/audio_design.py app/tools/tts_indextts.py \
  app/tools/_indextts_worker.py app/tools/pro_audio.py app/tools/pro_qc.py app/tools/director_enrich.py
```

已入库、可直接用：
- `app/tools/audio_design.py`：sfx_plan→绝对时间事件（`at`/`at_ratio`/`speech+delta`/`cut`/`end`；footsteps 展开为 `step` 序列；breath 默认 speech-0.15）；`motion_curve/motion_peaks/snap_events_to_motion`（帧差峰值吸附，纯标准库）；`auto_sfx_plan/apply_auto_events`（P2 自动事件）；`scene_reverb`（beach/aecho 预设）。
- `app/tools/pro_audio.py`：`build_sfx_plan` 优先用 audio_design 事件（含 `sync_to_motion` 吸附、场景混响、音高/变体、`library/<kind>/*.wav` 变体目录）；`mix_audio` 支持事件 `pitch` / `reverb_filter`；新增程序化 `step/thud/breath/cloth/rustle`；环境声可按 storyboard `audio_design.ambience`。
- `app/tools/tts_indextts.py` + `_indextts_worker.py`：IndexTTS-2 情绪配音（emo_text/emo_vector/laugh/尾淡出+150ms pad/批量一次加载）。
- `app/tools/director_enrich.py`：确定性/LLM 产出 `sfx_plan`。
- `app/tools/pro_qc.py`：新增「声音设计」「动作吸附报告」检查（仅当分镜含 sfx_plan/beats 时生效）。

## 1. DSW 上要做的

### A) P6 流程接 sfx_plan
- `pro_script.py --compile` 后 `director_enrich.py --llm` 已自动产出 `sfx_plan`；确保 `storyboard.json` 每镜有 `sfx_plan`（缺的跑 `audio_design.py <ep> --auto`）。
- 生成剪辑后（`clips/raw-<sid>.mp4` 或 `clips/<sid>.mp4` 就位），在 `pro_audio.run()` 里调用 `build_sfx_plan` 前无需改—— `build_sfx_plan` 会自动 `snap_events_to_motion`（环境变量 `SFX_SNAP=0` 可关）；把吸附报告写到 `out/sfx_snap_report.json`（`build_sfx_plan` 内部已写 `audio/sfx_plan.json`）。
- `edit.py` 用的混音 `mix_audio` 已兼容新字段（`pitch` / `reverb_filter`）。

### B) IndexTTS 接入 P6（`drama_tts.py`）
- 安装（Linux）：`pip install torch==2.8.0 torchaudio==2.8.0`（cu128）+ `pip install -e /opt/engines/IndexTTS`；模型放 `IndexTTS/checkpoints`（ModelScope `IndexTeam/IndexTTS-2` + `hf_cache/` 辅助模型，参见文档第 6 节）。
- 在 `drama_tts.py` 加分支：若 `sb.get("tts_engine") == "indextts"` 或字符/对白带 `voice_ref`：
  - 按 `voice_ref` 分组调用 `tts_indextts.Runner.synth_batch(ref, items, out_dir)`，`items` 由 `tts_indextts.prep_item(text, emotion, emo_text, laugh, alpha)` 生成，`id` = sid（或行号）。
  - `out_dir` = `<ep>/audio/`，命名与 timeline 保持一致（现在 drama_tts 的逐句命名规则照旧；若多句需先合成整镜再拼）。
  - 逐镜写入 `speech` / `duration`（沿用现有 retime 逻辑）。
- 环境变量：`INDEXTTS_ROOT=/opt/engines/IndexTTS`、`INDEXTTS_MODEL_DIR=<...>/checkpoints`、`INDEXTTS_PY`（若用独立 venv）、`HF_ENDPOINT=https://hf-mirror.com`。
- 情绪字段：`emotion`（angry/happy/sad/afraid/disgusted/melancholic/surprised/calm 或中文）→ emo_vector；`emo_text`（自由文本）优先；`laugh:true` → 句尾「，哈哈哈。」+ happy。
- 注意：IndexTTS 输出 22/24k → `synth_batch` 已 ffmpeg 转 48k mono + 尾淡出 + 150ms pad；不要再二次淡出。

### C) 参考音色
- 每角色一条 5~15s 干净人声 `refs/voice/<speaker>.wav`；旁白可用 `云溪-热门电影解说男声`。
- DSW 若没有参考库：从 ModelScope/HF 下载开放许可参考音频，或先用 edge-tts 生成参考（质量略差）。

## 2. 一条龙验证
```bash
PY=/mnt/workspace/venvs/av/bin/python
EP=/data/projects/shortdrama/<剧>/ep01
$PY app/tools/director_enrich.py $EP --llm --strict
$PY app/tools/audio_design.py $EP --auto
# ... stills / i2v / lipsync ...
$PY app/tools/pro_audio.py $EP/storyboard.json --no-tts        # 生成 sfx_plan.json + master_preview.wav（含吸附）
$PY app/tools/edit.py $EP/storyboard.json
$PY app/tools/pro_qc.py $EP/storyboard.json --strict
```
验收：`audio/sfx_plan.json` 事件≥1 且文件均存在；`out/sfx_snap_report.json` 有吸附记录；`pro_qc` 的「声音设计」「动作吸附」两项 PASS；成片听感：拍桌/脚步与画面动作±100ms、对白时环境 duck、句尾无断切。

## 3. 已知边界
- 静帧运镜镜头无运动峰值 → 吸附跳过（按标称时间）。
- `aecho` 混响为近似；素材库 `library/<kind>/*.wav` 由人准备。
- IndexTTS-2 8G 必须 `use_fp16=True`；DSW 24G 可 fp16 全速；1.6→2.5 升级仅换 `model_dir` 权重（worker 用 `infer_v2.py`，2.5 用 `infer_v2_5.py` 另行适配）。
