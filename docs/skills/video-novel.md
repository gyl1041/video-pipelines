---
name: video-novel
description: 小说推文视频流水线（连载、多角色、跨集一致性）。当用户提供小说文本/说"做推文/第X集/下一集/继续做上一集/人物/角色"时使用。必须交互式：需求→分镜→角色与音色确认→三视图→样片→批量出图→配音→渲染→回写配置。
---

# 小说推文流水线（P3 · 连载 · 角色一致）

> 引擎：**ComfyUI 写实底模 Juggernaut-XL-v9 + IP-Adapter FaceID（锁脸）** + 本地多角色 TTS + Remotion 运镜合成 + ffmpeg。
> 工程根目录：`E:\AutoVideo`；模型/音色清单：`E:\AutoVideo\tools\models.json`；**完整安装/模型下载地址：`E:\AutoVideo\INSTALL.md`**
> Python：`D:\APP\python\python.exe`（PowerShell 里 `py` 会命中占位符，勿用）
> 🎨 2026-12-10 定稿：底模从 animagine（纯 anime 线稿，用户嫌"粗糙线条"）换成**写实底模 Juggernaut-XL-v9**；人物镜头走 FaceID 权重 **0.62**，空镜走 plain。出图用 `sd_gen.py --engine sdxl`。

**硬性规则：每集必跑完 8 步；每步等确认；单集时长 ≤ 10 分钟；交付只给本地路径。**

## 步骤 0 · 采集需求

- 本集文本（用户贴原文，或指定章节文件路径）
- 目标时长（默认 ≤ 6 分钟，硬上限 10 分钟）
- 是否需要字幕单行（默认是）
- 系列目录：`E:\AutoVideo\projects\novel\<系列slug>`

**若目录里已有 `series.json` → 直接读它，沿用人物/音色/画风/参数，不要重新问。**

## 步骤 0.8 · 二次加工（强制，禁止逐句搬运）

用户给的小说/文案**不能原样进 shots.json**。先按 `docs/guides/adaptation.md` 做改编，再写分镜：

1. **拆 beat**：只留有动作、有冲突、有信息增量的事件单元；标出可删的心理/背景/重复段落。
2. **删**：心理描写、设定说明、重复对话、寒暄过场、无法视觉化的抽象内容。
3. **并**：同场景连续小动作合一镜；多人说同一件事只留一人。
4. **加**：特写（情绪/手部/道具）、大特写、反应镜、插入镜、空镜、蒙太奇、声音设计（sfx.json）、字幕卡。
5. **压台词**：单句 ≤30 字（硬上限 40）；同义只留最狠一句；能用画面说的不说。
6. **调节奏**：0~3s 钩子 → 建立 → 升级 → 高潮 → 落点；每 15~20 秒一个情绪点；快慢交替。

分镜字段补充：

```json
"shot_size": "wide|medium|medium_close|close|extreme_close|macro|ots",
"emphasis": true,
"pace": "fast|normal|slow"
```

- `prompt_builder.py --fill` 会把 `shot_size`/`emphasis` 自动注入英文 visual（重点镜默认按特写处理）。
- 改编完成、写 shots.json 后，**必须跑质检**：

```powershell
D:\APP\python\python.exe tools\adapt_check.py <ep01>\shots.json
D:\APP\python\python.exe tools\adapt_check.py <ep01>\shots.json --strict
```

红线：不改核心剧情/人物关系/结局；删的是表达不是因果；改编结果先给用户确认（四关闸门第 1 关），确认后才 TTS/出图。

## 步骤 1 · 分镜（文本 → shots.json）

把原文压成 30~60 个镜头（10 分钟上限约 120~160 镜），每镜保留关键台词，压缩重复描写。
输出 `projects\novel\<系列>\ep<NN>\shots.json`：

