# P5 · 动漫短剧升级方案（drama_anime）— 场景一致 / 镜头连贯 / 对白驱动

> 面向：DSW 24G / 已有 `video-pipelines`（P4 short_drama）的增量升级。
> 目标：把"会动的插图 + 旁白"升级成「国漫风短剧」——同一场景、同一角色、有镜头语言、对白表演、剪辑顺滑。
> 配套：`storyboard-bible.md`（分镜设定书）、`camera-and-consistency.md`（运镜分级）。
> 启用方式：`--mode drama_anime`；**默认 P4 行为不变**。

---

## 0. 一句话原则

**构图、机位、场景、光线、角色全部在"关键帧"阶段锁死；视频模型（Wan2.2 I2V）只负责表演和微运镜；镜头之间的顺滑靠剪辑语法，不靠把视频融在一起。**

电影/电视剧 99% 的镜头之间是**硬切**。所谓"像电影一样顺滑"= 空间连续 + 剪辑语法 + 声音连续，不是视频无缝拼接。

---

## 1. 问题 → 根因 → 对策（为什么要改）

| 现有症状 | 根因 | 对策 | 改动点 |
|---|---|---|---|
| 像小说推文、旁白多 | 全片 TTS 旁白，没有对白/口型/环境声/表演节拍 | 对白驱动：逐句台词 → 逐句 TTS + timeline → 口型；旁白 ≤20% | `tts_multi` + 分镜 schema + `lipsync` |
| 同场不同镜头场景割裂 | 每镜独立 text2img 抽卡，陈设/光向/色调每次重抽 | **一张广角场景图裁切出所有机位**（像素级共享）+ 同场统一 `refs` + CLIP 质检 | 新增 `plates` 阶段；`stills` 强制 `refs` |
| 人物像 P 在背景上 | 静帧合成/分层贴图；人物没有空间关系与互动 | 关键帧直接生成"人物在场景里"的完整构图（LoRA+IP-Adapter+ControlNet），I2V 在整帧上动 | `sd_gen` 改造 + 禁 zoompan |
| 镜头之间不连贯 | 没有镜头语言：无景别/轴线/正反打/动作匹配 | 分镜 schema 增字段 + 剪辑规则（硬切/动作匹配/声桥） | 新增 `edit` 规则 |
| 换个视角就变脸/变场景 | 没有"轴"的概念；正反打随便写 | 180° 轴线 + 正反打用广角图的左右裁切 | 分镜 + plates |
| 人物跨镜不像同一人 | 只有 FaceID/参考图，服装/发型无硬约束 | **角色 LoRA + 固定 wardrobe 文本 + 三视图 eval** | 新增 `lora` 阶段 |
| 镜头内动作假 / 手畸形 | 4 步蒸馏 + 复杂动作 + 手部特写 | 一镜一动作、短镜头 2–4s、少手部特写、负向约束 | `i2v` prompt/负向/候选 |
| 拼接处跳、闪、假 | 未裁首尾帧（Wan 首帧停滞/尾帧漂移）、参数不统一、同场用叠化 | 每段 clip trim 首尾；统一 fps/分辨率/LUT/颗粒；同场只硬切 | `edit` + `conform` |
| 口型糊 | 256 人脸模型 | LatentSync 1.6 512（24G 可跑），只做近景/特写 | `lipsync` 配置 |

---

## 2. 架构（阶段顺序）

```
bible(剧本/资产校验) → lora(角色LoRA) → plates(广角场景图+机位裁切)
  → tts(对白逐句+timeline) → stills(关键帧:首帧/尾帧)
  → i2v(Wan2.2 A14B, 候选) → lipsync(1.6 512) / dc(动态漫)
  → edit(剪辑/trim/字幕/调色/音效) → qc(量化质检)
```

> 注意顺序调整：**tts 提前到 stills 之前**（先有台词时长，镜头时长/口型/剪辑才对得上）。
> 所有产物落 `episodes/<ep>/shots/sXX/{first.png,last.png,clip*.mp4}`。

---

## 3. 资产层（`bible/`）

