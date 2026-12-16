# CLAUDE.md — 视频流水线项目须知

> 这个仓库是「一个 video.json / shots.json 生成整支视频」的自动化流水线。
> 你在本目录下工作时，先读这份文件，再读对应 skill。

## ⚠️ 如果用户让你「部署/安装/调试环境」

**严格按 `deploy/CLAUDE_DEPLOY_RUNBOOK.md` 执行**，从 STEP 1 开始，不许跳步。
- 每步输出 `STEP n: OK|FAIL` 并追加到 `.install_state`
- 禁止 sudo / apt / rm -rf / curl|bash
- 会话中断先读 `.install_state` 续跑
- 未知错误：收集证据 → 给 2 个方案 → 停下等用户选


## 环境

- 代码根：本目录（`AUTOVIDEO_ROOT`，Linux 通常是 `/opt/autovideo`）
- Python：优先 `.venv/bin/python`，否则 `python3`
- 产物：`/data/projects/<pipeline>/<项目>/<epXX>/`（可用 `AV_DATA` 覆盖）
- 模型：`/models`（`AV_MODELS`）
- 外部服务：
  - ComfyUI `http://127.0.0.1:8188`（出图 / i2v / 超分）
  - vLLM `http://127.0.0.1:8000/v1`（写剧本，OpenAI 兼容）
- 环境变量集中在 `.env`（模板 `deploy/env.example`）
- DSW 独立安装流程与全参数记录：`DSW/README.md`、`DSW/MODELS.md`（33 模型/76.6 GiB）、`DSW/PIPELINE_AND_PARAMS.md`；模型机器清单 `deploy/models.manifest`；一键 `bash deploy/install_cloud_all.sh`
- 2026-12-16 DSW 侧修复任务：`DSW/CLAUDE_TASK_2026-12-16_3d-edit-fix.md`（3D 灰模光斑/悬空几何/拼接帧率/口型音频补长）
- 2026-12-16 导演化分镜/流水线全景：`docs/guides/pipeline-mental-model.md`、`DSW/CLAUDE_TASK_2026-12-16_director-layer.md`；命令 `pro_script.py <ep> --compile --strict --director-llm`、`blockout_gen.py <ep> --force`
- 短视频/短剧唯一流程：**P6 `jimeng_pro`**（`app/tools/short_drama.py`，默认即 P6，旧 `shots.json` 会直接报错）；旧 P4/P5 独立入口已删除，不要回退。

## 四条流水线（对应 skill）

| skill | 用途 | 入口 |
|---|---|---|
| `video-intro` | 介绍/汇报/PPT 风格 | `tools/make_video.py` |
| `video-science` | 科普/原理/图解 | `tools/make_video.py` |
| `video-novel` | 小说推文/连载 | `tools/make_video.py` |
| `video-shortdrama` | 短视频/短剧唯一流程（P6 `jimeng_pro`，9:16 音频先行） | `app/tools/short_drama.py` |

Skill 位于 `~/.claude/skills/<name>/SKILL.md`。

## 常用命令

```bash
# 短视频/短剧唯一流程：P6 jimeng_pro（音频先行→竖屏出图/i2v/口型→卡点剪辑+归档→专项 QC）
# 详见 docs/pipelines/P6-jimeng-pro.md；改造记录 docs/guides/pro-short-video-pipeline.md
# 旧 P4/P5 流程（shots.json / series.json）已删除，不要再调用
python app/tools/pro_template.py init /data/projects/shortdrama/<剧>/ep01_pilot --template gufeng_zhaidou --episode 1 --title <片名>
python app/tools/pro_script.py <ep_dir> --compile --strict
python app/tools/pro_audio.py <ep_dir>/storyboard.json
python app/tools/make_keyframes.py <ep_dir>/storyboard.json --only 1   # 先试 hero shot
python app/tools/short_drama.py <ep_dir>/storyboard.json --stage all  # 确认后才一条龙（默认即 jimeng_pro）
python app/tools/short_drama.py <ep_dir>/storyboard.json --from edit  # 断点续跑
python app/tools/pro_qc.py <ep_dir>/storyboard.json --strict

# 其它流水线
python tools/make_video.py /data/projects/science/<项目>/video.json

# 成本记账 + 跑完关机
./deploy/run_episode.sh <ep_dir>/storyboard.json --mode jimeng_pro --rate 2.0 --shutdown
```