```json
{ "series": "第九特区·初来乍到", "episode": 2,
  "shots": [
    { "speaker": "旁白|秦禹|小庄|壮汉|女人",
      "text": "口播文本（≤30 字更好）",
      "visual": "english sd prompt: subject + action + shot size + light",
      "camera": "zoomIn|zoomOut|panLeft|panRight",
      "elements": [ { "kind": "label", "text": "第九特区", "x": 0.5, "y": 0.16 } ] } ] }
```

**分镜表先给用户确认**（列出镜头数、预计时长、每镜一句话摘要）。

## 步骤 2 · 角色与配音引擎（新角色才问）

读 `series.json` 的 `characters`，把本集出场角色列给用户，标注"已有/新增"。
新角色：确认外貌 + 音色 + LoRA（从 `models.json` 的 `lora_hints` 推荐）。

**按角色分量选引擎（读 `models.json` 的 `voice_engine_guide` 和 `voices`）：**

| 角色类型 | 引擎 | 理由 |
|---|---|---|
| 旁白 | **Edge**（`edge:zh-CN-YunjianNeural` 云健 / `edge:zh-CN-YunyangNeural` 云扬 / `edge:zh-CN-liaoning-XiaobeiNeural` 晓北） | 免费、不抢 SD 显存、跨集稳定 |
| 主角 / 核心反派 | **IndexTTS**（`it_*` 零样本克隆） | 情绪强、时长可控、一句一个表情；同一 ref_wav 跨集保持一致 |
| 配角 / 群像 / 路人 | **Edge**（云希、晓伊、晓北等） | 不给配角付 GPU 时间 |
| series.json 已有 `voice` | **沿用原引擎**，不要换 | 换音色会让观众出戏 |

| 引擎 | 成本 / 显存 | 启动 | 强项 | 弱项 |
|---|---|---|---|---|
| **Edge-TTS** | 免费 / **0**（云端，不起本地进程） | 秒级 | 旁白、配角、群像、快出片 | 不能克隆，情绪平 |
| **IndexTTS-2.5** | 本地免费 / **约 5~6G 显存** | 起服务 **30~90 秒**（首次更久） | 零样本克隆、情绪可调、跨句音色一致 | 吃显存，必须与 SD 错开；逐句串行，比 Edge 慢 |

**按本集角色构成给推荐**（两种引擎都列，让用户挑）：

| 本集形态 | 推荐组合 | 进阶选项 |
|---|---|---|
| 纯旁白推文（无角色台词） | 全 Edge：云健（解说）/ 云扬（播报）/ 晓北（东北接地气） | 改成 IndexTTS `it_narrator_m` 云溪（电影解说感） |
| 1 主角 + 旁白 | 旁白 Edge 云健 + 主角 IndexTTS `it_narrator_m`/`it_march7` | 全 IndexTTS，统一音色质感 |
| 男女主对戏 | 男主 `it_narrator_m` 云溪 / 女主 `it_march7` 三月七 或 `it_kafka` 卡芙卡 | 主角 IndexTTS + 配角 Edge 省钱 |
| 反派为主 | `it_kafka`（魅惑御姐）/ `it_zhongli`（低音压迫感） | 反派 IndexTTS + 其余 Edge |
| 群像 / 大量路人 | 一律 Edge | 只把喊话的那一两个抬到 IndexTTS |

**全量音色清单**（先定引擎，再定音色）：

- **Edge**：`edge:zh-CN-YunjianNeural` 云健 / `edge:zh-CN-YunyangNeural` 云扬 / `edge:zh-CN-XiaoxiaoNeural` 晓晓 / `edge:zh-CN-XiaoyiNeural` 晓伊 / `edge:zh-CN-YunxiNeural` 云希 / `edge:zh-CN-liaoning-XiaobeiNeural` 晓北
- **IndexTTS**：`it_narrator_m` 云溪解说 / `it_narrator_f` 静静 / `it_zhongli` 钟离 / `it_kafka` 卡芙卡 / `it_march7` 三月七

**多角色配音使用前必须找用户确认"角色 → 引擎 + 音色"分配表**（用户明确要求）。
分配表里每个角色写清：`名字 | 引擎 | 音色 id | 一句理由`；用户确认后再跑 TTS。