### 文件
`episodes/<ep>/bible/`（或系列级 `series.json` 复用，二选一，Pilot 用 episode 级）
- `style.json`
```json
{
  "style": "chinese anime style, clean lineart, cel shading, soft lighting, 2.5D animation, 4k, masterpiece",
  "negative": "text, watermark, logo, extra fingers, deformed hands, extra limbs, bad face, blurry, lowres",
  "palette": ["#2b2f3a", "#d9a26b", "#7c8a99"],
  "lora": "guoman_style_v1.safetensors",
  "lora_weight": 0.7
}
```
- `characters.json`
```json
[{
  "id": "han_dad", "name": "林寒", "trigger": "lhn_dad",
  "appearance": "28岁中国男性，短黑发微乱，剑眉，清瘦坚毅",
  "wardrobe": "深灰旧棉袄，米色围巾，左手腕红绳",
  "outfit_locked": true,
  "voice": "lanyangyang",
  "lora": "characters/han_dad/lora/lhn_dad_v1.safetensors",
  "lora_weight": 0.8
}]
```
- `scenes.json`
```json
[{
  "id": "home_livingroom", "location": "北方农村土屋客厅",
  "time": "冬日清晨", "weather": "晴，冷光",
  "props": ["土炕", "掉漆木桌", "煤炉", "窗花", "搪瓷缸"],
  "light": "窗光从画面左侧进入，暖灰调",
  "plate_wide": "scenes/home_livingroom/plates/wide.png"
}]
```

### 为什么
- bible 解决"片级一致性"，shots 解决"逐镜内容"——没有 bible，模型每次重新抽服装/光线/道具
- `asset_bible.py` 在管线开头校验：所有镜头的 `chars[]`/`scene` 必须在 bible 中有定义，否则中止（防止"镜头引用了不存在的场景"导致各镜自由发挥）

---

## 4. 场景一致性（重点）

### 4.1 广角场景图 → 裁切多机位（必做）
1. 每个场景只生成 **1 张广角场景设定图**（建议 2560×1080 或 1920×1080，先超分）
2. 所有机位"底图"都由这一张裁切/透视得到：
   - `wide`：整图
   - `A`：左 1/3（正打背景）
   - `B`：右 1/3（反打背景）
   - `OTS`：带前景虚化的过肩
3. 各机位底图再 `SDXL img2img`（denoise 0.25–0.35）+ 角色 LoRA + ControlNet 放入人物 → `first.png`

**为什么**：裁切出来的底图**像素级同源**——陈设位置、光向、色调物理上不可能漂；IP-Adapter 只保"风格气质"，保不住道具位置，所以广角裁切是底座。

### 4.2 IP-Adapter + ControlNet（辅助）
- 同一张场景图作 `IP-Adapter Plus` 参考 0.6–0.8
- `ControlNet depth / openpose` 锁人物构图与姿态
- 多角色同框：Attention Couple / Regional Prompter 分区写 prompt，防串脸

### 4.3 Blender 灰模预演（可选，最稳）
- 盒子房间（桌/床/门/窗）→ 3–4 个机位相机（35/50/85mm）→ 渲染 depth + 灰模
- 灰模作 ControlNet depth 底图出关键帧 → 透视/轴线/视线/空间关系全对
- 一次搭景全剧复用

### 4.4 Wan 侧参考（辅助，不替代关键帧）
- Wan2.1-VACE（参考图/背景保持）、Phantom（主体保持）
- ⚠️ **Wan2.2 I2V 只按首帧继续动，不负责场景一致**——场景一致必须在关键帧解决

### 4.5 硬规则
- 同场所有镜头 `refs` 指向同一 `scene_id` 的同一张广角图
- 禁止同场镜头各自 text2img 抽卡
- 关键帧全部出完后并排人工过 + CLIP ≥0.75 才进 I2V

---

## 5. 角色一致性（LoRA）

- 训练集：`characters/<id>/refs/` 20–40 张（三视图正/侧/背 + 6–8 表情 + 半身姿态），SDXL 动漫底模批量出 → 人工筛
- kohya sd-scripts：SDXL，1024，dim 32 / alpha 16，lr 1e-4，epochs 15，bs 1，grad ckpt，bf16；captions 带 trigger
- 产出 `lora/<trigger>_v1.safetensors`；训完 5 个固定 prompt 出 `eval/` 对比图
- 权重 0.8（>0.9 会僵/画风漂）；多角色分别训
- **wardrobe 写死**（颜色+材质+位置），`outfit_locked: true` 时 prompt 必须带上
- 为什么：FaceID/IP-Adapter 对二次元人脸不稳定且锁不住服装；LoRA + 文本硬约束是开源里最稳的

---

## 6. 分镜 schema（`storyboard.json`）

