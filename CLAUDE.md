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

## 四条流水线（对应 skill）

| skill | 用途 | 入口 |
|---|---|---|
| `video-intro` | 介绍/汇报/PPT 风格 | `tools/make_video.py` |
| `video-science` | 科普/原理/图解 | `tools/make_video.py` |
| `video-novel` | 小说推文/连载 | `tools/make_video.py` |
| `video-shortdrama` | 短剧（全动态，i2v+口型） | `tools/short_drama.py` |

Skill 位于 `~/.claude/skills/<name>/SKILL.md`。

## 常用命令

```bash
# 短剧：一条龙（tts→静帧→i2v→口型→磨皮→超分→渲染→音效→QC）
python tools/short_drama.py /data/projects/shortdrama/<剧>/ep01/shots.json --stage all

# 分阶段跑（省钱：先出图确认，再生成视频）
python tools/short_drama.py <shots.json> --stage stills --only 1,3
python tools/short_drama.py <shots.json> --stage i2v --only 1,3
python tools/short_drama.py <shots.json> --stage lipsync

# 其它流水线
python tools/make_video.py /data/projects/science/<项目>/video.json

# 成本记账 + 跑完关机
./deploy/run_episode.sh <shots.json> --rate 2.0 --shutdown
```

## 硬性规则（必须遵守）

1. **先确认再量产**：剧本/分镜/音色/角色必须经用户确认，才可批量 TTS 和出图。
2. **先试一镜**：出图只先做 1 个 hero shot，用户点头再全量。
3. **字幕一行一句**，超过 16 字按标点切分（用户明确要求）。
4. **视频不外发**：只给本地路径，不通过聊天工具发送文件。
5. **顺手清理**：ComfyUI / TTS / vLLM 用完要停，别留进程吃显存。
6. **别删用户文件**：删除前必须确认。
7. **8G 显存才需要每镜重启 ComfyUI**；24G+ 可以 `--all` 连跑。

## 排查顺序

1. `python deploy/check_env.py`（环境）
2. `curl 127.0.0.1:8188/system_stats`（ComfyUI）
3. 看 `out/` 和 `_tmp/` 里的中间产物
4. 日志：`/data/projects/_logs/*.log`