音色试听（`voice_sample.py` 跑完自动关掉对应引擎）：

```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\voice_sample.py --voice it_zhongli --text "谁在那里？"
D:\APP\python\python.exe E:\AutoVideo\tools\voice_sample.py --voice edge:zh-CN-YunjianNeural --text "谁在那里？"
```

⚠️ IndexTTS 与 SD 都吃显存（8G），**配音全部做完、进程关闭后才允许 `sd_gen.py` 出图**。
混用引擎是允许的（Edge 旁白 + IndexTTS 主角）：`tts_multi.py` 按音色分组，IndexTTS 只启一次。

## 步骤 2.5 · 模型对比（强制关卡，不许跳过）

**一次出 2~3 个候选模型，让用户横向对比，而不是只给一个。**

> **默认推荐写实底模 `Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors`**（用户已确认：animagine/niji 出图"粗糙线条"，写实底模才细腻光滑）。半写实 2.5D 靠 prompt + 抗线稿负词实现。下载地址见 `INSTALL.md` §5.1。

```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\preview_compare.py `
  --prompt "<本片最具代表性的一句画面>" `
  --models "Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors;majicMIX realistic 麦橘写实_v7.safetensors;niji-v5-古风_v1.safetensors"
```

产出 `E:\AutoVideo\out\preview\compare-sheet.png`（横向拼图）+ 各模型单张图，把路径给用户。

**用户不满意时的处理（必须做，不能只问"要不要换"）：**
1. 明确给出你的判断：是**风格不对**、**主体缺失**还是**画质不够**；
2. 给出 2~3 条具体改法（换哪个模型 / 加哪个 LoRA 及权重 / 改写哪段提示词 / 调整步数cfg）；
3. 按用户选择重出对比图，**最多 3 轮**；3 轮仍不满意就建议改走全 Remotion 图形方案。
4. 每轮只改一个变量，便于判断效果来源。

## 步骤 3 · 角色三视图（新角色或换装时）

```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\sd_charref.py E:\AutoVideo\projects\novel\<系列> --only 秦禹
```

产出 `ref\<名>-face.png` + `<名>-sheet.png`，并回写 `series.json` 的 `ref_images`。
**先看脸是否性别/年龄正确**（曾出现 LoRA 出成女相），不对就换 LoRA 重出，再继续。

> 🔴 **每个角色必须有 `wardrobe`（2026-12-10 实拍）**：FaceID **只锁脸，不锁衣服**。`sd_gen.py` 会把 `characters.<名>.wardrobe` 拼进该角色每一镜的 prompt，服装才稳。不写就会"第 2 镜有警帽、第 4 镜没了"。
> 写法要具体可画（颜色 + 材质 + 位置 + 单品），例：`"wearing a dark navy police uniform shirt with stiff epaulettes, a peaked police cap with a black visor, gold collar insignia"`。别只写"警服"两个字。

## 步骤 3.5 · 音色对比（强制关卡）

**按引擎分组，把本集角色的候选音色各念同一句**（不要只给一个）。最省事的做法是**一次跑完两类引擎**（只启一次 IndexTTS）：

```powershell
# 一次给全：Edge 全音色 + IndexTTS 全音色（会起 IndexTTS，占 5~6G 显存）
D:\APP\python\python.exe E:\AutoVideo\tools\voice_compare.py `
  --text "<本集最有代表性的一句台词>" --engine edge,indextts

# 只比旁白候选（Edge，零显存、秒级）
D:\APP\python\python.exe E:\AutoVideo\tools\voice_compare.py `
  --text "<本集最有代表性的一句旁白>" --engine edge
```

分配表里若**没有任何角色用 IndexTTS**，就只跑 Edge 那条，省下 90 秒启动和 5G 显存。

`voice_compare.py` 跑完会自动关掉 IndexTTS。⚠️ SD 出图阶段不要跑带 `indextts` 的对比，会 OOM。