每镜新增必填字段：
```json
{
  "id": "s03", "scene": "home_livingroom",
  "chars": ["han_dad", "kid"],
  "shot_size": "中近",            // 远/全/中/中近/近/特
  "angle": "平视 3/4 侧面",       // 机位描述
  "camera_move": "固定",          // 固定/推/拉/摇/移/跟
  "duration": 4,                 // 由 TTS 时长回写
  "action": "林寒蹲下，把碗递向孩子",  // 具体动词，不写抽象情绪
  "dialogue": [{"speaker": "han_dad", "text": "先吃，爸不饿。", "emotion": "克制"}],
  "transition": "cut",           // cut / match_action / dissolve / black
  "mode": "i2v",                 // i2v / dynamic_comic
  "first_prompt": "...", "last_prompt": "...",
  "refs": ["scenes/home_livingroom/plates/A.png"],
  "chain": false                 // true=用上一镜尾帧当首帧（仅同机位连续动作）
}
```
规则：
- 对白驱动，旁白总时长 ≤20%
- 开场 3s 钩子；每 20–30s 反转/悬念；每镜 2–5s；同场少换景
- 正反打（A 看画右 / B 看画左）成对出现
- `camera_move` 只取 `camera_moves.py` A 级库；一镜只做一种运动
- 景别序列相邻不重复（远→全→中→中近→近→特）

---

## 7. 关键帧（`stills` 改造）

- 输入：分镜 + bible；按镜生成 `first.png`（+`last.png`）
- 组合：`SDXL 动漫底模 + 角色LoRA(0.8) + IP-Adapter Plus(场景板 0.6–0.8) + ControlNet(depth/openpose) + 固定 style/neg`
- 构图/景别/机位必须在关键帧定死（I2V 不改构图）
- 手部：尽量不入镜/不特写（Wan 手部弱）；必须出现时用负向 + 多抽几张
- 同场镜头底部必须来自同一广角图裁切（见 4.1）
- 质检：并排拼图 + CLIP（同场） + 人工

---

## 8. 视频（`i2v` 改造 · Wan2.2 A14B I2V）

**参数**
- 引擎：Wan2.2 A14B I2V（high/low noise 双专家，fp8_e4m3fn），**lightx2v 4step LoRA，cfg 1.0**，`--lowvram`
- 分辨率 1280×720（81 帧 ≈ 5s）；每镜出 2 条候选 `clip_c1.mp4 / clip_c2.mp4`
- 负向：`deformed hands, extra fingers, extra limbs, text, watermark, face distortion, flicker`
- prompt = 动作（具体动词）+ 微运镜（slow push in / static / slight pan）+ 表情

**边界（重要）**
- `chain:true` / FLF2V **只用于同机位、同轴线、连续动作**（镜 N 尾帧 → 镜 N+1 首帧）
- **不能用于换机位/正反打**（会变成怪异旋转/变脸）
- 有脸镜头**禁止 zoompan**；对话特写走动态漫或 1.6 口型
- 兜底：A14B 显存不足自动降级 Wan2.2 5B TI2V，日志写明

**为什么**
- I2V 只负责"让它动"，运镜/构图信模型会在 4 步蒸馏下崩
- 候选 2 条是为了人工挑不崩的那条（本地免费、费时间）

---

## 9. 对白 / 音频 / 口型

- `tts_multi`：角色→音色（读 `characters.json.voice`），**逐句**合成 → `audio/sXX.wav` + `audio/timeline.json`（每句起止/字数）
- 音频总时长回写分镜 `duration`；旁白单独轨（仅钩子/结尾）
- 口型：LatentSync 1.6 512（`stage2_512.yaml` / `latentsync_unet_1.6.pt` / `LAT_RESOLUTION=512`），**仅 `shot_size ∈ [中近,近,特]` 且正面脸**；远景/背影跳过
- 环境声铺底不断（声桥）+ 音效点缀（脚步/门/碗）+ 配乐 ducking；对白 -12 LUFS
- 为什么：旁白是"推文感"的第一来源；口型只对近景做是性价比最高（远景观众看不出）

---

## 10. 动态漫 mode（`dynamic_comic`）

- 输入 `first.png` + 台词音频 → 人物/背景分层 → 2.5D 视差轻推拉（可选）→ LivePortrait 或 LatentSync 驱动嘴/眼 → `clip_dc.mp4`
- 适用：对话特写、心理戏、静态情绪镜（**0 畸形手、0 崩坏**）
- 为什么：本地 Wan 的短板是手部与复杂表演；用动态漫兜住对话镜，观感立刻上一个档

---

## 11. 剪辑（`edit`）— 顺滑的关键在剪辑点

### 剪辑点类型
| 类型 | 用法 | 实现 |
|---|---|---|
| 硬切 cut | 同场换机位/正反打，默认 90% | 直接拼 |
| 动作匹配 match_action | 上镜动作到 60–70% 切，下镜从 30–40% 接（动作重叠 4–8 帧） | 调整切点 |
| 视线匹配 | 正反打：A 看右 / B 看左，eye-line 高差 <10% | 关键帧已定 |
| 声桥 J/L-cut | 下镜台词提前 0.3–0.5s 入 / 上镜环境声延续 | 音频偏移 |
| 叠化 0.2–0.4s | 仅跨场/时间跳跃 | xfade |
| 黑场 0.5–1s | 段落结束 | 可选 |

