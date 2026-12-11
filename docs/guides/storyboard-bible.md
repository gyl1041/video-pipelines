# 分镜脚本规范（Storyboard Bible）v1

> 目的：把"能出片的分镜"从**一串镜头描述**升级成**片级设定书**。
> 参照用户提供的高端商业片脚本结构（人物与资产 / 场景与光线 / 站位与连续性 / 分镜与台词 / 声音与剪辑）。
> 配套：`series.json`（跨集资产）+ `shots.json`（逐镜）+ `bible.md`（片级设定）。

> 相关：提示词具体写法见 [提示词技巧速查.md](prompt-techniques.md)。

---

## 为什么要有 bible

我们原来的流程只写 `shots.json`，结果是：
- 同一角色衣服每镜变（因为没有 wardrobe 硬约束）
- 光线方向跳（这镜右光、下镜左光）
- 道具凭空出现/消失（水柱断了、瓶口换位置）
- 声音只有 BGM，没有环境底噪和实声，成片"空、假"

**bible 解决的是"片级一致性"，shots.json 解决的是"逐镜内容"，两者缺一不可。**

---

## 文件分工

| 文件 | 层级 | 内容 |
|---|---|---|
| `bible.md` | **片级（人工可读）** | 人物/资产、场景光线、站位轴线、声音设计、剪辑意图 |
| `series.json` | 系列级（机器读） | characters（ref/wardrobe/seed/voice）、locations（env/seed/palette）、style |
| `shots.json` | 逐镜（机器读） | 每镜 speaker/visual/i2v_prompt/move/scene/cast/props/sound |
| `video.json` | 生成物 | 由上面三者合成，喂给 Remotion / i2v |

> 规则：**bible.md 是人写给人看的**（导演意图），机器读的字段必须落到 series.json / shots.json。
> 两者不一致时，以 json 为准（因为机器只读 json）。

---

## 一、人物与资产（section 1）

```markdown
## 一、人物与资产

本片不设出镜讲述人（/ 设讲述人：…）。画面只出现手部动作。
手部：30 岁女性，冷白哑光肤色，短弧圆指甲无彩绘，米白粗麻长袖挽到小臂中段，袖口洗旧毛边。
旁白：画外音，中文男声低音 40 岁上下，气声垫底、语速偏慢、句尾自然下沉，全程不喊不扬。
产品：青柚乌龙冷泡茶 320ml 直身透明玻璃瓶，哑光墨绿标签，竖排米白楷体「青柚乌龙」，哑金旋盖，瓶肩细磨砂。
道具清单与初始位置：
  竹编采柚篮（初始：画面右下石台）
  竹匾（初始：木架，画面中央偏右）
  玻璃量壶（初始：画面中央木台，壶口朝右）
  玻璃冰杯（初始：画面中央托盘，内有四块方冰）
  木质托盘（贯穿后段，始终画面中央）
  青柚整果/切片（初始：砧板左侧）
```

对应 json：
```json
"series": {
  "narrator": { "on_camera": false, "voice": "画外音男声低音", "note": "气声垫底、句尾下沉" },
  "product": { "name": "青柚乌龙冷泡茶", "spec": "320ml 直身透明玻璃瓶…", "label": "竖排米白楷体" },
  "props": {
    "竹编采柚篮": { "init": "画面右下石台", "appear": [3] },
    "玻璃量壶":   { "init": "画面中央木台，壶口朝右", "appear": [5,6] },
    "木质托盘":   { "init": "画面中央", "appear": "always" }
  }
}
```

**关键点**
- 角色的 **wardrobe 必须写具体可画**（颜色+材质+位置），否则 FaceID 也锁不住
- 道具要写 **初始位置 + 出现镜头 + 消失时机**，避免"凭空出现"
- 旁白是否出镜要写明（出镜就要做口型，不出镜就 `lip: false`）

---

## 二、场景与光线（section 2）

```markdown
## 二、场景与光线

全片国潮东方美学，高端茶饮商业大片质感，真实微距实拍，皮肤与果皮保留真实纹理。
六空间与光位：
1. 山坳青柚林｜清晨六点｜太阳在画面右侧低角度斜射，光穿雾成柱，雾从左下漫入，背景压暗
2. 老宅院落茶室｜日间｜唯一光源=画面右侧木格窗暖白光，背景深色木构暗部
3. 冷泡工作台｜光来自画面右上方 4000K 顶灯，灰色水泥台面，背景暗到只剩轮廓
4. 产品特写台｜墨绿背景纸，顶部柔光箱主光，右侧反光板补边，瓶边缘细亮轮廓
5. 都市窗边｜阴天，灰蓝天光从右前方落地窗进，室内无主灯，人物作逆光剪影
6. 结尾纯色墨绿背景，顶部柔光，产品居中

色调：青绿、墨绿、米白为骨；冷暖只靠侧光与暗部，不加彩色氛围光。
**光源写一次、逐镜继承。**
```