产出 `E:\AutoVideo\out\voice-samples\<voice>.wav` + 分组时长表，把路径和时长一并给用户。
用户确认后写入 `series.json` 的 `characters.<名>.voice`（或 `narrator_voice`）。

**不满意时**：给出建议（换音色 / 换引擎 / 调 speed 0.85~1.05 / 某角色改由旁白音色兼任），再出一轮。

## 步骤 4 · 样片确认（2 镜）

```powershell
# 先出配音（自动启停 TTS）
D:\APP\python\python.exe E:\AutoVideo\tools\tts_multi.py E:\AutoVideo\projects\novel\<系列>\ep<NN>\shots.json

# 再出 2 张关键镜头（自动启停 SD，带 FaceID + 角色 LoRA + seed）
D:\APP\python\python.exe E:\AutoVideo\tools\sd_gen.py E:\AutoVideo\projects\novel\<系列>\ep<NN>\video.json --only 3,9
```

把两张图和音频给用户看/听，**确认画风与人物**。不满意：换模型 / 调 `faceid_weight`（**SDXL 引擎默认 0.62**；SD1.5 旧引擎 0.85）/ 换 seed。⚠️ faceid 权重过高（0.85+）会把参考图的动漫线稿感拉回来，写实底模下保持 0.62。

## 步骤 5 · 批量出图

```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\sd_gen.py E:\AutoVideo\projects\novel\<系列>\ep<NN>\video.json --engine sdxl
```

有 `speaker` 的镜头会自动套 FaceID 参考图；旁白空镜不套。
**`--engine sdxl`（推荐）**：写实底模 Juggernaut + 有人物 ref 走 `IP-Adapter FaceID`（锁脸、构图自由、权重 0.62），空镜/无人走 plain txt2img。出图后端默认 `--backend auto`（ComfyUI 在线就用 ComfyUI），否则回退 A1111。强制某端用 `--backend comfy` / `--backend a1111`。跑完自动关服务。

> 🔴 **构图红线（2026-12-10 实拍）**：SDXL 对**超大近景的孤立手**（掏米、握刀特写）仍会手指融合/穿模，FaceDetailer 也救不回。**别把手当视觉中心**——用手在中景/半身/有遮挡的构图；手部穿帮镜头重跑或用中景。环境/中景/半身最稳。
> ComfyUI 出图服务启动参数：`main.py --listen 127.0.0.1 --port 8188 --disable-dynamic-vram`（8G 卡开 aimdo 会色块/发黑）。

## 步骤 5.5 · 英雄镜头图生视频（可选，i2v）

给本集**少数关键镜头**（每集 3~6 个：情绪爆点、打斗、回头等）把静态图变成真动态（发丝/衣角动、镜头真推进），替代假运镜。整集全转极慢，不要贪。

1. 在 `video.json` 给要动的镜头加 `"i2v": true`（可选 `"i2v_prompt"` 写运动，不写就用 `visual`）。
2. 出图完（步骤 5）后转：
```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\i2v_gen.py E:\AutoVideo\projects\novel\<系列>\ep<NN>\video.json --only 3,9,21
```
3. 完成后镜头多出 `clip` / `clipFrames`，Remotion 自动改用 `<OffthreadVideo>`；接着跑步骤 6 渲染，**无需改代码**。

引擎已内置：**Wan2.1 I2V-14B-480P 普通 fp8 + lightx2v 4 步蒸馏**（832×480 · steps4/cfg1.0/shift8.0 · 约 3.8 分钟/镜头，自动启停 ComfyUI）。
⚠️ **8G 卡 + comfy-aimdo 绝对禁用 `_scaled` 权重**（画面全花），只能普通 `fp8_e4m3fn`/GGUF；i2v 与 SD / IndexTTS 严格串行（都吃 8G 显存）。
⚠️ **服务参数相反**：i2v 要 aimdo 开（`main.py` 不加 `--disable-dynamic-vram`），SDXL 出图要关 aimdo；`i2v_gen.py` 自己起 aimdo 版服务，跑完 kill。
🔴 **哪些镜头别转 i2v（2026-12-10 实拍）**：**脸部大特写转了会眨眼 flicker + 脸部轻微变形** → 脸部特写**建议直接静帧或极小幅动作**；环境/中景/全景最稳。手部近景也别转。

