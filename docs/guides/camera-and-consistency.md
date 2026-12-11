# AI 短视频：运镜 / 人物 / 背景 实战指南

> 面向本机流水线（P3 推文、P4 短剧）的可操作手册。
> 一句话结论：**运镜决定"是不是 AI 味"，人物决定"像不像同一个人"，背景决定"是不是同一个世界"。**
> 模型与参数细节见 [../models/MODELS.md](../models/MODELS.md)。

> 相关：提示词具体写法见 [提示词技巧速查.md](prompt-techniques.md)。

---

## 一、运镜：三段式提示词公式

专业运镜提示词 = **运镜动作（含起止 + 速度）+ 画面要求（主体做什么）+ 画质锚点（定场句）**

```
镜头缓慢匀速向前推进，从全景推到人物近景，速度平缓不变，   ← 运镜（本模块自动拼）
男人缓缓抬头，眼神从疲惫转为警觉，                           ← 画面要求（每镜 i2v_prompt 手写）
电影级画质，超写实细节，清晰锐利，光影层次分明，画面平稳不抖动  ← 画质锚点（本模块自动拼）
```

- 第 1、3 段由 `tools/camera_moves.py` 提供，第 2 段是 `shots.json` 里每镜的 `i2v_prompt`
- 画质锚点两套：常规 `ANCHOR`（平稳不抖）；动感镜头 `ANCHOR_DYN`（动态模糊自然、节奏凌厉）
- ⚠️ 832×480 的源写"8K"没意义，但定场句对文本编码器仍有效，所以保留质感词、去掉分辨率

### 写法四原则
1. **写清起止**：从哪儿 → 到哪儿（"从全景推到近景"），不写起止模型会乱漂
2. **写明速度**：匀速 / 由缓转急 / 快速推进半秒后刹住
3. **一镜一动作**：多轴复合（推进 + 环绕 + 升降）在 4 步蒸馏下必糊
4. **静帧和运镜成对设计**：要推镜，静帧就得留头顶/四周余量；静帧已是 close up 就别写横摇

---

## 二、39 条运镜库（按本机 i2v 能力分级）

> 本机 i2v = Wan2.1 I2V-14B 480P fp8 + lightx2v **4 步蒸馏**，832×480，65~81 帧。
> 只擅长**小幅、平滑、单一方向**的运动。

- **A 级（稳出）**：4 步蒸馏下也基本不崩，**默认只从 A 级里选**
- **B 级（能出但形变大）**：中景以上、别指望一次过，崩了就换回 A
- **C 级（做不出来）**：写进 i2v 只会得到一团糊 → 当**分镜词汇表**用（写拍摄说明、跟剪辑沟通），不要喂模型