对应 json（locations，机器读取）：
```json
"locations": {
  "loc-grove":   { "env": "mountain pomelo grove at dawn, low sun from frame right, fog beams, dark background",
                   "light": "right low-angle sun, backlit leaf edges",
                   "palette": "green-teal + warm rim light", "seed": 120001 },
  "loc-teahouse":{ "env": "old courtyard tea room, single warm light from right wooden lattice window",
                   "light": "right window key, deep shadow background", "palette": "warm amber + dark wood", "seed": 120002 }
}
```

**关键点**
- 每个地点必须有 `light`（光从哪来），且**全片方向一致**：写"画面右侧"就全片右侧
- `palette` 只做冷暖倾向，不要写"五彩氛围光"（模型会乱加色）
- 有光才有质感；无主光的场景（都市窗边）要明确写"逆光剪影/无主灯"

---

## 三、站位与连续性（section 3）★ 我们以前完全缺

```markdown
## 三、站位与连续性

方位与轴线：产品、水流、倾倒路线固定在画面中轴到右侧之间；手部一律从右侧入画、向左侧出画。
道具状态链：青柚整果 → 枝头摘下 → 竹篮 → 切开 → 砧板左侧 → 切片入壶后不再出现；
           玻璃瓶 → 托盘中央 → 手从右侧拿起 → 开盖 → 倾倒 → 放回托盘右侧，此后不动；
           玻璃冰杯 → 全程停在托盘、位置不变。
跨镜承接：镜06 直接承接镜05 同一股水柱（水柱不中断、壶口高度不变）；
         镜12 承接镜11 同一瓶口（瓶身倾角连续、瓶口不移）；
         镜10 的瓶身霜雾延续镜09 同一瓶体（覆盖面积不变）。
光影承接：山坳段右侧低角度阳光方向全片继承，进室内由右侧窗光接管，方向不跳。
```

对应 shots.json 字段：
```json
{ "i": 6, "entry": "none", "exit": "none",
  "carry": { "from": 5, "what": "same water stream, spout height unchanged" },
  "props": { "玻璃量壶": "holding water, mouth toward right" },
  "light": "inherit" }
```

**关键点（这节决定"像不像一个片子"）**
- **入画出画方向**：全片统一（手/人只从一侧入画），否则观众方向感崩
- **跨镜承接**：连续动作拆成两镜时，必须写清"接哪一镜、接什么、什么不能变"
- **道具状态机**：每个道具在每个镜头处于什么状态，写出来就不会忽有忽无
- **光方向继承**：`"light": "inherit"` 表示沿用该场景设定，不重新描述

---

## 四、分镜与台词（section 4）

```markdown
镜头01｜00:00–00:03｜远景，固定机位微推｜山坳青柚林全貌，晨雾横向缓慢流动，右侧斜射光柱穿过树冠，叶片边缘逆光亮边。
旁白①（00:03–00:09，跨镜02–04）：“云雾压坡，红壤陡峭，茶树在石缝里扎根”
```

标准格式 **`镜头｜时间码｜景别+机位+运镜｜画面内容`**，对应 json：
```json
{ "i": 1, "t": [0, 3], "shot": "远景", "camera_fixed": true, "move": "push_in_slow",
  "visual": "山坳青柚林全貌，晨雾横向缓慢流动，右侧斜射光柱穿过树冠，叶片逆光亮边",
  "i2v_prompt": "晨雾缓慢横向流动，光柱穿雾，叶片轻微摆动",
  "speaker": "旁白", "text": "云雾压坡，红壤陡峭，茶树在石缝里扎根",
  "cast": [], "scene": "loc-grove", "lip": false }
```

**关键点**
- 时间码是**硬约束**：台词时长必须装得下，长句先按标点断
- **景别递进**：远 → 中 → 近 → 特写，不要连续三个同景别
- 机位写"固定/微推/环绕"，`move` 字段取 `camera_moves.py` 的 A 级 key
- 一句旁白可跨多镜（写 `跨镜02–04`），但**只说一次**，不要每镜重复

