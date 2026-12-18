# P8 · h3drama v6 流水线（写实漫剧·专业流程版）— 流程说明（待审核）

项目目录：`E:\AI\projects\h3drama\jiuqu-tequ\ep01_novel\`
代码：`E:\AI\pipelines\h3drama\`
GPU：D:\ComfyUI (:8000) ｜ LLM：LiteLLM (:4000, pipe-brain=MiniMax M4, 失败轮换 pipe-fast/mm-m4/mm-deepseek)

## 0. 上游文本层（shuohao 7 个 skill，`run_novel_pipeline.py` 跑出来的）
| 文件 | 内容 | 来源 |
|---|---|---|
| `characters\book.txt` | 小说片段 | 用户给的小说 |
| `outline\第九特区-outline.json` | 分集大纲、角色 id/名字 | novel-outline skill |
| `characters\第九特区-cast.json` | 每角色 `persona.appearance`（外貌描述）+ `image.prompt/sheet`（定妆图提示词）+ voice | novel-characters skill |
| `art\第九特区-art.json` | 场景 S01–S04：`anchors`(空间锚点)、`lighting[].prompt`、`image.prompt`；道具 P01–P03：`anchors`、`image.prompt/sheet` | novel-art skill |
| `script\第九特区-script.json` | 场次、台词 | novel-script skill |
| `staging\staging.json` | 每场开场站位 blocking | novel-staging skill |
| `storyboard\第九特区-storyboard.json` | 8 段(segments)；每段 cuts（beats/seconds/size/camera/characters/props/frame/shot/lens/composition/eyeline/sfx）+ `h3Prompt` + `blocking` + `soundscape` | novel-storyboard skill |

## 1. plan — 每段 → 四宫格 4 格钉点
- 脚本：`v6_run.py stage_plan`
- 输入：storyboard 每段的 cuts（景别/时长/机位/人物/`shot`/`frame`/机位/构图/视线）+ `blocking`；人物名字映射
- 处理：LLM 输出 4 句可见画面描述（起幅/推进/峰值/落幅）
- 输出：`quads\quads_plan.json`（8 段）；E01-02 在 `v6_assets.OVERRIDE` 里还有手工精修版

## 2. scenes — 场景多角度空镜（12 张）
- 脚本：`v6_assets.scene_views`（krea2 双采文生图 768×432→1536×864，约 65s/张）
- 输入：art.json 每个场景 `image.prompt` + `anchors` + `lighting.prompt` + 写实风格串 + 「绝对无人物/招牌无文字」
- 输出：`sceneviews\S0x_front.png / S0x_side.png / S0x_far.png`
- 用途：目前 **只有 `_front` 进了 Ref2V 参考图**；side/far 未接线

## 3. quads — 四宫格分镜图（8 张，16:9 1536×864）
- 脚本：`v6_assets.quad`（krea2 双采文生图，约 75s/张）
- 输入：`##四宫格通用母模板.txt` 的结构（2×2、P01→P04、细黑线、格序）+ 场景名/anchors + cast `persona.appearance`（每角色前 120 字）+ `quads_plan.json` 四格文案 + 写实风格串 + 黄昏光色
- 输出：`quads\E01-0x.png`
- 用途：**只用于第 4 步推提示词**，不进成片、不做首帧、不管竖屏
- ⚠️ 现状偏差：四宫格是**纯文生图**，没有把 定妆图/场景图 当参考图喂进去（你说的「使用定妆图、场景图、小说剧本」还没做到）；图中还会冒出 P01–P04 标签字

## 4. prompts — 四宫格 + 剧情 → H3 图生视频提示词
- 脚本：`v6_run.py stage_prompts`
- 输入：`quads_plan` 四格文案 + storyboard 原 `h3Prompt`（含台词/音效/时间点）+ `blocking` + 写实风格（禁止出现国漫/2D/二次元字样）
- 输出：`prompts_v6.json`：每段 `h3_prompt`（参考图对齐行 + `整体视听描述：` [镜头 k] 时间点 + `<d>[Chinese] 台词</d>` + 整体音景 + 非叙事配乐：无）与 `first_frame_prompt`（9:16 首帧描述）

