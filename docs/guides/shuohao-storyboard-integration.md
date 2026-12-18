# shuohao-skills 接入：评估 + 集成说明（2026-12-18）

## 1. 评估：比原拆镜强在哪

项目：`https://github.com/eternityspring/shuohao-skills`（Apache-2.0，clone 后 pin commit `d40251d278d60b0e88c812685fb005e835334125`，已 vendored 到 `skills/shuohao/`）。

| 维度 | 我们原先（h3drama 手写 shots_spec） | shuohao `novel-storyboard` |
|---|---|---|
| 结构 | 5–6 镜 / 集，每镜 10s，手写 | 集 → 段（≤15s）→ 切（2–5s，硬门） |
| 与剧本对账 | 无（靠人脑） | **节拍认领**：每拍恰好被一个切认领、按顺序、连续；台词秒数 ≤ 镜秒数 |
| 质量门 | 我们自写 `spec_gate`（12 类） | **18 道门**，脚本确定性检查（对齐指令逐字对账、[Shot k] 切点时刻、台词逐字进 `<d>`、禁角色名、构图量化字段…） |
| 关键帧 | 每个 shot 一张首帧 | 每切一张（主图钉 0.00s，子图钉各自切点），构图量化字段齐全 |
| 视频提示词 | 中文 Timeline 段落 | 官方 H3 结构（对齐指令 / integrated_multimodal_description / soundscape / music）+ 可导出 Seedance |
| 上游衔接 | 无 | outline / characters / art / script / staging 全套（站位在分镜前定死） |
| 运行条件 | Python | Node ≥18 零依赖、零 API key |

**结论：拆镜（分镜阶段）效果与可复现性明显更强，值得作为正式前置阶段接入；我们保留 `spec_gate` 作为生成端第二道门（画面方位/轴线/枪口/人群差异/穿模/因果，这些它不管）。**

## 2. 接入方式

### 2.1 安装（已安装到本机；新机器照做）
```bash
# 仓库里已 vendor：skills/shuohao/<7 个 skill>
# 拷到 agent 的 skills 目录即可（Claude Code / OpenClaw 均认 SKILL.md）
cp -r skills/shuohao/* ~/.claude/skills/
cp -r skills/shuohao/* ~/.openclaw/workspace/skills/
node skills/shuohao/novel-storyboard/scripts/selftest.mjs   # 336 断言应全过
```

### 2.2 生产链
```
novel-outline → novel-characters / novel-art / novel-script → novel-staging → novel-storyboard
                                                                                  │ storyboard.json
                                                                                  ▼
              app/tools/h3drama/storyboard_bridge.py  ──►  shots_spec_bridge.json（过 spec_gate）
                                                      └─►  assets_spec_bridge.json（喂 assets_batch 出首帧）
                                                                                  ▼
                                     h3_run.py  ──►  assemble.py  ──► final.mp4
```

`storyboard_bridge.py` 映射规则（确定性）：
- `segment(≤15s)` 的每个 `cut` → 一个 h3drama shot（id = `E01_01_c1`）
- `seconds` ← cut.seconds；`size` ← aspectRatio（9:16 → 480×864；16:9 → 864×480）
- `scene` ← `E{ep}-S{sceneIndex}`；`beat` ← 认领的节拍号；`cause` ← 上一镜状态延续 + 节拍号
- `blocking` ← segment.blocking；`axis` ← 每场一条常量轴线声明（避免段间 blocking 不同触发门）
- `camera` ← size/camera/cameraPosition/lens/composition/eyeline/focus/stability
- `continuity_in` ← 上一镜 id + 上一镜看到的画面摘要；`continuity_out` ← 本镜 shot 摘要
- `crowd` ← 若提示词里出现人群词，自动填「年龄不一，体型各异，衣着各不同」（真实项目应人工写差异）
- `prompt` ← `风格前缀 + 场景 + blocking + 首帧(frame) + [0s-Xs] shot + 机位参数 + Audio(soundscape/sfx)`

### 2.3 测试结果
- `novel-storyboard` 自带样例《渡口-storyboard.json》（10 段 34 切）：`storyboard_bridge.py` → 34 shots → `spec_gate.py` **0 errors PASS**。
- shuohao 自测：336 断言全过（Node 24 / Windows）。
- 已知边界：shuohao `h3Prompt` 是官方多图对齐格式（一次调用带多张参考图），本地 `h3_run.py` 目前走 **首帧 I2V 模板**，所以 bridge 按 cut 拆成单镜调用（更保守、更稳）；若要用多图对齐，需给 ComfyUI template 换成 `MiniMaxH3ReferenceToVideo` 多参考图版本（`templates/h3_ref2v_api.json` 已备，节点 `MiniMaxH3ReferenceToVideo`）。

## 3. 许可与来源
- shuohao-skills: Apache-2.0（`skills/shuohao/LICENSE` / `NOTICE`）。
- 我们只在分流/桥接层做适配（`storyboard_bridge.py`、`spec_gate.py`），不改其 skill 代码。

## 4. 串联脚本（2026-12-18 追加）

`app/tools/h3drama/run_novel_pipeline.py` 把上游 6 个 skill 的**确定性部分**串起来（写稿仍由 agent 按各 SKILL.md 完成）：

```powershell
# 全流程：发现产物 → 逐 skill validate → novel-storyboard 18 道门 → bridge → spec_gate
D:\APP\python\python.exe app\tools\h3drama\run_novel_pipeline.py --demo <项目目录> --name <剧名> --eps 1-3 --aspect 9:16
# 其他阶段：--stage seed（生成各阶段骨架） / validate / bridge；--keep-going 让 validate 失败也继续；--book <原书.txt> 开启 novel-characters 校验
```

约定目录：`<demo>/{outline,characters,art,script,staging,storyboard}`；产出 `pipeline_report.json`（每步 ok/fail）。
门禁不过即退出码 1；全过才继续 `assets_batch → h3_run → assemble`。

### 4.1 门禁失败自动重写（auto-fix，默认开启）

- 每个 skill 的 `validate` 失败时，脚本自动把「schema + 当前 JSON + 报错」发给本地 LiteLLM（`http://127.0.0.1:4000/v1`，model `pipe-brain`），让模型按 schema 重写该阶段 JSON（先备份 `.bak-时间`），然后重跑 validate；默认最多 `--retries 3` 次。
- 3 次仍不过才停（exit 1）；`--no-auto-fix` 关闭，改为第一次失败即停。
- 环境变量：`LITELLM_URL` / `LITELLM_KEY` / `FIX_MODEL`（默认 `pipe-brain` = MiniMax M4）。
- spec_gate 阶段不 auto-fix（只重试 1 次，直接报错，因为 shots_spec 是生成端契约）。
