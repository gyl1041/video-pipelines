# 文档索引

| 文件 | 内容 |
|---|---|
| [models/MODELS.md](models/MODELS.md) | 模型总账：底模 / LoRA / FaceID / FaceDetailer / i2v / ESRGAN / MuseTalk / TTS 全部参数 |
| [pipelines/P0-whiteboard.md](pipelines/P0-whiteboard.md) | 白板手绘流水线 |
| [pipelines/P1-intro.md](pipelines/P1-intro.md) | 内容介绍（动态 PPT） |
| [pipelines/P2-science.md](pipelines/P2-science.md) | 科普（SD 出图 + 叠加） |
| [pipelines/P3-novel.md](pipelines/P3-novel.md) | 小说推文（角色一致性） |
| [pipelines/P5-drama-anime-local.md](pipelines/P5-drama-anime-local.md) | 历史参考：P5 本地 8G 动漫短剧（独立入口已停用，工具供 P6 共享） |
| [pipelines/P6-jimeng-pro.md](pipelines/P6-jimeng-pro.md) | **唯一短视频流程**：P6 专业竖屏短视频（音频先行 + 9:16 + 卡点剪辑 + 古风电影调色/字幕/混音 + 归档 + pro_qc + 模板批量） |
| [guides/storyboard-bible.md](guides/storyboard-bible.md) | 分镜设定书五节结构（人物资产/场景光线/站位连续性/分镜台词/声音剪辑） |
| [guides/camera-and-consistency.md](guides/camera-and-consistency.md) | 运镜 39 条分级库 + 人物/背景一致性 |
| [guides/prompt-techniques.md](guides/prompt-techniques.md) | 提示词公式（图片 vs 视频差异） |
| [guides/adaptation.md](guides/adaptation.md) | 二次加工规范：拆 beat、删/并/加、台词压缩、节奏曲线、特写配额、adapt_check 自检 |
| [guides/sfx-and-audio.md](guides/sfx-and-audio.md) | 环境音/拟音/BGM：sfx.json 结构、程序化音效库、自动计划、混音参数 |
| [guides/prompt-builder.md](guides/prompt-builder.md) | 提示词生成器用法（模板热更新 + 反馈学习） |
| [guides/drama-anime-upgrade.md](guides/drama-anime-upgrade.md) | **P5 动漫短剧升级方案**：角色 LoRA / 广角场景裁切多机位 / Wan2.2 A14B / 对白口型 / 剪辑语法 / 量化 QC（含为什么这么改） |
| [guides/jimeng-ai-drama-canvas-study.md](guides/jimeng-ai-drama-canvas-study.md) | 即梦 AI 短剧画布拆解（参考图资产库 + [图片N] 锚定 + 结构化分镜 prompt + R01-R06 审批版本 + 多镜头段落 + 时间线）+ 附：音频驱动的反向创作法（P6 蓝本） |
| [guides/pro-short-video-pipeline.md](guides/pro-short-video-pipeline.md) | **P6 改造记录**：差距分析、阶段/工具映射、逐项改造内容、操作步骤、配置、验证结果与限制 |
| [../DSW/README.md](../DSW/README.md) | DSW 独立安装流程（一键部署 + 环境/模型/ComfyUI/.env/验收） |
| [../DSW/MODELS.md](../DSW/MODELS.md) | DSW 模型总清单（33 文件 / 76.6 GiB，路径/大小/来源/sha/改名/软链） |
| [../DSW/PIPELINE_AND_PARAMS.md](../DSW/PIPELINE_AND_PARAMS.md) | DSW 工具链与全参数记录（P6 改造 + P5/cinema-v2 + 各工具默认值/公式/阈值） |
| [AUDIT-2026-12-13.md](AUDIT-2026-12-13.md) | 五条流水线能力审计：提示词/口型/拼接/音效/同步/质量/加速逐项结论 |
| [pipelines.md](pipelines.md) | 四套流水线说明（旧版，保留） |
| [skills/](skills/) | Claude skill 文本 |
| [guides/novel-to-video-pipeline.md](guides/novel-to-video-pipeline.md) | **从小说到成片全流程复刻手册**（每阶段工具/开源/参数/门禁） |
| [pipelines/P7-h3drama.md](pipelines/P7-h3drama.md) | 国漫短剧 H3 本地线（krea2 + MiniMax H3 + spec_gate） |
| [guides/shuohao-storyboard-integration.md](guides/shuohao-storyboard-integration.md) | shuohao-skills 接入（18 道分镜门 + bridge） |
