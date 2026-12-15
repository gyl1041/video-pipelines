# 提示词技巧速查（图片 / 视频 / 本机适配）

> 面向本机：图片 = ComfyUI + Juggernaut XL v9（SDXL）；视频 = Wan2.2 TI2V-5B 720p + Wan22-Turbo 4 步。
> 自动生成工具见 [提示词生成器.md](prompt-builder.md)。
> 运镜细节见 [AI运镜与一致性指南.md](camera-and-consistency.md)；片级设定见 [分镜脚本规范-Bible.md](storyboard-bible.md)。

---

## 〇、一句话总纲

> **主体（谁）+ 环境（在哪）+ 风格（什么调性）+ 参数（画质/镜头）**

三条铁律：
1. **核心信息前置**，控制在 50~80 词（中文 60~120 字），堆词反而让模型抓不住重点
2. **图片和视频的提示词逻辑不同**——图片拼"画质词"，视频拼"动作 + 运镜"
3. **能具体就具体**："一个房间" 不如 "深色木质书架占满整面墙的复古书房"

---

## 一、人物提示词

### 万能公式
`性别 + 年龄 + 五官特征 + 服饰 + 表情 + 光线 + 画质参数`

### 古风
```
古风仙侠女主，20 岁，柳叶眉丹凤眼，白色飘逸长裙，手持长剑，冷峻侧颜，逆光剪影，电影级光影，8K 超清
古代将军，35 岁，浓眉大眼络腮胡，黑色铠甲，战损血迹，仰拍视角，史诗感，暖色调夕阳
```

### 现代
```
霸道总裁，30 岁，棱角分明，黑色定制西装，冷峻表情，办公室落地窗前，侧光打在脸部轮廓，电影质感
甜宠女主，22 岁，圆脸甜美，粉色针织衫，阳光透过窗帘，温暖笑容，日系清新
```

### 本机适配（重要）
| 技巧 | 在我们这条链上怎么做 |
|---|---|
| "电影级光影 / cinematic lighting" | ✅ 有效，直接写进正向 |
| 指定光向（侧光/逆光/顶光） | ✅ **必写**，否则默认正面平光（最"塑料"） |
| "8K 超清 / highly detailed" | ⚠️ 图片里改成 `highly detailed, sharp focus, intricate skin texture`；**i2v 里无效，删掉** |
| `--ar 9:16` 这类参数 | ❌ SDXL 不认，用分辨率控件（竖屏 704×1216） |
| 中文长句 | ⚠️ SDXL 对中文理解弱 → 人物描述统一用**英文**，中文只留在剧本层 |

**我们的人物正向模板**
```
{age} year old {gender}, {face features}, {hair}, wearing {wardrobe: color + material + position},
{expression}, {light direction} light, semi-realistic cinematic still, highly detailed skin texture,
sharp focus, shallow depth of field
```
**人物负向（固定）**
```
anime, manga, illustration, cg render, plastic skin, waxy skin, airbrushed, beauty filter,
makeup, oversized round eyes, doll-like, extra fingers, fused fingers, mutated hand,
deformed face, extra teeth, lowres, blurry, watermark, text
```

---

## 二、场景提示词

### 万能公式
`场景类型 + 具体元素 + 色调 + 氛围词 + 镜头角度`

```
现代总裁办公室，落地窗外城市夜景，深色实木办公桌，台灯暖光，低调奢华，冷色调，广角镜头
江南园林庭院，假山流水，竹林掩映，石桥凉亭，晨雾缭绕，水墨风格，远景
医院走廊，白色墙壁荧光灯，冷清压抑，冷色调，长焦纵深
```

### 本机适配
- 场景一律**英文**（SDXL）：`modern CEO office, floor-to-ceiling windows with city night view, dark oak desk, warm desk lamp, low-key luxury, cool palette, wide angle`
- **光写进场景**（我们的 `locations.light` 字段）：`single warm light from right lattice window`
- **每个地点只写一次**，之后镜头继承（见 Bible 第二节）
- 空镜（no people）给到 **1344×768**，人物镜头 1216×704

---

## 三、情绪与动作

AI 短剧最被吐槽的是"全员面瘫"——因为提示词里根本没写情绪。

### 情绪词库（中 → 英）
| 中文 | 英文 |
|---|---|
| 愤怒 | angry, furrowed brows, clenched jaw |
| 震惊 | shocked, wide eyes, parted lips |
| 悲伤 | sorrowful, teary eyes, downturned mouth |
| 恐惧 | fearful, trembling lips, wide eyes |
| 厌恶 | disgusted, wrinkled nose |
| 冷漠 | cold stare, expressionless, flat gaze |
| 得意 | smug, slight smirk, raised chin |
| 疲惫 | weary, heavy eyelids, slack expression |
| 隐忍 | restrained anger, jaw tight, eyes wet but steady |

> ⚠️ 中文情绪词 SDXL 几乎不认；**必须翻成英文短词组**。
> i2v 里再加"微表情变化"：`expression shifts from weary to alert`。

