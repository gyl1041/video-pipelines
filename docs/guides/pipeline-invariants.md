# 短剧/视频流水线不变量台账（Pipeline Invariants）

> 规则：每条都是**已踩过坑并修好的能力**。后续任何新方案只允许叠加；违反任一条 = 拒出片。
> 每次出片必须跑 `regression_gate`，逐条检查 manifest；`--skip` 仅用于调试，样片也不许 skip。
> 删除/替换任一能力需用户书面批准，并在本文件记录日期与理由。

## 唯一代码源
- INV-00 唯一主干 = `C:\Users\Lenovo\github\video-pipelines`（app/tools）。`E:\AI\pipelines\autovideo\tools` 不得长期分叉；同名文件哈希不一致即告警。
- INV-00b 全链单一入口（orchestrator），阶段固定：screenplay → director → blockout → plate/keyframe → i2v(FLF) → lipsync → audio(TTS+design) → edit → qc → archive。每阶段输出 proof 文件到 `<ep>/out/proof/`，缺 proof 不进下一阶段。

## 画面/空间
- INV-01 3D 灰模：同场一份 blockout.json（primitives+sun+canopy+cameras）；全景/中景走 depth ControlNet（cn_strength≈0.45），特写走 FaceID 直出不上 depth。
- INV-02 blockout 必须 `check_floating()` 通过，出现「悬空几何」禁止出图。
- INV-03 同场光线/时辰/色温/主光方向锁死；同场镜头 prompt 不得各自写不同天气/光向。
- INV-04 gobo 光斑叠加：先 `format=gbrp` 再 blend，最后 `format=yuv420p`（yuv 下 blend 会变青绿）。
- INV-05 高光 roll-off：调色链首 `curves=all='0/0 0.8/0.78 1/0.96'`；gobo gblur=6, lut 190+62/255, opacity 0.32。
- INV-06 写实底模 + male/masculine 约束 + mainland Han Chinese；neg 日系/高颧骨/小眼/长脸。
- INV-07 场景 plate：同场共用一张空景 plate 裁切（cinema_stills/cinema_prep），防串场道具。
- INV-08 人物/角色资产：每角色 refs 正/侧/三视图，FaceID 锁脸；i2v 不得重新编脸。

## 镜头/剪辑
- INV-10 所有镜头必须是视频；**禁止静态图入片**（唯一例外：黑底转场字幕卡）。长镜超过 i2v 上限就拆机位或分段续接。
- INV-11 25fps 全链（Wan/frames_for 向上取整 4n+1）；成片重复帧=0（QC 硬检）。
- INV-12 口型片段长度校验：输出 < 台词×0.88 自动重试≤3；lipsync 前 wav 用 `apad -t <整镜时长>` 补长。
- INV-13 不允许 tpad 冻结末帧补时；非口型镜慢放 ≤1.15x，补帧用 `minterpolate=blend`。
- INV-14 镜头时长由「节拍」决定（进入/停留/动作/台词/余韵），不得等于 TTS 时长+0.5s；台词可跨镜（J/L cut）。
- INV-15 每场至少 1 建立镜 + 1 反应镜 + 1 细节特写；对白正反打保持轴线；每场至少 1 个运动镜头。
- INV-16 亮度：相邻镜 YAVG 差 ≤ 阈值（默认 8）；片内 YAVG 波动 ≤ 5；超限即匹配/平滑。

## 声音
- INV-20 环境床（wind/drone/room/hum）必须可闻：人声间隙 RMS 落目标区间（-36~-24 dBFS 级别），并按场景定制；不达标拒出片。
- INV-21 声音设计 sfx_plan 全量执行：每个事件有落盘记录（时间/类型/增益）。
- INV-22 禁止旁白解说；只允许角色对白 + 角色内心话（字幕左侧小字/可极轻气声）；时间地点大跳用黑底转场字幕卡。
- INV-23 配音：逐句情绪向量/语速/停顿标注；台词口语化；句间留呼吸 0.3-0.5s；多角色音色按角色设计。

## 交付/QC
- INV-30 字幕单行/条，超 16 字按标点切；libass FontSize 18/ MarginV 40（或项目设定 68/190 对应 1080p 竖屏），不得溢出。
- INV-31 QC 必过项：静图镜=0、重复帧=0、亮度跳变、环境床 RMS、口型帧数、悬空几何、无旁白、同场光源一致、无串场道具、语速/时长节拍。
- INV-32 资源纪律：一趟流水线结束杀 TTS/SD/ComfyUI；IndexTTS-2.5(:16861) 与 ComfyUI 不同时驻留 8G。
- INV-33 成片写到新文件再 replace（防锁文件）；归档与版本保留（v1/v2、作废、补拍单镜）。