| 级别 | 运镜 | key | 适合场景 | 提示词（可直接拼） |
|---|---|---|---|---|
| A | 缓慢推镜 | `push_in_slow` | 情绪递进、对话前铺垫、高潮蓄力 | 镜头缓慢匀��向前推进，从全景推到人物近景，速度平缓不变 |
| A | 加速推镜 | `push_in_accel` | 由缓到快，视线突然被钉住 | 镜头先缓慢推进，随后逐渐加速推向人物面部，节奏由缓转急 |
| A | 冲击推镜 | `push_in_quick` | 质问、压迫、猛的一下 | 镜头快速向前推进半秒后刹住，由中景猛推到面部特写，冲击力强 |
| A | 缓慢拉镜 | `pull_out_slow` | 结尾收束、揭示环境、抽离情绪 | 镜头从人物近景匀速向后拉远至全景，环境逐渐完整展开，速度平缓 |
| A | 横摇（右） | `pan_right` | 场景介绍、视线转移 | 机位固定不动，镜头从左向右平稳横摇，景物依次滑过画面 |
| A | 横摇（左） | `pan_left` | 场景介绍、视线转移 | 机位固定不动，镜头从右向左平稳横摇，景物依次滑过画面 |
| A | 上摇（脚→头） | `tilt_up` | 角色登场、由局部到全貌 | 机位固定不动，镜头自下而上缓慢摇起，从人物下身摇到面部 |
| A | 下摇（头→脚） | `tilt_down` | 打量、审视、压迫 | 机位固定不动，镜头自上而下缓慢摇落，从人物面部摇到桌面或下身 |
| A | 平行横移 | `dolly_lateral` | 人物行走、边走边说、过场 | 镜头与主体保持平行侧向平移，随人物行进方向移动，背景缓缓流动 |
| A | 跟拍 | `track_follow` | 跟随人物走动 | 镜头跟随主体同步前进，全程保持中景距离，人物始终在画面偏中位置 |
| A | 悬停变焦 | `hover_zoom` | 发现关键线索、点面兼顾 | 镜头先短暂悬停展示整体，再快速变焦推向主体细节，点面兼顾 |
| A | 轨道弧形推镜 | `arc_push` | 对话戏、情感戏，比直线更柔 | 镜头沿弧形轨道缓慢环绕推进，始终锁定主体，运动柔缓有呼吸感 |
| A | 侧拍慢推 | `push_side_slow` | 台词戏、走心情绪 | 从侧前方约四十五度角平稳慢推靠近人物，节奏均匀，情绪递进 |
| A | 逆光推镜 | `backlight_push` | 英雄归来、高光登场 | 逆光环境中镜头匀速向前推进，人物轮廓泛起亮边光晕，呈半剪影 |
| A | 稳定跟拍 | `gimbal_follow` | 叙事主镜头 | 镜头以云台级稳定性同步跟随主体运动轨迹，全程无抖动 |
| A | 呼吸式推拉 | `push_pull_breath` | 内心挣扎、犹豫 | 镜头向前推近一点后短暂停顿，再缓缓退回原位，如呼吸起伏 |
| A | 呼吸运镜 | `still_breath` | 情绪特写、氛围空镜，静态画面也活着 | 机位极轻微前后浮动，幅度很小、速度缓慢，无明显位移，如呼吸节奏 |
| B | 急速后拉 | `pull_out_fast` | 灾难、反转、真相揭示 | 镜头急速向后拉远，人物迅速变小，环境扑面而来，速度由慢转快 |
| B | 低角度仰拍推 | `low_angle_push` | 强者登场、压迫感 | 低机位贴近桌面高度仰角拍摄，镜头稳稳向前推进，强化主体气势 |
| B | 手持跟拍 | `handheld_follow` | 纪实感、惊慌奔跑 | 手持拍摄轻微晃动地跟随人物，画面带自然呼吸感起伏 |
| B | 背影跟拍 | `back_follow` | 代入视角、暗示跟踪 | 镜头位于人物身后跟随前进，只能看到背影，前方空间逐渐展开 |
| B | POV 主观视角 | `pov_follow` | 第一人称代入、追逐 | 第一人称主观视角跟随角色前行，画面带自然呼吸感起伏 |
| B | 甩镜（急摇） | `whip_pan` | 场景硬切、冲击衔接 | 镜头急速横向甩动，画面被强烈动态模糊拉糊，随后在下一画面停稳 |
| B | 逆光升高后拉 | `rise_backlight` | 开篇立世界、结尾收情绪 | 镜头从人物近景的逆光中缓缓升高并向后拉开，展开至大全景 |
| B | 垂直拉升 | `vertical_rise` | 空间展示、情绪沉降 | 镜头垂直向上平稳拉升，无旋转无颠簸，空间层次逐步展开 |
| B | 贴地滑行 | `ground_slide` | 豪车、步战、仪式感 | 超低机位贴近地面平稳向前滑行，地面纹理快速掠过 |
| B | 虚实焦切换（焦点呼吸） | `rack_focus` | 视线引导、剧情转折、前景物体与人物切换 | 机位固定不动，焦点在前景物体与人物面部之间来回切换，虚实如呼吸 |
| B | 瞳孔特写推 | `push_to_eyes` | 震惊、瞳孔缩放 | 镜头从中景面部继续向前推到眼部大特写，睫毛与瞳孔清晰可辨 |
| B | 升降横移复合 | `rise_pan_compound` | 宏大场景开篇 | 镜头同时进行垂直升降与水平横移，画面保持水平不倾斜 |
| B | 遮挡无缝转场 | `occlude_transition` | 借前景遮挡切换时空 | 镜头推进到前景物体完全遮挡画面，再从遮挡物另一侧穿出进入新空间 |
| B | 上帝视角 | `god_view` | 宏大叙事、人渺小世界大 | 九十度垂直俯拍，镜头缓慢拉高鸟瞰全局 |
| C | 环绕运镜 | `orbit_360` | 角色登场、立威（本管线改用 B 级低角度推） | 低角度快速环绕主体一圈，光影随镜头扫过人物 |
| C | 子弹时间 | `bullet_time` | 高能定格（本管线改用时间凝滞） | 主体凝固在画面中心，镜头三百六十度环绕，四周飞溅物悬停 |
| C | 希区柯克变焦 | `hitchcock` | 心理失衡、惊变瞬间 | 镜头推进主体的同时背景向后退去，主体大小不变而背景透视变形 |
| C | FPV 穿越机 | `fpv` | 城市穿梭、战斗追逃 | 第一人称高速飞行，穿梭俯冲绕过障碍物，画面带动态模糊 |
| C | 螺旋俯冲 | `spiral_dive` | 高能动作 | 镜头高速俯冲坠向主体并做三百六十度螺旋环绕 |
| C | 蛇形推进 | `snake_push` | 悬疑、追逐 | 镜头沿 S 形路线左右摆动向前推进，轨迹弯曲 |
| C | 旋转镜头 | `spin` | 眩晕、时空切换 | 镜头以每秒一百八十度匀速旋转 |
| C | 坠落失重 | `fall_free` | 跌落、失重 | 画面随角色一同向下坠落，四周景物向上飞掠 |