### 动作模板
```
男女主拥抱，男主轻抚女主头发，闭眼沉醉，逆光暖色调，慢动作，电影感
女主愤怒推搡男主，男主后退踉跄，表情震惊，动态模糊，紧张氛围
女主蹲地哭泣，双手抱膝，头埋在臂弯，雨滴落在身上，冷色调，特写镜头
```
本机换算：
- 静态图负责**姿态与构图**（`embracing, hand stroking her hair, eyes closed`）
- i2v 负责**动作过程**（`he slowly strokes her hair, she closes her eyes`）
- **不要在一张静帧里塞复杂动作**，动作交给 i2v

---

## 四、镜头语言（中英对照 + 本机可行性）

| 中文 | 英文 | 本机 i2v 可行性 |
|---|---|---|
| 特写 | close-up shot | ✅ A 级（但别配大范围运镜） |
| 仰拍 | low angle shot | ✅ 静帧就好，i2v 里写 `low angle` 即可 |
| 俯拍 | high angle shot | ✅ |
| 慢动作 | slow motion | ⚠️ i2v 不支持变速，后期 `setpts` 或 Remotion 做 |
| 推镜头 | dolly in / push in | ✅ A 级（`push_in_slow`） |
| 拉镜头 | dolly out | ✅ A 级 |
| 跟拍 | tracking shot | ⚠️ B 级，易形变 |
| 变焦推拉（眩晕） | dolly zoom | ❌ C 级，本机做不出来 |
| 环绕 | orbit / arc shot | ⚠️ 半圈可以（B），360° 不行 |
| 甩镜 | whip pan | ⚠️ B 级，动态模糊重 |

> 结论：**镜头语言写在静帧里决定构图，写在 i2v 里决定运动**。两边一致性由 `camera_moves.py` 保证。

组合示例（本机版）：
```
静帧：close-up, tears sliding down her cheek, background bokeh, warm rim light, cinematic still
i2v ：泪珠沿脸颊缓慢滑落，发丝轻微浮动，镜头缓慢推近，速度平缓
```

---

## 五、工具差异（最重要的一节）

| | 图片（SDXL / MJ） | 视频（Wan2.1 / 可灵 / Runway / Pika） |
|---|---|---|
| 核心拼什么 | 画质词、细节词、风格词 | **动作动词 + 运镜 + 光影变化** |
| 语言 | 英文更稳 | Wan2.1 中文原生；Runway 英文；可灵中文 |
| "8K / highly detailed" | 有效（提升细节） | **基本无效**，纯占位 |
| 一张图/一镜能塞多少 | 可堆很多细节 | **一镜一个动作**，多了必糊 |
| 时长 | — | 本机 2~5s（≤81 帧 @16fps） |
| 主体一致性 | ref + FaceID | 首帧决定一切（i2v 无参考图能力） |

### 四家视频工具的性格（了解即可）
- **可灵**：人物动作/表情强 → 提示词用**动词开头**、描述连续动作、少写场景
- **Runway**：镜头语言强 → 英文、强调运镜与光影变化
- **Pika**：风格化/二次元 → 大胆写风格，不追求写实
- **本机 Wan2.1**：小幅平滑单轴运动强 → 中文、一镜一动作、A 级运镜、832×480

### 同一句的三种写法
```
❌ 图片式（喂 i2v 会糊）
8K ultra detailed cinematic, woman standing in rain, dramatic lighting, masterpiece

✅ i2v 式（本机）
女人站在雨中，雨水顺着发梢滴落，她缓缓抬头，嘴唇微动，镜头缓慢推近

✅ i2v 式（英文，Runway 用）
Slow push-in, woman standing in rain, water dripping from her hair, she slowly lifts her head
```

---

## 六、常见问题

**Q：越长越好吗？**
不是。50~80 词最佳，核心信息前置。堆 30 个 tag 的图往往最平庸。

**Q：同样提示词为什么每次不一样？**
随机性。**固定 seed** 才能复现——我们的流水线里角色 seed 写在 `series.json`，同角色所有镜头复用。

**Q：中文还是英文？**
- 静帧（SDXL）→ **英文**
- i2v（Wan2.1）→ **中文**（原生中文编码器）
- 剧本/旁白/分镜 → **中文**

**Q：为什么我写"美女"总出网红脸？**
把"美"换成**具体特征**：`oval face, high cheekbones, monolid eyes, faint freckles, thin lips`。越具体越不像模板脸。

**Q：为什么人物每镜都变？**
三个原因：① 没有 ref 图 ② 没挂 FaceID ③ 衣服没写死。对应解药见 [AI运镜与一致性指南.md](camera-and-consistency.md) 第三节。

---

## 七、本机落地清单

| 层 | 已自动化 | 仍需手写 |
|---|---|---|
| 人物 | wardrobe / seed / FaceID / 负向词 | 五官细节、情绪词 |
| 场景 | locations.env/light/palette 前缀 | 具体元素（桌椅、道具） |
| 运镜 | `camera_moves.py` 39 条自动选 | 少数手工指定的特殊镜头 |
| i2v | 三段式拼装（运镜+动作+锚点） | 每镜的动作描述 |
| 声音 | — | 底噪、实声、BGM（Bible 第五节） |

