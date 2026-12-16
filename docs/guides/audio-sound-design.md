# 声音设计系统（音效同步）与 IndexTTS 情绪配音

> 目标：脚步声、呼吸声、风声、拍桌子声要**准确和剧情匹配、和人物动作一致**；配音要有**情绪、语气、笑声**，不能像干巴巴念台词，不能突然切断。
> 代码：`app/tools/audio_design.py`（P0/P1/P2 声音设计层）、`app/tools/tts_indextts.py` + `_indextts_worker.py`（IndexTTS-2 情绪配音）。

---

## 1. 总架构（声音怎么和画面同步）

```
分镜 director_enrich          audio_design                  pro_audio/sfx_mix          成片
─────────────────────   →   ─────────────────────   →   ─────────────────────   →   ─────────
每镜 sfx_plan/beats      parse_events()               build_sfx_plan()            mix_audio()
  action 两拍 + 音效        → 绝对时间事件               + 变体/混响/音高            -14 LUFS limiter
  at_ratio / speech       snap_to_motion()             mix_audio()
  / cut / end / 秒         (帧差峰值吸附)               ambience/BGM sidechain duck
```

**核心原则：声画共用一个时间码。** 声音不是事后“加的”，是在分镜阶段就把「动作拍点 + 声音事件」写成结构化数据，混音阶段按时间码落点。时间锚点四种：
- `at: <秒>`（镜头内绝对秒）；`at_ratio: 0~1`（占镜头时长比例）
- `at: "speech"` + `delta`（相对第一句台词起播，取 `audio/timeline.json` 的真实 TTS 时间）
- `at: "cut"` / `"end"`（切点 / 镜尾）

**sfx_plan 示例**（`storyboard.json` 每镜）：
```json
"sfx_plan": [
  {"type": "slap", "at_ratio": 0.18, "gain_db": -12, "label": "一拳怼在齐麟肩上"},
  {"type": "footsteps", "at_ratio": 0.28, "count": 2, "interval": 0.3, "gain_db": -18},
  {"type": "breath", "at": "speech", "delta": -0.15, "gain_db": -24},
  {"type": "heartbeat", "at_ratio": 0.05, "gain_db": -22}
]
```

---

## 2. 三层声音，三种做法

| 类别 | 例子 | 做法 |
|---|---|---|
| **环境床 ambience** | 风声、雨、虫鸣、房间底噪、雪夜风、远处狗叫 | 按 `scene_bible.location/weather/time` 选预设；全片**循环一条** + 首尾淡入淡出（切点不断崖）；对白时 sidechain duck（`sidechaincompress`） |
| **动作 one-shot** | 脚步、拍桌/耳光、开门、衣物摩擦、呼吸/叹气、杯子、剑、枪、纸 | `library/<kind>/*.wav` 真实素材优先（多文件 = 变体，随机/按 variant 选，避免重复感）；无素材用程序化合成（`synth_pro`/`sfx_mix.synth`）。脚步**序列化**（`footsteps count/interval` → 单步 `step` 事件），叠加轻微音高随机 ±5% |
| **情绪层** | BGM / pad / 鼓点 | 按 `energy` 选；-28~-30dB；duck |

**素材库目录约定**（`assets/sfx/library/` 或 `SFX_ASSETS` 指向）：  
`library/slap/01.wav, 02.wav`（变体目录）或 `library/slap.wav`（单文件）。  
生成的缓存（pro 音效）在 `assets/sfx/generated/pro/`。

---

## 3. P0：分镜 → 事件（deterministic + LLM）

- `director_enrich.py`：确定性模板用「动作关键词」映射（拍桌→slap、走/步→footsteps、呼吸/叹→breath、门→door、杯→cup_clink、纸/信→paper、剑→sword、枪→gunshot、衣/转身→cloth/rustle）生成 `sfx_plan`；有对白时自动补一条开口前轻呼吸（`at:speech, delta:-0.15`）。`--llm` 时 LLM prompt 同步要求输出 `sfx_plan`。
- `audio_design.parse_events(sb, timeline)`：把 `sfx_plan` / `sfx` / `beats` 解析成绝对时间事件；脚步按 `count/interval` 展开为若干 `step`；`breath` 默认在 `speech-0.15`。
- 默认响度（`GAIN_DEFAULT`）：slap -10 / thud -11 / drum_hit -11 / cup_shatter -12 / door -14 / gunshot -8 / step -18 / cloth -24 / rustle -22 / breath -22 / whoosh -18 / heartbeat -20 …（`gain_db` 可逐条覆盖）。