## 步骤 5.6 · i2v 镜头超分（有 i2v 就必做）

**问题是硬的：i2v 只有 832×480，静帧是 1920×1080。**不超分，成片里动态镜头会比静态镜头明显糊一档，观众一眼就能看出"这一镜换了个画质"。静图推文的 hero 镜头同理。

```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\upscale.py E:\AutoVideo\projects\novel\<系列>\ep<NN>\video.json --only 3,9,21
```

- 模型 `RealESRGAN_x4plus.pth`，走 ComfyUI `UpscaleModelLoader`；本机已在 `E:\sd-webui-aki-v4.10\models\RealESRGAN`，经 `extra_model_paths.yaml` 共享，**无需下载**。
- 抽帧 → `ImageUpscaleWithModel` → `ImageScale(lanczos, 1920×1080)` → 回编码 `libx264 -crf 16`，覆盖 `clip`，写 `upscaled: true`。
- 约 3.6 秒/帧（8G 卡实测），3.5 秒镜头 ≈ 6 分钟；`--only` 传 i2v 的那几镜即可。
- **超分只恢复细节和锐度，救不回结构错误**（手指融合、歪脸还是要重出）。

## 步骤 6 · 渲染

```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\make_video.py E:\AutoVideo\projects\novel\<系列>\ep<NN>\video.json --no-tts --align
D:\APP\python\python.exe E:\AutoVideo\tools\qc.py E:\AutoVideo\projects\novel\<系列>\ep<NN>\out\final.mp4
```

**字幕同步（本流水线天然同轴，别破坏它）**

`tts_multi.py` 用 `--gap`（默认 260）同时排 cues 时间轴和写 `video.json` 的 `gap_ms`，两轴一致，所以字幕不会随镜头数量累积漂移。
`make_video.py` 的 `retime_to_video()` 会按 `dur+gap_ms` 重算一遍，对同轴数据是**幂等**的（现有 ep01 重算后末条时间不变），可以放心跑。

- `--align` 用本地 whisper 做**逐词**对齐，解决幕内字幕按字数均分导致的偏移；它拿到的 `gap_ms` 由 `make_video.py` 自动传入。
- **手改过 `video.json` 的 `gap_ms` 就必须保持 `--no-tts --align`**：字幕会自动换到新轴上，不用重跑 `tts_multi.py`；但反过来——重跑 `tts_multi.py --gap X` 会同时改两轴，也是安全的。危险的是只改 `video.json` 又不加 `--align`。
- 抽检：`final.mp4` 时长应 ≈ 字幕末条结束时间 + `gap_ms`。

## 步骤 7 · 回写配置（不可跳过）

```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\novel_close.py E:\AutoVideo\projects\novel\<系列>\ep<NN>
```

写入 `series.json` 的 `episodes`：时长/镜头数/音频哈希/风格快照/出场角色/日期。
**没有这一步，下一集无法复现同一套人物与参数。**

## 步骤 8 · 交付

只给路径 + 时长 + 镜头数 + 下一集需要的输入。

## series.json 结构（跨集记忆）

```json
{
  "series": "第九特区·初来乍到",
  "narrator_voice": "jingjing",
  "style": { "base_model": "Juggernaut-XL-v9（写实底模, engine=sdxl）", "steps": 40, "cfg": 5.0, "sdxl_hires": "1.5x/0.45", "negative": "...", "palette": "..." },
  "characters": {
    "秦禹": { "appearance": "1boy, male, 23, short black hair, muscular...",
             "wardrobe": "wearing a worn faded dark charcoal wool jacket over a plain grey shirt",
             "seed": 204815, "lora": { "name": "小帅男02", "weight": 0.45 },
             "faceid_weight": 0.62, "faceidv2_weight": 0.85, "voice": "jepard", "speed": 1.0,
             "ref_images": ["ref/秦禹-face.png", "ref/秦禹-sheet.png"] } },
  "episodes": [ { "ep": 1, "duration": 233.4, "shots": 53 } ]
}
```