> 记住这个顺序：**剧本（中文）→ 分镜（中文+英文 visual）→ 静帧（英文）→ i2v（中文动作）**。
> 语言不是随便选的，每一层都有它擅长的那一种。

---

*2026-12-11 整理。原始素材：可灵短剧提示词方法论（人物/场景/情绪/镜头/工具差异），已按本机 SDXL + Wan2.1 改写。*

---

## 八、Seedance 2.0 短剧提示词法（2026-12 更新）

> 参考：[ZeroLu/awesome-seedance](https://github.com/ZeroLu/awesome-seedance) 的「短剧与网剧」样例。
> Seedance 2.0 的原生格式（时间码、多段、`【风格】/【人物】`）Wan 不吃，但它的**内容组织**可以直接迁移。
> 已落地为 `tools/seedance_prompt.py`，`i2v_gen.py` 默认走这套（`--prompt-style plain` 可退回旧拼法）。

### 8.1 四条可迁移的写法

1. **信息顺序**：风格质感 → 景别 → 人物（外貌/服装）→ 动作 → 环境/光/色调 → 运镜 → 口型 → 画质锚点。
2. **一致性写死**：`人物面部、发型和服装与首帧完全一致`，服装用具体单品（颜色+材质+位置），不写「警服」。
3. **台词短、口型对得上**：台词 ≤30 字；有台词的镜头写 `开口说“台词”，口型自然，表情随台词变化`。
4. **情绪落到可画的微表情**：不写「很悲伤」，写「眼眶发红、嘴唇发颤、下颌绷紧」；一镜只推一个主动作。
5. **文字道具只露大字**：文件/档案/招牌要让观众读到内容时，写「只需看清大字/印章，不要密集小字」；Wan 画小字会糊成乱码，字幕交给后期。

### 8.2 本机模板（由 `seedance_prompt.compose()` 自动生成）

```
电影级写实短剧质感，真实皮肤纹理，自然光影，{景别}，
{主体动作}，{微表情}，环境：{locations.env}，{locations.light}，
{运镜句}，人物面部、发型和服装与首帧完全一致（服装：{wardrobe}），
{speaker}开口说“{台词}”，口型自然，表情随台词变化，
电影级画质，超写实细节，清晰锐利，光影层次分明，画面平稳不抖动
```

镜头**没有**人物时，一致性句自动换成 `环境与首帧保持一致，画面稳定不闪烁`。
双人镜会分别写服装：`（秦禹：…；小庄：…）`，避免「（服装：A）」被理解成两个人都穿 A。

人物识别顺序：`cast` → `on_screen`/`speaker` → 从 `i2v_prompt`/`visual` 里匹配 `series.characters` 的名字。
**只看动作/画面，不看旁白**——旁白说「秦禹掏出一个小袋子」，画面可能只是袋子的特写，不应因此挂人物约束。
缺 cast 但画面里确实有人的镜头，可自动补：

```bash
python tools/seedance_prompt.py --infer-cast <epXX>/shots.json          # dry-run
python tools/seedance_prompt.py --infer-cast <epXX>/shots.json --apply  # 只补缺失字段
```

### 8.3 改造前后（ep01 第 3 镜）

```
改造前（只有主体动作 + 运镜 + 锚点）：
女人伸手轻轻拉住秦禹的衣袖，回头看了一眼身后的旧门市房，嘴唇发颤，
镜头沿弧形轨道缓慢环绕推进……，电影级画质……

改造后（Seedance 式）：
电影级写实短剧质感，真实皮肤纹理，自然光影，中近景，
女人伸手轻轻拉住秦禹的衣袖，回头看了一眼身后的旧门市房，嘴唇发颤，
环境：ruined shantytown street in a post-apocalyptic wasteland，dim cold overcast daylight，
镜头沿弧形轨道缓慢环绕推进，始终锁定主体，运动柔缓有呼吸感，
人物面部、发型和服装与首帧完全一致（服装：a faded pale floral cotton dress under a worn dark coat），
女人开口说“小哥，三十块。”，口型自然，表情随台词变化，
电影级画质，超写实细节，清晰锐利，光影层次分明，画面平稳不抖动
```

### 8.4 用法

```bash
# 体检一集：打印每镜最终提示词 + 缺项（台词过长/缺动作/缺 scene/抽象词）
python tools/seedance_prompt.py --check <ep01>/video.json

# 单句试写
python tools/seedance_prompt.py --text "女人拉住衣袖，回头看了一眼" --move arc_push

# 出片时默认已启用；想退回旧行为
python tools/i2v_gen.py <video.json> --prompt-style plain
```

**注意**：这套改的是**下一次 i2v 生成**的提示词。已经出好的片段不会因为改提示词而自动变好；
要看到效果需要 `--force` 重出对应镜头（每镜约 2–3 分钟）。