**混音层级**：对白 -12 LUFS ｜ 事件 -10~-16 dB ｜ 环境 -30~-34 dB ｜ BGM -28~-30 dB ｜ 成片 -14 LUFS + `alimiter`。

---

## 4. P1：动作吸附（sync_to_motion）+ 场景混响

**为什么要吸附**：i2v/Wan 对「动作发生在第几秒」只能近似听 prompt；靠画面帧差找到真实动作峰值，把事件挪过去 ±1 帧（人耳对 ±100ms 不敏感，但错位 0.3s 就很假）。

- `audio_design.motion_curve(video)`：ffmpeg 解码 `48x32` 灰度小帧 → 逐帧平均差值 → 归一化曲线（纯标准库，不依赖 numpy）。
- `motion_peaks()`：局部峰值。
- `snap_events_to_motion(events, ep_dir, timeline, window=0.6)`：对 `sync_to_motion=true` 的事件（step/slap/door/cloth/rustle/…，**不含** breath/语音锚点事件），在 ±window 找最近峰值吸附；报告写 `out/sfx_snap_report.json`。
- 剪辑层默认启用（`pro_audio.build_sfx_plan` / `pro_local.build_mix` 都会调用；`SFX_SNAP=0` 关闭）。
- **场景混响** `scene_reverb(location)`：courtyard/field/room/stair/street/temple 不同 `aecho` 参数（庭院短尾、室内干、楼梯/走廊长尾），让动作声“在场景里”而不是贴脸；呼吸/心跳不挂混响。

---

## 5. P2：自动事件（没有 sfx_plan 也能出声）

`audio_design.apply_auto_events(sb)` / CLI `--auto`：
- 对没有 `sfx_plan` 的镜头，按动作文本关键词（`ACTION_KEYWORDS`）生成草稿：拍桌→slap@0.45、走→footsteps@0.1、呼吸→breath@speech-0.15、门→door@0.15 …
- 有剪辑后跑 `--snap` 让这些事件吸附到真实运动峰值。
- `pro_audio.build_sfx_plan` 仍保留旧的 `energy=high` 兜底鼓点规则。

CLI：
```bash
python app/tools/audio_design.py <ep_dir> --auto      # 补 sfx_plan 写回 storyboard
python app/tools/audio_design.py <ep_dir> --plan      # 打印事件时间线
python app/tools/audio_design.py <ep_dir> --snap      # 运动峰值吸附 + 报告
python app/tools/audio_design.py <ep_dir> --auto --snap
```

---

## 6. IndexTTS-2 情绪配音（`tts_indextts.py`）

**部署**（Windows 本地，8G 卡）：
- 代码 `E:\AI\engines\IndexTTS`（index-tts main，pyproject=indextts 2.0.0，`infer_v2.py` = IndexTTS2 类）
- venv `E:\AI\engines\IndexTTS\.venv`（Python 3.10.9 + torch 2.8.0+cu128 + torchaudio 2.8.0+cu128）
- 主模型 `checkpoints/`：`gpt.pth`(3.48G) `s2mel.pth`(1.2G) `bpe.model` `config.yaml` `feat1.pt` `feat2.pt` `wav2vec2bert_stats.pt` `qwen0.6bemo4-merge/model.safetensors`(1.19G) — 来自 ModelScope `IndexTeam/IndexTTS-2`（直连 ~15-20MB/s）
- 辅助模型 `checkpoints/hf_cache/`：`w2v-bert-2.0/`(2.3G) `semantic_codec_model.safetensors`(177M) `campplus_cn_common.bin`(28M) `bigvgan/{config.json,bigvgan_generator.pt}`(449M)；`ensure_models_available()` 首次自动补齐，失败时设 `HF_ENDPOINT=https://hf-mirror.com`
- 权重下载脚本：`E:\AI\engines\IndexTTS\download_weights2.ps1` / `download_aux.ps1`（—curl `-C -` 循环 + 期望大小校验）

