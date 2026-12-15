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
# 短剧：一条龙（tts→静帧→i2v→口型→磨皮→渲染→音效→QC）
# 默认 720p 预览：跳过超分，约 1 小时；交付时加 --final 走 RealESRGAN 1080p
# --final 的超分默认 torch 整帧引擎（2.0~2.6 秒/帧，19 镜约 1 小时），不用起 ComfyUI
python tools/short_drama.py /data/projects/shortdrama/<剧>/ep01/shots.json --stage all
python tools/short_drama.py /data/projects/shortdrama/<剧>/ep01/shots.json --stage all --final

# 分阶段跑（省钱：先出图确认，再生成视频）
python tools/short_drama.py <shots.json> --stage stills --only 1,3
python tools/short_drama.py <shots.json> --stage i2v --only 1,3
python tools/short_drama.py <shots.json> --stage lipsync

# P6 专业竖屏短视频（jimeng_pro：音频先行→竖屏出图/i2v/口型→卡点剪辑+归档→专项 QC）
# 详见 docs/guides/pro-short-video-pipeline.md；模板 init/batch 见 docs/pipelines/P6-jimeng-pro.md
python tools/pro_template.py init /data/projects/shortdrama/<剧>/ep01_pilot --template gufeng_zhaidou --episode 1 --title <片名>
python tools/pro_script.py <ep_dir> --compile --strict
python tools/pro_audio.py <ep_dir>/storyboard.json
python tools/short_drama.py <ep_dir>/storyboard.json --mode jimeng_pro --stage all   # 确认后才一条龙
python tools/short_drama.py <ep_dir>/storyboard.json --mode jimeng_pro --from edit   # 断点续跑
python tools/pro_qc.py <ep_dir>/storyboard.json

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
8. **动态完整性卡口**：叙事镜头一律 i2v，静帧只能是显式 `still:true` 的字幕卡/定格，全片静帧占比 ≤10%；`--stage all` 在 render 前自动跑 `tools/check_motion.py`，FAIL 不许渲染。详见 `~/.claude/skills/video-shortdrama/SKILL.md`。
9. **口型合成只用混合嘴部蒙版**：不得改回整脸粘贴，否则会出紫嘴/接缝；交付前抽检嘴角、胡须、鼻底。
10. **短剧成片默认纯画面硬切**（2026-12-15 按红果漫剧对照固化）：`series.json` 默认 `hud:false / flash:false / show_speaker:false`，字幕 40 号白字黑描边无底框、单行≤16 字；`overlap_ms=150 / gap_ms=180`；成片 -14 LUFS。不要在短剧里闪白/挂角标/字幕加底框。
11. **30fps 统一 + 角色身份卡口**：渲染前必须走 `normalize`（25fps 口型片段光流补帧到项目 fps）和 `castcheck`（`tools/check_cast.py` 对静帧/片段与 ref_images 做身份比对；双人镜缺人、空镜误入大脸直接 FAIL 拦截）。显式 `cast: []` 的空镜禁止套 FaceID（`sd_gen` 已修）。
12. **sfx 只按台词触发**：自动事件匹配不得用英文 `visual/i2v_prompt`（会导致每切点误加 door）；环境床低音量且随人声闪避，BGM pad 默认 -31dB 闪避；事件音宁缺勿滥。


13. **cinema-v2 电影化短剧流程（2026-12-15 固化）**：`screenplay.json` → `cinema_prep.py . --compile --strict`（同步首尾帧/运镜到 video.json）→ `cinema_stills.py`（每场一张空景 plate；FaceID 人像经 BiRefNet_lite 抠像按 bbox 贴回 plate 裁切，背景逐像素锁定）→ 全镜 FLF：未给 `end_crop` 时末帧=首帧（固定机位），给了 `end_crop` 推/拉镜且末帧复用首帧 `out/gens/` 人像生成图（身份/服装不漂移）；只有 `--plates-only --force` 才重出 plate → i2v → lipsync → face → normalize → motion → castcheck → scenecheck → render → sfx → qc。卡口：`check_scene_consistency.py` 关键帧 bgMAE + `--clips`（FLF 按首尾插值比低频背景）；`check_cast.py` 片段只对正脸/微侧脸比身份（低头/转头不误报，双人镜按人匹配）；`check_motion.py` 中位差与 p99 都低于阈值才算静帧（固定机位对白镜只有嘴动）。`make_video.py` 字幕写 ASS（PlayRes 1920x1080）再烧，不能把 SRT 直接喂 libass（会被放大 3.75 倍并上浮盖脸）；preview `--scale` 传完整浮点 `0.6666666666666666`（截成 0.666667 会报 height=720.00036 非整数）。ComfyUI 已打 BiRefNet_lite 架构补丁（`comfy/background_removal/birefnet.py` lite 参数 + `comfy/bg_removal_model.py` 检测）；`extra_model_paths.yaml` 含 `background_removal: background_removal`。试片在 `data/projects/shortdrama/第九特区/ep01_cinema/out/final.mp4`（720p 预览），未经用户确认不得全量重做 ep01/覆盖旧 ep01。
14. **P6 jimeng_pro 专业竖屏短剧（2026-12-15 固化）**：仅在 `--mode jimeng_pro` / `PIPELINE_MODE=jimeng_pro` 启用，不改默认 P4/P5；旧项目无 canvas 仍回落 1920×1080@25。流程：`script`（`pro_script.py --compile --strict`，台词 ≤15 字/句、旁白 ≤20%、转场合法、6–12 镜）→ `audio`（`pro_audio.py`：TTS → 0.25s 卡点重定时 → `--from-audio` 反向分镜 → 古风 SFX/BGM/环境闪避混音 -14 LUFS）→ `plates`（竖屏 608×1080 A/B/OTS 裁切）→ `stills`（720×1280 关键帧）→ `i2v`（720×1280）→ `dc` → `lipsync`（画外音/内心独白跳过）→ `edit`（9:16 1080×1920@25、`retro_film_dark`、转场、ASS Default 底部/Inner 侧边小字无底框、归档 `out/archive/NN_<名>.mp4`+`index.json`、`edit_report.json`）→ `qc`（`pro_qc.py` 16 项专项，FAIL 退出码 1）。模板：`pro_template.py init/batch`（内置 `gufeng_zhaidou` 仅演示，正式量产前必须替换并逐集确认剧本/音色/角色；`batch` 扩 10 集前必须样片验收经用户确认）。成片只给本地路径。

## 排查顺序

1. `python deploy/check_env.py`（环境）
2. `curl 127.0.0.1:8188/system_stats`（ComfyUI）
3. 看 `out/` 和 `_tmp/` 里的中间产物
4. 日志：`/data/projects/_logs/*.log`