### 自动选镜规则（`camera_moves.py` 的 `suggest()/plan()`）

优先级：**段落位置 → 镜头类型 → 情绪张力 → 台词长短 → 轮换**

| 情境 | 倾向选择 |
|---|---|
| 开场 / 建立环境 | `pull_out_slow`、`rise_backlight`、`tilt_up` |
| 对话 / 走心 | `arc_push`、`push_side_slow`、`push_in_slow` |
| 质问 / 压迫 | `push_in_quick`、`push_in_accel`、`tilt_down` |
| 震惊 / 反转 | `pull_out_fast`、`hover_zoom`、`push_to_eyes`（B） |
| 结尾 / 收束 | `pull_out_slow`、`rise_backlight` |
| 空镜 / 环境 | `pan_left/right`、`dolly_lateral`、`gimbal_follow` |
| 连续同类型镜头 | 强制换一个 key（防"整集 zoomIn"的 PPT 感） |

检查命令（不占显卡）：
```powershell
D:\APP\python\python.exe tools/camera_moves.py --list --grade A
D:\APP\python\python.exe tools/camera_moves.py --check projects/shortdrama\<项目>\ep01\video.json
```

---

## 三、人物一致性（跨镜头 / 跨集同一张脸）

### 3.1 三道防线，按顺序做
| 层 | 手段 | 关键参数 |
|---|---|---|
| ① 参考图 | 每角色先出 **正面 + 三视图** ref，人工确认识别性别/年龄/发型 | `sd_charref.py`；参考图错了后面全废 |
| ② 锁脸 | **IP-Adapter FaceID plusv2 SDXL** | weight **0.62** / weight_faceidv2 **0.85** / lora_strength 0.6 |
| ③ 修脸 | FaceDetailer 逐帧重建（口型之后、超分之前） | guide 1024 · steps 18 · cfg 4.5 · **denoise 0.55** · model 必须接 FaceID |

> 权重经验：FaceID 高于 0.75 会把参考图的"动漫线稿感"拉回画面；低于 0.5 锁不住脸。0.62 是写实底模的平衡点。
> 修脸 denoise 0.55 是"嘴部清晰度 46.9 / 身份余弦 0.547"的实测最优点；再高会掉脸型并抖。

### 3.2 wardrobe 是硬约束，不是提示词
FaceID 只锁脸，**锁不住帽子和衣服**。同一角色跨镜头换装/掉帽子，基本都出在这。

`series.json` 里必须写：
```json
"秦禹": {
  "ref_images": ["ref/秦禹-face.png"],
  "seed": 771203,
  "faceid_weight": 0.62, "faceidv2_weight": 0.85,
  "wardrobe": "worn faded charcoal wool jacket over a plain grey shirt, dark trousers",
  "voice": "it_narrator_m"
}
```
- 单品要**具体可画**：颜色 + 材质 + 位置
- ❌ `"police uniform"` → 每镜都不一样
- ✅ `"dark navy uniform with stiff epaulettes, peaked cap, gold collar insignia"` → 稳

`_patch_video_from_shots()` 会自动把 wardrobe 拼进每镜 `visual`，不用手写。

### 3.3 seed 与角色绑定
- 每角色一个固定 `seed`，写进 series.json
- 同角色所有镜头复用；换 seed = 换人
- 空镜不绑 seed（否则构图会重复）

### 3.4 构图红线（比参数更省时间）
| 红线 | 原因 | 对策 |
|---|---|---|
| 手部近景 | 手指融合/穿模，FaceDetailer 也救不回 | 中景/半身，让手有遮挡或缩小 |
| 脸部大特写做 i2v | 眼睛 flicker（开→垂→开） | 特写用静帧或极小幅动作 |
| 持械/多人镜头用 InstantID | 会把构图强行怼成脸部特写 | 用 FaceID（构图自由） |
| 参考图未验证 | LoRA 名字"斯文帅气男"可能输出女或白发小孩 | 出图后先人脸核对再入库 |

---

## 四、背景一致性（同一个世界）