**API**（`indextts.infer_v2.IndexTTS2`）：
```python
tts = IndexTTS2(cfg_path="checkpoints/config.yaml", model_dir="checkpoints", use_fp16=True, use_qwen_emo=True)
tts.infer(ref_wav, text, out_wav,
          use_emo_text=True, emo_text="压抑着怒火，低声质问", emo_alpha=1.0)
# 或 emo_vector=[happy, angry, sad, afraid, disgusted, melancholic, surprised, calm]
```

**情绪/语气/笑声**：
- 情绪标签 → `EMO_VECTORS`（`angry/happy/sad/afraid/disgusted/melancholic/surprised/calm` + 中文别名）；有自由文本时优先 `use_emo_text=True, emo_text="..."`（QwenEmotion 自动生成向量，语气更自然）。
- **笑声**：`laugh=True`（或 `emotion="happy"` + emo_text 写“笑着说”）→ 句尾补「，哈哈哈。」+ happy 向量 + 高 `emo_alpha`。
- **不能突然切断**：每句合成后 `afade=t=out` 80ms 淡出 + `apad 150ms` 静音尾 + 48k mono；口型/剪辑不会再“啪”一下断掉。
- 批量：`Runner.synth_batch(ref, items, out_dir)` —— worker 只加载一次模型，按 reference 分组批量合成（避免每句重载 30s+）。
- **参考音频**：每角色 5~15s 干净人声（`refs/voice/<speaker>.wav`），推荐从 `E:\LQD2.2.8\TTS\aigc\model\ref-audio\默认\` 选（已选：秦禹=砂金、齐麟=卢卡、李司长=罗刹、老三=刃、旁白=云溪）。

**分镜字段**（local/DSW 通用）：
```json
"dialogue": "三哥，我心脏不好，熬夜受不了。",
"speaker": "qinyu",
"voice_ref": "refs/voice/qinyu.wav",
"emotion": "calm",
"emo_text": "笑着拒绝，语气不急不缓，听着客气其实一点不退",
"laugh": false,
"lipsync": true
```
本地 `pro_local.stage_tts`：设 `sb["tts_engine"]="indextts"` 或 `TTS_ENGINE=indextts` 即走 IndexTTS（按 voice_ref 分组批量），否则走 edge-tts。P6/DSW：`drama_tts.py` 需接入同样字段（见 `DSW/CLAUDE_TASK_2026-12-16_audio-indextts.md`）。

CLI 测试：
```bash
python app/tools/tts_indextts.py --ref refs/voice/qinyu.wav --text "三哥，我心脏不好，熬夜受不了。" --out a.wav --emotion calm
python app/tools/tts_indextts.py --ref refs/voice/qinyu.wav --text "这日子没法过了。" --out b.wav --laugh
python app/tools/tts_indextts.py --ref refs/voice/qinyu.wav --json lines.json --out-dir audio/
```

---

## 7. 验收（pro_qc 新增 / 人工抽检）

- **pro_qc**：`音频混音`（pro_audio plan且 events≥1）已存在；新增 `声音设计`（带音效镜头覆盖 · 事件文件缺失=0 · kinds）与 `动作吸附` 报告存在检查（仅对已导演化/含 sfx_plan 的剧生效）。`pro_local.stage_qc` 同步检查。
- **人工抽检 3 点**：①切点有没有动作声落在动作上（±100ms）；②对白时环境声是否 duck、不抢词；③句子结尾是否自然收（无“啪”断）。
- 不好只改 `sfx_plan` 的 `at_ratio/gain_db`（或 `sync_to_motion`），不用动混音代码。

---

## 8. 已知边界

- i2v 运动峰值吸附依赖帧差：镜头本身几乎不动（静帧运镜）时不会吸附（峰值 <0.3），事件按标称时间落点。
- 真实素材库需人工准备（Freesound/版权素材命名成 `library/<kind>/*.wav`）；现有 `synth_pro` 程序化音可兜底但质感不如实录。
- 场景混响用 `aecho` 近似（非卷积）；同一场景统一预设。
- IndexTTS-2 8G 显存：`use_fp16=True`；单句 3~10s 级别；长镜头多句建议拆行合成后再拼（或等 2.5 的 `duration_factor`）。
