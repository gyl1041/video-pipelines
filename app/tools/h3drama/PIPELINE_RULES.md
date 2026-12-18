# h3drama v6 PIPELINE RULES（已锁定，2026-12-18 22:30）

> 用户明确要求：以下为已拍板的解决方案，**固定执行，禁止跳过或自行修改**。
> 任何变更必须先经用户确认。审核文档：`E:\AI\docs\pipelines\P8-h3drama-v6-白话版.md`

## 流程（固定阶段顺序）
plan → scenes → props → quads_ref → prompts → video(Ref2V) → assemble

## R1 分工
- shuohao 只做文本层：大纲/角色/场景/道具/剧本/站位/分镜表 + 提示词/关键词 + 门禁。不出图。
- 出图=ComfyUI(krea2 双采文生图 / krea2 双图编辑 api05_double)；出视频=H3 参考生视频 Ref2V。

## R2 画风
- 全流程**写实电影感**（实拍电影剧照质感、末世废土冷灰调、黄昏暖橙余晖）。
- prompt 里禁止出现「国漫/2D/二次元/动漫」字样（shuohao h3Prompt 旧的"2D 国漫半写实"必须替换）。

## R3 场景图（必须出，且必须用）
- 每场景 3 张：`sceneviews\S0x_{front,side,far}.png`，无人、招牌无文字。
- **同场景同图**：分镜按 `sceneIndex` 映射到 S01–S04（E01-01/02→S01，E01-03→S02，E01-04/05/06→S03，E01-07/08→S04）。同一场景的所有分镜引用同一组文件，不重出。
- 用途：四宫格 图1 = 该场景 `_front`；Ref2V 参考图 = 该场景 `_front`+`_side`+`_far` 三张全挂。

## R4 道具资产图（必须出，且必须用）
- `props\P0x_<名>.png`：白底、无手、无人、可抠图（P01 帆布袋 / P02 米袋 / P03 左轮手枪）。
- 用途：四宫格参考板下排；Ref2V 参考图（该段 cuts.props 点名才挂）。

## R5 定妆图（必须出，且必须用）
- `charrefs\sheet01-07.png` 写实四视图（面部特写+正/侧/背）。
- 用途：四宫格参考板上排；Ref2V 参考图。

## R6 四宫格 = 一段分镜的 4 个关键帧（核心约束）
- 一个四宫格 = 一段分镜 = 一次图生视频（≤15s），**只用于推导提示词，不进成片，不管竖屏，不做首帧**。
- 必须用参考图生成：图1 = 该场景 front；图2 = 设定参考板（上排=出场角色定妆图横拼，下排=该段道具图）。
- 四格必须是 **4 个彼此独立的镜头**：
  - 景别明显变化：至少出现 远景/全景、特写、中景 三种；
  - 机位与人物朝向各不相同；用景别/机位变化体现运镜与情绪推进；
  - 站位合理且前后一致（按该段 blocking）；
  - 角色相貌服装全程固定（以定妆图为准）；场景统一（以场景图为准）；
  - **禁止**：两格构图雷同；一张画面从中间切开当两格；相邻格背景跨格延续；格内出现 P01–P04 编号/文字。
- 输出：`quads_ref\E01-0x.png`（16:9 2×2 细黑线）。
- 兜底（若 prompt 约束仍失败）：4 格分开生成（05 单图编辑，场景+定妆参考，各出 9:16）→ 代码拼 2×2 加黑线。

## R7 提示词
- LLM（LiteLLM :4000，pipe-brain=M4；max_tokens 4000–12000；M4 空 content+finish=length → 轮换 pipe-fast/mm-m4/mm-deepseek）。
- 输入：quads_plan 四格 + storyboard 原 h3Prompt（台词/音效/时间）+ blocking。
- 输出 `prompts_v6.json`：`h3_prompt`（时间轴镜头+`<d>[Chinese] 台词</d>`+整体音景+非叙事配乐：无）与 `first_frame_prompt`（已弃用，仅留存）。

## R8 视频 = MiniMaxH3 参考生视频（Ref2V）
- 模块：`MiniMaxH3ReferenceToVideo`（`templates\h3_ref2v_api.json`，ref_images 必须接线，480×864，24fps，自带音频）。
- 每段输入：出场角色定妆图(≤3) + 该场景 front/side/far + 该段道具图（约 5–7 张）+ prompts_v6 提示词（头部自动加参考图说明）。
- 输出：`clips_ref2v\E01-0x.mp4`。**不使用首帧图**。

## R9 首帧彻底废弃
- 不再生成 `firstframes_v6`，不再使用 `h3_seg_run.py` / `h3_i2v_api.json`（旧首帧 I2V 路径）。
- 旧 `quads\`（纯文生图版）作废，以 `quads_ref\` 为准。

## R10 不中断
- `v6_auto.py` 看门狗：按产物齐全度循环补齐（≤4 轮），单点 try/except 继续，ComfyUI :8000 挂自动重启，LLM 轮换模型。
- 任何阶段失败只重试该阶段，已出的 skip（断点续跑）。

## R11 交付
- 成片：`ep01_novel\out\final_v6.mp4`。只给本地路径，不飞书传文件；不发图。