---

## 五、声音与剪辑（section 5）★ 我们以前只有 BGM

```markdown
## 五、声音与剪辑

贯穿底噪：山坳=风过柚叶沙沙+远处鸟鸣；老宅=木构吱呀+风铃；工作台=冷链低频低鸣；都市=隔玻璃街道底噪。
事件实声（逐一点名保留）：露珠滑落(02)、柚离枝脆断(03)、竹匾落架(04)、注水声(05-06)、刀入柚皮(07)、切片落水(08)、霜面凝结(09)、旋盖松开(11)、茶汤撞冰(12)、冰块开裂(13)、水珠落地(15)。
BGM：古筝单音+竹笛气声，底铺低频电子脉冲，冷冽克制；00:09 轻入，霜雾特写处第一次起伏；00:35 起逐层退出，留一枚古筝泛音到片尾淡出。
高潮让位：00:35 旁白⑤后，BGM 与底噪同时下压两级，只留冰块细裂与水珠实声，留 5 秒呼吸；末镜旁白在静默中落地。
切点意图：前九秒横向切点与右侧阳光方向一致；中段切点压在动作完成瞬间；后段由特写静帧切黑。
结尾：末镜定格约 1 秒后整帧切黑，底噪与泛音同步收住，不留尾音；无 logo 动画、无字幕条、无飘字特效。
```

对应 json：
```json
"sound": {
  "ambience": { "loc-grove": "wind through pomelo leaves + distant birds",
                "loc-workshop": "low refrigeration hum" },
  "sfx": { "2": "dew drop slides", "3": "branch snap", "12": "tea hits ice, crisp" },
  "bgm": { "in": 9, "swell": [20, 24], "out": 35, "style": "guzheng single notes + bamboo flute air, low pulse" },
  "duck": { "at": 35, "db": -8, "until": 40 },
  "end": { "freeze": 1.0, "cut": "black", "no_logo": true }
}
```

**关键点**
- **底噪必须分场景**，且过渡连贯（同一空间感）
- **实声逐条点名**：有声音画面才"实"，否则像无声动画
- **高潮让位**：最动人的一刻往往是"静"，硬塞 BGM 会毁掉
- **结尾收干净**：定格→切黑→声画同收，不留尾音

---

## 六、字段映射速查（给流水线用）

| bible 章节 | json 位置 | 谁读 | 用途 |
|---|---|---|---|
| 人物外观/服装 | `series.characters[c].appearance/wardrobe` | sd_gen | 拼进每镜 visual |
| 角色 seed | `series.characters[c].seed` | sd_gen | 固定人脸 |
| 角色音色 | `series.characters[c].voice` | tts_multi | 分轨合成 |
| 旁白是否出镜 | `series.narrator.on_camera` | short_drama | 决定 `lip` |
| 产品/道具 | `series.props` | sd_gen | 写进 prompt，防漂 |
| 地点环境 | `series.locations[l].env` | sd_gen/short_drama | 场景前缀 |
| 光位 | `series.locations[l].light` | sd_gen | 拼进 visual |
| 色调 | `series.locations[l].palette` | sd_gen | 色调锚定 |
| 入出画 | `shots[i].entry/exit` | camera_moves | 选运镜方向 |
| 承接 | `shots[i].carry` | 人工/QC | 连续性检查 |
| 道具状态 | `shots[i].props` | 人工/QC | 状态机校验 |
| 景别/机位 | `shots[i].shot/camera_fixed` | camera_moves | 选运镜 |
| 时间码 | `shots[i].t` | tts_multi | 时长对齐 |
| 实声/BGM/让位 | `sound` | make_video | 混音 |

---

## 七、落地建议（按收益排序）

1. **先补 wardrobe + locations.light + palette**（改动最小，立刻提升一致性）
2. **再加 props 状态链 + entry/exit 方向**（治"道具忽有忽无/方向乱跳"）
3. **再加 sound 段**（实声逐条点名 + 高潮让位，成片质感提升最明显）
4. **最后做 QC 校验**：扫描 shots.json，检查"同角色 wardrobe 是否一致 / 承接镜是否连续 / 景别是否连续三个相同"

> 当前流水线已支持 1、3 的部分字段（wardrobe、locations、i2v_prompt、move）。
> props 状态链、entry/exit、sound 段需要后续在 `short_drama.py` / `make_video.py` 里接线。

---

*最后更新 2026-12-11 · 模板见 `projects/shortdrama\_template\bible.md`*