## 5. spec（仅旧 I2V 路径用）
- `v6_run.py stage_spec` → `segments\v6_segments_spec.json`（id/seconds/size/seed/first/prompt）

## 6. firstframes（保留作备份，当前不进成片）
- 脚本：`v6_run.py stage_firstframes`；模板 `E:\AI\scratch\api05_single.json`（Krea2 05 单图编辑 + identity_edit v1.2 LoRA，768×1376，约 95s/张）
- 输入：图1 = `charrefs\sheetNN.png`（该段主角色定妆图）+ `first_frame_prompt` + 「画面只允许一个该角色」+ 去文字约束；其他角色给文字外貌
- 输出：`firstframes_v6\E01-0x.png`（8 张）

## 7. video — 参考生视频 Ref2V（当前主路径）
- 脚本：`h3_ref2v_run.py`；模板 `templates\h3_ref2v_api.json`（`MiniMaxH3ReferenceToVideo`；UNET `minimax_h3_fl2va_pruned_int8_convrot` + turbo lora v4 step600 ×0.7；CLIP qwen3vl_32b；8 step / euler；480×864；24fps；原生音频）
- 输入（每段）：
  - 参考图 = 该段出场角色定妆图 `charrefs\sheetNN.png`（≤3 张，来自 cast.image.sheet × krea2 双采）+ `sceneviews\S0x_front.png`
  - 提示词 = 「参考图说明头（图1 为 X 定妆图… 图N 为场景参考图…）」+ `prompts_v6[sid].h3_prompt` 正文
  - 时长 = 该段 cuts seconds 之和 → `length_for()`
- 输出：`clips_ref2v\E01-0x.mp4`（实测 5.17s 段 275s/条）
- 说明：**不使用首帧图**；首帧 I2V 是旧路径（`h3_seg_run.py` + `h3_i2v_api.json`），已弃用

## 8. assemble
- `assemble.py`：concat `clips_ref2v\*.mp4` → `out\final_v6.mp4`（libx264 crf18, 24fps, aac）

## 9. props（道具资产图，新增，尚未接线）
- 脚本：`v6_props.py`（krea2 双采文生图）
- 输入：art.json 道具 P01 帆布袋 / P02 米袋 / P03 左轮手枪 的 `image.prompt` + `anchors` + 纯白底/无人无手/无文字约束
- 输出：`props\P0x_<名>.png`
- 状态：未接进 Ref2V / 05 编辑

## 资产图来源一览
| 图 | 生成方式 | 来源数据 |
|---|---|---|
| charrefs\sheet01-07.png | krea2 双采（v5 时生成，写实） | cast.image.sheet + STYLE |
| sceneviews\S0x_*.png | krea2 双采（v6） | art.scenes[].image.prompt/anchors/lighting |
| quads\E01-0x.png | krea2 双采（v6） | 四宫格母模板 + quads_plan + cast.appearance + art.anchors |
| firstframes_v6\E01-0x.png | 05 单图编辑（v6） | charrefs sheet + first_frame_prompt |
| props\P0x_*.png | krea2 双采（v6） | art.props[].image.prompt/anchors |
| clips_ref2v\E01-0x.mp4 | Ref2V（v6） | sheet + sceneviews front + prompts_v6 |

## 待你审核确认的 4 个点
1. 四宫格要不要真的喂 定妆图+场景图 做参考图（目前纯文生图）；若要 → 改 05 多图编辑或「定妆图+场景图拼图当图1」
2. 场景图 side/far 要不要也进 Ref2V（现在只用 front）
3. 道具图怎么用：进 Ref2V 参考（每段带相关道具的图）还是只作资产备案
4. 首帧 firstframes_v6 是否彻底废弃（现在留作备份）
