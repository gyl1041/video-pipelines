# P4 短剧流水线（全动态 · ~1 分钟 · 类红果）

**脚本**：`tools/short_drama.py`（总编排）+ `short_split.py`（文案拆集）
**skill**：`~/.claude/skills/video-shortdrama/SKILL.md`

## 用途
一分钟剧情短视频。**每一镜都是图生视频**，角色对话带语气，节奏紧凑。

## 与 P3 的区别
| | P4 | P3 |
|---|---|---|
| 画面 | 每镜 i2v，全片动态 | 静态图 + 少数英雄镜头 |
| 时长 | 13~18 镜 ≈ 60s（每镜 2~5s，gap 180ms） | 5~10 min |
| 配音 | 角色对话为主，**带语气（IndexTTS 优先）** | 旁白为主 |

## 一条命令跑完
```powershell
D:\APP\python\python.exe tools/short_drama.py `
  projects/shortdrama\<项目>\ep01\shots.json --stage all
# 单阶段重跑： --stage tts|stills|i2v|lipsync|face|upscale|render|qc  [--only 2,5] [--force] [--face-engine gfpgan|sdxl] [--no-face]
```

> **先改编，再分镜**：用户给的小说/文案禁止逐句搬运。按 [二次加工规范](../guides/adaptation.md) 删心理/背景/重复内容，补特写/反应镜/空镜/声音，压缩台词（单句≤30字），设计 钩子→升级→高潮→落点 的节奏。
> 写完 shots.json 先跑 `tools/adapt_check.py <shots.json>`（`--strict` 可卡流水线），通过再 TTS/出图。

## 编排（9 步，顺序不可乱）
```
shots.json（每镜含 i2v_prompt / speaker / cast / scene）
 ① tts_multi.py      多角色配音 → video.json(type=shot) + out/cues.json（回填 i2v_prompt/style/negative）
 ② sd_gen.py --engine sdxl  每镜关键帧 → <项目>\stills\
 ③ i2v_gen.py --all  全镜转动态 → <项目>\clips\        (ComfyUI 开 aimdo)
 ④ lipsync.py        MuseTalk v15 重绘嘴型（先杀 ComfyUI 独占显存）
 ⑤ face_gfpgan.py    GFPGANv1.4 整帧重建人脸（默认 engine=gfpgan，~0.7s/帧，根治 256 贴嘴嘴糊）
 ⑥ upscale.py        Real-ESRGAN 832×480 → 1920×1080
 ⑦ make_video.py --no-tts --align  Remotion 拼 clip + 烧字幕
 ⑧ sfx_mix.py        环境音/拟音/BGM 混音（有 sfx.json 用之，否则 --auto 生成）
 ⑨ qc.py             抽帧质检
final.mp4
```

> **嘴糊根治（face 阶段）**：MuseTalk 把脸缩到 **256×256** 重绘嘴型再缩放贴回，嘴/皮肤的高频细节
> 在这一步被彻底抹掉 → 成片嘴注定糊，RealESRGAN 只放大造不出唇纹。face 阶段用 **GFPGANv1.4 在整帧
> 分辨率重建**（insightface SCRFD 检测 + 5 点仿射对齐 512 → GFPGAN → 逆变换羽化贴回），`blend 0.7`
> 平衡锐度与皮肤纹理。实测嘴部清晰度 4→7.5，无重影/变形，身份一致；代价是轻度磨皮感（blend 调低更自然）。
> 仅修有出镜角色的镜头（`cast` 非空且非"旁白"），道具/空镜自动跳过。`--no-face` 跳过，`--face-engine sdxl` 回退旧 FaceDetailer。

> 声音层：人声轨不动，叠加环境床 + 事件音 + 可选 BGM，统一 loudnorm -16 LUFS。
> 详见 [../guides/sfx-and-audio.md](../guides/sfx-and-audio.md)。`--no-sfx` 关闭，`--sfx-plan x.json` 指定计划。

## 模型与参数
| 步骤 | 模型 | 关键参数 |
|---|---|---|
| ① 配音 | IndexTTS（it_narrator_m / it_zhongli）/ GPT-SoVITS / Edge | emo 向量 + alpha；speed 由 series.json 定 |
| ② 出图 | Juggernaut XL v9 + FaceID | 1216×704 · steps 40 · cfg 5.0 · hires 1.5× denoise 0.45 · FaceID 0.62/0.85 |
| ③ i2v | Wan2.1 I2V-14B **fp8_e4m3fn** + Lightx2v LoRA | 832×480 · **4 步 / cfg 1.0 / shift 8.0 / uni_pc+simple** · ≤81 帧 · ~3.5 min/镜 |
| ④ 口型 | MuseTalk v15 | 嘴部 **256×256** 固定；音频+0.25s 对齐；~55s/镜；独占 7.7G |
| ⑤ 修脸 | **GFPGANv1.4 整帧重建**（默认）/ FaceDetailer（sdxl） | gfpgan: 整帧重建 · **blend 0.7**（1.0=最锐但塑料感重）· ~0.7s/帧 · 依赖 SD WebUI 的 py 环境装 gfpgan+insightface；sdxl: guide 1024 · denoise 0.55 · feather 10 |
| ⑥ 超分 | RealESRGAN_x4plus | ImageScale lanczos → 1920×1080 · libx264 crf 16 |
| ⑦ 渲染 | Remotion ShotScene | 30 fps · 播 clip（短则 Loop）· 字幕 FontSize 18 |
| ⑧ 音效 | sfx_mix.py + 程序化音效库 | 环境床 -22~-28 dB · 事件 -8~-16 dB · BGM -24~-30 dB（duck）· 终混 -16 LUFS |
| 运镜 | camera_moves.py 39 条提示词库 | A 级 17 条稳出；B 级 14 条易崩；C 级 8 条做不出来 |

运镜/人物/背景技巧见 [../guides/AI运镜与一致性指南.md](../guides/AI运镜与一致性指南.md)。

详见 [../models/MODELS.md](../models/MODELS.md) §1~§6。

## 服务 flag（切换是必须的）
| 阶段 | ComfyUI 启动参数 |
|---|---|
| ② 出图 | **`--disable-dynamic-vram`**（aimdo 关） |
| ③ i2v / ⑥ 超分 | 不传该 flag（aimdo 开） |
| ④ 口型 | 先**杀掉 ComfyUI**，MuseTalk 独占显存 |

## 🔒 四关交互闸门（人工确认，不得跳过）
1. **拆集 + 选段**：`short_split.py` 句级安全切分（只在 。！？… 断，绝不切半句）→ 给出每集梗概/时长/首末句 → 用户选"哪集/全部"
2. **确认底模 + 配音**：列出底模候选与每角色音色，逐项等用户确认
3. **样例图**：只出 1 张代表性静帧给用户看
4. **全量**：样例通过后才跑整集

## 红线
- **i2v → lipsync → face → upscale → render** 顺序不可反（先超分再贴嘴 = 白超分）
- `_scaled` 权重绝对不能用（8G + aimdo 会全花屏）
- 片段比台词短：`tpad` 冻末帧补齐，会看出"卡一下" → 该镜重出更长或缩短台词
- 竖屏 9:16 需在 `src/Root.tsx` 加 1080×1920 Composition（当前出横屏）