### 6 条硬规则
1. 相邻镜头不同景别不同构图（远→全→中→中近→近→特）
2. 机位变化 >30°
3. 屏幕运动方向一致（人往右走，下镜继续向右；出画左→入画右）
4. 运动延续（这镜推进结束，下镜别立刻拉远）
5. 节奏：短剧 1.5–4s/镜；对话 2–3s；情绪 4–5s；建立镜头 4–6s
6. 每镜 YAVG 差 ≤10；统一 LUT/颗粒/帧率

### 技术处理
- **每段 clip 必须 trim**：裁掉首 2–4 帧、尾 3–8 帧（Wan 首帧停滞/尾帧漂移）
- 统一输出：`-r 25 -pix_fmt yuv420p -c:v libx264 -preset slow -crf 16 -c:a aac -b:a 192k`
- 统一颗粒 `noise=alls=4:allf=t+u`、统一 LUT/曲线、统一分辨率
- 字幕：单行、逐句、时间对齐 `timeline.json`
- 音效：环境声铺满、对白优先、音乐 ducking

---

## 12. QC（量化）

- 角色一致：insightface 人脸 embedding，跨镜余弦 ≥0.55（无脸跳过）
- 场景一致：CLIP 相邻镜（同场）≥0.75
- 曝光：`signalstats` YAVG 相邻镜差 ≤10
- 音画同步：口型偏移 ≤100ms
- 时长/分辨率/帧率/文件大小
- 畸形手：每镜缩略图清单人工抽查；水印检测（OCR 或人工）
- 输出 `out/qc-report.md`

---

## 13. 配置与运行

`deploy/avconf.py` 新增：
```python
PIPELINE_MODE = os.environ.get("PIPELINE_MODE", "drama_anime")
SD_CKPT        = os.environ.get("SD_CKPT", "illustrious_xl")
SD_STYLE_LORA  = os.environ.get("SD_STYLE_LORA", "")
WAN_ENGINE     = os.environ.get("WAN_ENGINE", "wan22_a14b")   # 降级 wan22_5b / wan21
WAN_STEPS      = int(os.environ.get("WAN_STEPS", "4"))
WAN_CFG        = float(os.environ.get("WAN_CFG", "1.0"))
WAN_CANDIDATES = int(os.environ.get("WAN_CANDIDATES", "2"))
NARRATION_MAX  = float(os.environ.get("NARRATION_MAX", "0.20"))
```
`deploy/run_episode.sh` 新阶段：`--stage bible|lora|plates|tts|stills|i2v|lipsync|dc|edit|qc`，支持 `--only` / `--from`。
`short_drama.py --mode drama_anime` 走新阶段编排；默认仍是 P4 旧流程。

---

## 14. 验收（Pilot 30s / 6 镜）

- [ ] 广角场景图 1 张 → 4 机位裁切底图；同场镜头 CLIP ≥0.75
- [ ] 角色 LoRA eval 5 prompt 一致 ≥4/5；跨镜人脸余弦 ≥0.55
- [ ] 6 镜：全景建立 → 中景对话 → 正反打 A → 正反打 B → 特写 → 拉远
- [ ] 无畸形手/多余肢体/文字水印；无 zoompan
- [ ] 口型偏移 ≤100ms；旁白 ≤20%
- [ ] 每段 clip 已 trim；相邻镜 YAVG 差 ≤10；统一 LUT/颗粒/25fps
- [ ] `final.mp4` 1920×1080 ~30s H.264+AAC；`qc-report.md` 完整
- [ ] 所有脚本可重跑；`PROGRESS.md` 记录模型清单/耗时/显存峰值/遗留问题

---

## 15. 避坑清单

- Wan 用 fp8_e4m3fn，**不要 fp8_scaled**（动态 offload 下花屏）
- 4step 蒸馏 cfg=1.0；步数 4 起步，英雄镜可 8
- LoRA 权重 0.8，>0.9 僵
- 同场关键帧禁止全 t2i 重抽，必须带场景板 ref
- FLF2V 只用于同机位连续动作
- 先 5B/480p 预演抽卡，锁镜后再 14B/720p 重出
- 先出音频再定镜头时长
- 同场不要叠化（=PPT 感）
- DSW 磁盘 60–100G，下载后清分片/zip