### 4.1 locations 场景表 + 固定 seed
`series.json`：
```json
"locations": {
  "loc-street": { "env": "rainy northern city street at night, wet asphalt, neon reflections",
                  "seed": 771203, "palette": "cold blue-grey with warm sodium light" },
  "loc-interior": { "env": "cramped apartment interior, peeling wallpaper, single bulb",
                    "seed": 883517, "palette": "warm dirty amber" }
}
```
- 每个镜头在 shots.json 填 `"scene": "loc-street"`
- `short_drama._patch_video_from_shots()` 自动套 **同 env 前缀 + 同 seed + palette**
- 效果：同一地点跨镜头背景连贯，不同地点风格又区分得开

### 4.2 建立镜（establishing shot）
- 每换一个地点，**第一镜给空镜大全景**（`no people`），交代空间与时间
- 空镜里不要放主角，否则后面中景会显得"跳"
- 空镜用 plain txt2img（不挂 FaceID），分辨率可给到 1344×768

### 4.3 光线与时间统一
| 维度 | 做法 |
|---|---|
| 时间 | 整集统一（白天/黄昏/深夜），写在 `series.json` 顶层 style |
| 光源方向 | 同一场景保持同一主光方向（窗光/路灯/顶灯），写进 env |
| 色温 | palette 固定；跨场景要有区分但不跳（冷街 / 暖室内） |
| 大气 | 雨/雾/雪/尘埃整集统一，不要一会儿有雾一会儿干净 |

### 4.4 景深与层次
- 每个画面至少三层：**前景（遮挡物）+ 中景（主体）+ 远景（环境）**
- 前景可以是门框、雨帘、树枝、人群虚影 —— 立刻"电影感"
- prompt 里写 `shallow depth of field, foreground bokeh` 比后期做虚化自然

---

## 五、分镜节奏（避免"PPT 感"）

1. **景别轮换**：大全景 → 中景 → 近景 → 特写，不要连续 3 个同景别
2. **一镜一信息**：一镜只讲一件事（一句台词 / 一个动作 / 一个反应）
3. **每镜 2~5 秒**（P4）；说话镜头按台词时长 + 0.3~0.5s 呼吸
4. **动作镜头 vs 反应镜头交替**：说话的人 → 听的人的反应，节奏才有张力
5. **每 3~4 镜给一个"呼吸"**：空镜、静物、环境，观众才不疲劳
6. **转场**：同场景直接切；跨场景用空镜过渡或声桥（下一镜声音提前 0.3s 进入）

---

## 六、出片前检查清单

**运镜**
- [ ] 每镜都有 `move`，且都是 A 级（除非手工指定）
- [ ] 没有连续 3 镜同一个 key
- [ ] 静帧构图给运镜留了余量（推镜留头顶、横摇留两侧）

**人物**
- [ ] 每角色 ref 已验证（性别/年龄/发型）
- [ ] wardrobe 具体可画，且已写进 series.json
- [ ] 每角色 seed 固定
- [ ] 没有手部近景 / 脸部大特写 i2v

**背景**
- [ ] 每个地点在 locations 表登记（env + seed + palette）
- [ ] 每换地点有建立镜
- [ ] 光线方向、时间、大气整集统一

**技术**
- [ ] 顺序：i2v → lipsync → face_restore → upscale → render（不可反）
- [ ] ComfyUI flag 切对：出图 `--disable-dynamic-vram`；i2v/超分 aimdo 开；口型前杀进程
- [ ] `_tmp` 在项目内，跑完清理

---

## 七、速查：常用提示词片段

```
运镜（A 级）
  缓推：镜头缓慢匀速向前推进，从全景推到人物近景，速度平缓不变
  缓拉：镜头从人物近景匀速向后拉远至全景，环境逐渐完整展开，速度平缓
  横摇：机位固定不动，镜头从左向右平稳横摇，景物依次滑过画面
  上摇：机位固定不动，镜头自下而上缓慢摇起，从人物下身摇到面部
  弧推：镜头沿弧形轨道缓慢环绕推进，始终锁定主体，运动柔缓有呼吸感

画质锚点
  常规：电影级画质，超写实细节，清晰锐利，光影层次分明，画面平稳不抖动
  动感：电影级画质，超写实细节，动态模糊自然，节奏凌厉，主体清晰可辨

人物正向补强
  semi-realistic 2.5d render, smooth soft shading, subsurface scattering,
  detailed textures, polished concept art, depth of field, volumetric light

人物负向
  anime, manga, illustration, cg render, plastic skin, waxy skin, airbrushed,
  beauty filter, makeup, oversized round eyes, doll-like, extra fingers,
  fused fingers, mutated hand, deformed face, extra teeth

背景层次
  shallow depth of field, foreground bokeh, layered composition,
  atmospheric haze, volumetric light rays
```

---

*最后更新 2026-12-11。运镜库以 `tools/camera_moves.py` 为准（本文表格由其导出）。*