## 变更日志
- 2026-12-16 建档（用户要求：已修问题不得在新视频复现；样例也走完整链）。
- 2026-12-16 门禁落地：E:\\AI\\pipelines\\autovideo\\tools\\regression_gate.py（14 项体检，输出 out/regression_report.md/.json，FAIL 退出码 1）；pro_local.py --stage all 末段自动跑 gate。GitHub 7502aef。ep01 实测抓出 5 项 FAIL：静图 s01/s06、旁白 3 条、亮度跳变 5 处、片内亮度波动 6 镜、时长=TTS+0.5 9/10。


## 2026-12-16 第二批（用户 8 条反馈 → 已固化）
- INV-08 换场景必须有桥接（动作连接镜/声音先行/转场卡），禁止硬切；字幕卡仅用于纯时间跳，每集≤2 次。
- INV-16c 跨场景相邻镜亮度差≤18（+第二遍拉平逻辑）；片内 deflicker size=20 am。
- INV-24 同场连续对话：上一镜说完到下一镜开口 ≤0.45s（stage_tts 自动 _tighten_dialogue；可用 beat_hold 保留停顿）。
- INV-25 对话镜 i2v 稳定性：prompt 追加「原地/头肩稳定/视线不离对方/不新增物体/背景不变」+ 负向 sway/look around/body morphing。
- INV-26 内心话 lipsync=false + 音效（降调 0.93x、低通 6k、轻混响、volume 0.85）。
- INV-27 禁止 minterpolate=blend（改 mci）；zoompan settle 禁止 sin 往返（改单调缓推）—— 消除循环/倒放感。
- INV-28 动作必须服务台词（同镜动作与台词内容一致，禁止东张西望）；导演层先做场次叙事设计（show/line/inner/card 四类节拍）见 docs/guides/director-story-design.md。
- INV-29 场景空间一致性：同场必须 plate/blockout；禁止 i2v 自由生成新物体/肢体穿插（本地能力外→靠 prompt 约束 + 镜头语言规避）。
- 门禁新增 4 项：INV-16c / INV-24 / INV-26 / INV-08；ep01 旧成片在新门禁下 FAIL 3 项，说明能拦住。


## INV-24b 沉默/空白必须服务于剧情（2026-12-16 补充）
- 对话空白不是错误；**技术性空白**（拼接/每句一镜留 pad 造成的中断）才是错误。
- 剧情需要的停顿（夜间潜伏、对峙沉默、反应、环境展示）→ 在 shot 上标 `beat_hold: true` + `story_gap: "原因"`；此时 INV-24 不收紧、_tighten_dialogue 也不压时长。
- 无台词镜必须有「动作 + 环境/事件声」，不是空镜摆拍，也必须有剧作目的（交代/压迫/转场）。
- 判断标准：这段空白/沉默在剧本里说不说得通？说不通就是技术缺陷。


## 导演复检门（director_review.py，2026-12-16 固化）
流水线顺序：`blockout → review → tts → stills → i2v → lipsync → edit → qc → gate`；review FAIL 不进下一步。
检查项：
- DR-01 场景圣经完整（location/time/weather/光线/陈设/声音）
- DR-02 镜头时间/天气与场景一致
- DR-03 每镜导演字段完整（environment / layers 三层 / action / expression / camera / dynamic_elements / sound）
- DR-04 对话镜有明确动作/微动作（动作服务台词）
- DR-05 无旁白
- DR-06 换场景必须有桥接镜/转场卡
- DR-07 内心话 lipsync=false
- DR-08 镜头语言：每场景别≥2 种、每场≥1 个运动镜头、不连续 3 镜同景别
- DR-09 时长有长短节奏（同场不得全部等长）
- DR-10 每镜有提示词；DR-10b 同场时间/光线词不冲突
- DR-11 3D 灰模：有 primitives、无悬空、非卡片镜有 depth 图（缺 blockout 标 warn）


## 多场景 3D 灰模（2026-12-16 固化）
- 灰模按**场景**存：`<proj>/blockout/<scene>.json`（每个场景一份：primitives + canopy + sun + cameras{sid:...}）。
- `stage_blockout` 自动按 shot.scene 分组跑对应场景的灰模；**回到出现过的场景 = 复用同一份 <scene>.json**，空间/光照/陈设完全一致（不是重算）。
- 兼容旧单文件 `<proj>/blockout.json`（只适合单场景）；多场景缺某场灰模 → 复检 DR-11 FAIL。
- 同一场景多次出现仍共用同一灰模文件，不能每个镜头单开。