## 硬性规则（必须遵守）

1. **先确认再量产**：剧本/分镜/音色/角色必须经用户确认，才可批量 TTS 和出图。
2. **先试一镜**：出图只先做 1 个 hero shot，用户点头再全量。
3. **字幕一行一句**，超过 16 字按标点切分（用户明确要求）。
4. **视频不外发**：只给本地路径，不通过聊天工具发送文件。
5. **顺手清理**：ComfyUI / TTS / vLLM 用完要停，别留进程吃显存。
6. **别删用户文件**：删除前必须确认。
7. **8G 显存才需要每镜重启 ComfyUI**；24G+ 可以 `--all` 连跑。
8. **短视频唯一流程 = P6 `jimeng_pro`**：`app/tools/short_drama.py` 默认且只运行 P6；旧 P4/P5 独立模式、`shots.json`/`series.json` 输入、旧 `video-shortdrama` skill 与旧文档流程均已删除，禁止重新引入或混用；共享底层工具仅供 P6/其它流水线内部使用。流程：`script`（`pro_script.py --compile --strict`，台词 ≤15 字/句、旁白 ≤20%、转场合法、6–12 镜）→ `audio`（`pro_audio.py`：TTS → 0.25s 卡点重定时 → `--from-audio` 反向分镜 → 古风 SFX/BGM/环境闪避混音 -14 LUFS）→ `plates`（竖屏 608×1080 A/B/OTS 裁切）→ `stills`（720×1280 关键帧）→ `i2v`（720×1280）→ `dc` → `lipsync`（画外音/内心独白跳过）→ `edit`（9:16 1080×1920@25、`retro_film_dark`、转场、ASS Default 底部/Inner 侧边小字无底框、单行≤16 字、归档 `out/archive/NN_<名>.mp4`+`index.json`、`edit_report.json`）→ `qc`（`pro_qc.py` 16 项专项，`--strict` FAIL 退出码 1）。模板：`pro_template.py init/batch`（内置 `gufeng_zhaidou` 仅演示，正式量产前必须替换并逐集确认剧本/音色/角色；`batch` 扩 10 集前必须样片验收经用户确认）。成片只给本地路径。
9. **旧短剧/cinema-v2 流程已归档停用**：旧 `screenplay.json` cinema-v2、P4 横屏、P5 独立入口不得再用于短视频；保留的历史试片/旧项目文件（如 `data/projects/shortdrama/第九特区/ep01_cinema/out/final.mp4`）未经用户确认不得覆盖或重做。
10. **口型只用混合嘴部蒙版、成片不加装饰**：不得整脸粘贴，交付前抽检嘴角、胡须、鼻底；P6 成片为纯画面 + ASS 无底框字幕，不挂 HUD/角标/不闪白，响度 -14 LUFS。

## 排查顺序

1. `python deploy/check_env.py`（环境）
2. `curl 127.0.0.1:8188/system_stats`（ComfyUI）
3. 看 `out/` 和 `_tmp/` 里的中间产物
4. 日志：`/data/projects/_logs/*.log`

- 流水线全景（新人必读，技术为什么这么选 + 踩坑手册）：`docs/guides/pipeline-mental-model.md`
- 声音设计（音效同步 + IndexTTS 情绪配音）：`docs/guides/audio-sound-design.md`

- [DSW 同步规范](DSW/LOCAL_SYNC.md)：本地 app/tools 为唯一主干；DSW 独有工具在 DSW/tools。