## 资源策略（8G 显存，必须错峰）

**GPU 只有 8G（RTX 4060 Laptop），桌面环境（Chrome、微信、Windows 组件）平时就占 4~6G。SD 要 5G、IndexTTS 要 5~6G，两者物理上不可能同时存在。**

**起 IndexTTS 或 SD 之前先查空闲显存**，不够就先让用户关掉浏览器/微信等占显存的程序：

```powershell
nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader
```

| 工具 | 占用 | 处理 |
|---|---|---|
| Edge-TTS | 0（云） | 无需进程；断网时回退本地引擎 |
| GPT-SoVITS (`api.py -p 16860`) | CUDA ~4G | `tts_multi.py` / `make_video.py` 用完自动 kill |
| IndexTTS-2.5 (`server.py -p 16861`) | CUDA ~5~6G | `ensure_indextts` 自动启停（起服务 30~90 秒）；中断时 `cleanup.py` |
| SD WebUI (`launch.py --port 7860`) | CUDA ~5G | `sd_gen.py` / `preview_sample.py` / `sd_charref.py` 用完自动 `stop_sd` |
| ComfyUI (i2v, `i2v_gen.py`) | CUDA 8G + ~15.6G 内存 | `i2v_gen.py` 用完自动 kill；中断时 cleanup |
| ffmpeg / Remotion | CPU + 内存 | 串行执行，不并发 |

**顺序固定：TTS（Edge/IndexTTS/GSV 任一）→ SD → i2v → 渲染**，不要并行。异常中断后先清理：
`Get-CimInstance Win32_Process | ? { $_.CommandLine -match 'launch.py|api.py|IndexTTS.*server.py|ComfyUI.*main.py' } | % { taskkill /PID $_.ProcessId /T /F }`

## 常见问题

