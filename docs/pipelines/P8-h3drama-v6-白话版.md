# h3drama v6 流水线（白话版）— 每一步吃啥、吐啥

> 一句话：**小说 → 出"演员定妆照 + 场景照 + 道具照" → 每段画一张四宫格 → 用四宫格把这段剧情写成视频提示词 → 拿定妆照+场景照+道具照+提示词去参考生视频 → 一段段拼成片。**
> 首帧图已彻底放弃（不再生成、不再使用）。

## 第 0 步：小说 → 剧本说明书（shuohao 7 个 skill，已跑完）
输入：你给的小说片段 `characters\book.txt`
产出（都在 `ep01_novel\`）：outline(大纲) / cast(角色表) / art(场景+道具表) / script(剧本) / staging(站位) / storyboard(分镜表：8 段，每段有镜头动作、台词、音效、出场人物、用到的道具)

## 第 1 步：演员定妆照（7 张）
- 谁生成：cast 里每个角色的外貌描述 + krea2 文生图
- 落在：`charrefs\sheet01-07.png`（写实，含面部特写+正/侧/背三视图）
- 给谁用：四宫格 图2、参考生视频
- 代表谁：01 秦禹 / 02 小庄 / 03 光头壮汉 / 04 乞讨女人 / 05 灰袄老人 / 06 灰蓝头巾妇女 / 07 瘦小孩

## 第 2 步：场景照（4 场景 × 3 张 = 12 张）
- 谁生成：art.scenes 的英文描述 + 空间锚点(anchors) + 时段光线 → krea2 文生图，无人空镜
- 落在：`sceneviews\S01/S02/S03/S04` 各 `front/side/far.png`
- 给谁用：四宫格 图1（front）、参考生视频（front+side+far 三张都挂）

## 第 3 步：道具照（3 张）
- 谁生成：art.props 的描述 + 锚点 → krea2 文生图（纯白底、无手、无人）
- 落在：`props\P01_帆布袋.png / P02_米袋.png / P03_左轮手枪.png`
- 给谁用：参考生视频（该段分镜里点名用到的道具就挂哪张）；四宫格 prompt 里写道具名/特征

## 第 4 步：四宫格分镜图（每段 1 张，8 张）
- 输入三样：
  - 图 1 = 该段场景的 `sceneviews\<S>_front.png`
  - 图 2 = 该段出场角色的定妆图（一个角色直接给；两个就左右横拼成一张）
  - 文字 = 四宫格母模板（16:9、2×2、P01→P04、细黑线、无文字）+ 该段 4 格动作（quads_plan.json）+ 道具名 + 写实风格 + 黄昏光
- 谁生成：krea2 双图编辑工作流（api05_double）
- 落在：`quads_ref\E01-0x.png`
- 干什么：只用于下一步推提示词，不进成片

## 第 5 步：四宫格 + 剧情 → 图生视频提示词
- 输入：quads_plan 的 4 格 + storyboard 原 h3Prompt（台词/音效/时间）+ 站位 → LLM（LiteLLM pipe-brain）
- 落在：`prompts_v6.json`（每段一条 H3 格式提示词：时间点+镜头运动+动作+`<d>`台词+音景）
- 给谁用：参考生视频

## 第 6 步：参考生视频 Ref2V（每段 1 条 mp4，8 条）
- 输入（每段）：**出场角色定妆图（≤3）+ 该场景 3 张视图 + 该段道具图**（总计约 5–7 张参考图）+ 第 5 步提示词
- 提示词开头自动写：图1 是 XX 定妆图；图2-4 是场景正/侧/远视图；图5 是米袋……（图序=参考图上传顺序）
- 工具：MiniMax H3 参考生视频（MiniMaxH3ReferenceToVideo），480×864，24fps，自带声音
- 落在：`clips_ref2v\E01-0x.mp4`

## 第 7 步：拼接成片
- `assemble.py` 把 8 条 clips_ref2v 顺次拼 → `out\final_v6.mp4`

## 每张图从哪来、到哪去（总表）
| 图 | 谁生成 | 输入来自 | 输出位置 | 被谁用 |
|---|---|---|---|---|
| 定妆图 ×7 | krea2 文生图 | cast.persona.appearance / image.sheet | `charrefs\sheetNN.png` | 四宫格图2、Ref2V |
| 场景图 ×12 | krea2 文生图 | art.scenes 的 prompt/anchors/lighting | `sceneviews\S0x_*.png` | 四宫格图1、Ref2V |
| 道具图 ×3 | krea2 文生图（白底） | art.props 的 prompt/anchors | `props\P0x_*.png` | Ref2V（四宫格仅文字描述） |
| 四宫格 ×8 | krea2 双图编辑 | 场景front + 角色定妆图 + 模板 + plan | `quads_ref\E01-0x.png` | 只给第5步推提示词 |
| 提示词 ×8 | LLM | 四宫格 plan + 原分镜 h3Prompt + 站位 | `prompts_v6.json` | Ref2V |
| 分镜视频 ×8 | H3 Ref2V | 定妆图+场景3视图+道具图+提示词 | `clips_ref2v\E01-0x.mp4` | 拼接成片 |
| 成片 | ffmpeg 拼接 | clips_ref2v | `out\final_v6.mp4` | 给用户看 |

## 已废弃
- `firstframes_v6\` 首帧（05 单图编辑出的 9:16 首帧）→ 彻底不用
- `quads\` 旧版四宫格（纯文生图，无参考图）→ 被 `quads_ref\` 替代
- `clips_v6\`、`h3_seg_run.py`（首帧 I2V）→ 旧路径

## 代码对照
- `v6_run.py`：plan / scenes / prompts / assemble（stage 名）
- `v6_props.py`：道具图
- `v6_quad_ref.py`：参考图四宫格（api05_double）
- `h3_ref2v_run.py`：参考生视频（templates\h3_ref2v_api.json）
- `v6_auto.py`：看门狗，按顺序查产物，缺啥补啥、失败重试


## 场景一致性规则（同场景同图）
- 场景图按场景固定一份：`sceneviews\S01_{front,side,far}.png` … `S04_{front,side,far}.png`，全程只有这一份，不按分镜重出。
- 分镜 → 场景映射（取 storyboard 的 `sceneIndex`）：
  - S01 待规划区街道·黄昏：E01-01、E01-02
  - S02 危楼水泥楼梯间：E01-03
  - S03 五楼门口平台：E01-04、E01-05、E01-06
  - S04 危楼楼下空地·凌晨：E01-07、E01-08
- 代码里 `v6_quad_ref.py` 和 `h3_ref2v_run.py` 都用同一个 `SCENE_VIEW = {E01-S1: S01, …}`：
  - 四宫格 图1 = `sceneviews\<S>_front.png`
  - Ref2V 参考图 = `sceneviews\<S>_front.png` + `_side.png` + `_far.png`
  → 同场景的不同分镜引用的就是同一批文件，环境必然一致。