| 现象 | 处理 |
|---|---|
| FaceID 报 500 | ControlNet 的 buffalo_l 必须在 `extensions\sd-webui-controlnet\annotator\downloads\insightface\models\buffalo_l\` |
| `resize_mode` 校验错 | 必须传字符串 `"Crop and Resize"` / `"Balanced"`，不能传数字 |
| 人物脸飘 | 提高 `faceid_weight` 到 0.9，LoRA 降到 0.35，prompt 里强写外貌 |
| **字幕越往后越不同步** | cues 轴与画面轴不一致（通常是手改了 `video.json` 的 `gap_ms` 却没重跑 `tts_multi`）。用 `--no-tts --align` 重烧字幕即可，不必重跑配音 |
| 镜头多时尾部字幕提前消失 | 同上，且字幕末条结束时间应 ≈ 视频时长 − `gap_ms` |
| 某句配音过快 | `tts_multi` 有语速校验（1.5~7.5 字/秒）会自动重试；仍异常就换音色 |
| 手部穿帮 | **超大近景孤立手（掏米/握刀特写）SDXL 也会崩，FaceDetailer 救不回**。构图上别把手当主角，用手在中景/半身/有遮挡；重跑或换中景 |
| i2v 人脸特写眨眼闪烁/脸变形 | Wan I2V 对近脸特写的通病。脸部特写**别转 i2v**，用静帧或极小动作；环境/中景才转 |
| 出图色块/发黑/重影 | SDXL 服务没加 `--disable-dynamic-vram`（aimdo 开导致）；关掉重起 |
| i2v 片段画面全花 | 用了 `_scaled` 权重。8G+aimdo 只能普通 `fp8_e4m3fn`；`i2v_gen.py` 默认已选对，别手改 |
| i2v 太慢 | 只转英雄镜头（`--only`），别整集全转；单镜头已封顶 81 帧(~5s) |
| **同一角色衣服/配饰时有时无** | 没写 `characters.<名>.wardrobe`，或写得太笼统。FaceID 只锁脸不锁衣服，必须每镜显式拼服装描述 |
| **i2v 镜头比静图镜头糊一档** | i2v 只有 832×480。跑 `upscale.py --only <i2v镜号>` 重建到 1080p（见步骤 5.6） |
| 镜头切换生硬 | `video.json` 加 `"overlap_ms": 150` 做声音跨切点，`make_video.py` 会自动把音频拎成独立轨；换景那一刀会闪白 |

## 资源管理（强制）

每完成一个吃 GPU 的步骤，立刻执行：

```powershell
D:\APP\python\python.exe E:\AutoVideo\tools\cleanup.py
```

它会关掉残留的 GPT-SoVITS(`api.py`)、IndexTTS(`server.py`)、SD WebUI(`launch.py`)、Remotion 进程，并打印显存占用。
**顺序固定：TTS → SD → i2v → 渲染**，严禁并行；任何一步报错中断，先 cleanup 再重试。

## 省 token 纪律（DeepSeek 计费相关，强制）

本机 Claude Code 走本地路由：免费档失败会 **fallback 到 deepseek-flash**，所以**请求次数直接等于钱**。更糟的是 **auto 权限模式会给每一次工具调用额外发一次分类请求**（实测一次会话 50 次请求里 15 次是它，白烧 30%）。

- **不开 auto 权限模式**。项目 `.claude\settings.json` 已写 `CLAUDE_CODE_ENABLE_AUTO_MODE=0`；如果发现工具调用前有"正在检查"的提示，说明 auto 还开着，先让用户关掉再继续，不要带着 auto 跑完一整集。
- **不要为跑脚本派子代理、不要用后台任务**（Task、`run_in_background`、并行 agent）。每个子代理都会把上下文重发一遍，比直接跑贵得多。
- **命令输出必须收窄**：只放行摘要行（`| tail -n 20`），局部重跑用 `sd_gen.py --only N`；不要 `cat` 整份 `shots.json`、`video.json`、SD 逐张日志。
- **一个步骤一个回合**：做完不要为了"确认没问题"把产物全读一遍。抽帧复核只看 `qc-sheet.png` 一张图。
- 一集 30~60 镜，失败点重跑局部镜头，不要整集重来。

---

## 提示词与分镜生成（2026-12-11）

**写分镜只写中文，提示词自动生成。**

```powershell
# 预览（不落盘）
python tools\prompt_builder.py --fill projects\<pipeline>\<项目>\ep01\shots.json --dry-run
# 落盘（只补缺失字段；--force 全量重写）
python tools\prompt_builder.py --fill projects\<pipeline>\<项目>\ep01\shots.json --apply
# 反馈 → 模板自学习
python tools\prompt_builder.py --feedback --shot 3 --rating 5 --add "wet hair strands"
python tools\prompt_builder.py --learn
```

- 输入：shots.json 里每镜的中文 `cn`（或 desc/action）
- 输出：英文 `visual`（给 SDXL）+ 中文 `i2v_prompt`（给 Wan2.1，含运镜与质量锚点）
- 自动带入：角色 appearance/wardrobe/seed、场景 env/light/palette、A 级运镜
- 模板：`tools/prompt_templates.json`（热更新，改完即生效）

**写分镜前先写片级设定书**（见 `docs/guides/storyboard-bible.md`）：
人物与资产 → 场景与光线 → 站位与连续性 → 分镜与台词 → 声音与剪辑。

**三件套文档**
| 文档 | 管什么 |
|---|---|
| `docs/guides/storyboard-bible.md` | 片级设定书（写什么） |
| `docs/guides/camera-and-consistency.md` | 运镜 39 条 + 人物/背景一致性（怎么拍） |
| `docs/guides/prompt-techniques.md` | 提示词公式与图片/视频差异（怎么描述） |
| `docs/guides/prompt-builder.md` | 生成器用法 |

**目录规范**：产物与临时文件都在项目目录（`stills/ clips/ audio/ out/ _tmp/`），引擎目录不放项目文件。

---

## 画质与速度定稿（2026-12-11）

**修脸必须放在静帧上，不要逐帧。**

| 做法 | 耗时/镜 | 结果 |
|---|---|---|
| ❌ 逐帧 face_restore（107 帧 × 18s） | ~30 min | 面部清晰度 23.9~136.2 乱跳、大块拼贴感 |
| ✅ `face_still.py`（每镜 1 张，~8s） | ~0.15 min | i2v 从清晰的脸出发，帧间稳定 |

**新的默认阶段顺序**（`short_drama.py --stage all` 已内置）：
```
tts → stills → facestill → i2v → lipsync → upscale → render → qc
```
- 逐帧修脸仅在特写仍糊时用：`--per-frame-face`（当次 +30min/镜）
- 超分赶时间用 `--fast`（`RealESRGAN_x4plus_anime_6B`，快约 3 倍）

**单镜耗时（实测）**
| 阶段 | 分钟 |
|---|---|
| facestill | 0.15 |
| i2v（57 帧） | 3.3 |
| lipsync | ~1 |
| upscale（ffmpeg） | 0.02（旧 esrgan 15） |
| **合计** | **~4.2** |

**单独跑某一阶段**
```powershell
python tools\face_still.py  <video.json> --only 2,4,6 --force
python tools\i2v_gen.py     <video.json> --all --only 2,4,6 --force
python tools\lipsync.py     <video.json> --only 2,4,6 --force
python tools\upscale.py     <video.json> --only 2,4,6 --force --fast
```

## 实测定稿 v2（2026-12-11 13:20，3 镜验证）

**踩坑与新默认（都已在脚本里）**

1) **MuseTalk 必须跑在纯英文临时目录**
   - 现象：lipsync 三镜全"失败"，但 rc=0、报"没产出 sync.mp4"；15 秒就结束。
   - 根因：MuseTalk 内部 `os.system("ffmpeg ...")` 拼路径不加引号，项目名含中文/空格时 ffmpeg 静默失败；
     异常被 `except` 吞掉 → 打印 "Results saved" → 返回 0。
   - 修法：`lipsync.py` 在 `lipsync.py run_musetalk()` 里把 `trim.mp4/audio.wav` 拷到
     英文临时目录（`E:\AI\scratch\mtwork\lipsync_02` 或系统 temp），跑完再拷回。
   - 修后：3/3 成功，43 秒/镜。

2) **超分不用逐帧 ERSGAN 了（太慢）**
   - 逐帧 x4 模型再缩回：**7 秒/帧 → 15 分钟/镜**（anime_6B 也一样，瓶颈是像素量不是参数量）。
   - 新默认：`upscale.py --engine ffmpeg`，lanczos 2.25x + `unsharp=5:5:0.3:3:3:0.0`，**1 秒/镜**。
   - 锐化强度实测：0.8 明显"砂纸脸/AI 塑料感"，**0.3 才接近真实摄影机**（视觉复检通过）。
   - 需要极致细节时仍可 `--engine esrgan`（15 分钟/镜）。

**单镜耗时（实测，4 秒镜头）**
| 阶段 | 分钟 |
|---|---|
| facestill（1 张） | 0.15 |
| i2v（107 帧） | 3.3 |
| lipsync | 0.7 |
| upscale（ffmpeg） | 0.02 |
| **合计** | **~4.2** |

17 镜整集 ≈ **1.2 小时**（旧流程 11.6 小时）。

**遗留可选优化**
- SDXL 关键帧 → FaceID 修脸：denoise 0.45 合适，0.55 会改变五官。
- 若特写仍糊：只对该镜 `--per-frame-face`（+30 分钟/镜）。
- 金属配件（帽徽/项链）AI 易糊成"橡皮泥"，后期加 1~2% 胶片颗粒可显著压住 AI 感。
