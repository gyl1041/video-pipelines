# DSW Claude 任务：导演化分镜（P0）+ 流水线升级项落地

> 日期：2026-12-16。目标：解决「剧情干巴巴、每镜简约、拼接感重」，把分镜升级为可拍的导演级分镜；
> 并把本轮所有改动在 DSW A10 24G（P6 `jimeng_pro`，升级款模型：Wan2.2 A14B / LatentSync 1.6 512）跑通。
> 先读：`docs/guides/pipeline-mental-model.md`（新人全景 + 踩坑手册）、`docs/skills/video-shortdrama.md` 第 ⑪ 节、
> `DSW/CLAUDE_TASK_2026-12-16_3d-edit-fix.md`（3D 灰模/拼接/光斑修复）。

## 0. 拉代码 + 自检
```bash
cd /mnt/workspace/av && git pull && git log -1 --oneline
/mnt/workspace/venvs/av/bin/python -m py_compile app/tools/director_enrich.py app/tools/blockout_gen.py \
  app/tools/pro_script.py app/tools/make_keyframes.py app/tools/drama_i2v.py app/tools/edit.py app/tools/pro_qc.py
```

本仓库已入库（直接可用）：
- `app/tools/director_enrich.py`：导演化分镜编译器（每镜 environment/weather/sky/time/light/layers/action{start,end}/expression/camera/dynamic_elements/sound + scene_bible + director_review + out/director_storyboard.md）。`--llm` 走 DeepSeek/OpenAI 兼容，无 key 确定性兜底。
- `app/tools/blockout_gen.py`：按 scene location 选模板（courtyard/room/stair/street）生成 `blockout.json` + 机位推断 + `check_floating()` 自检。
- `app/tools/pro_script.py`：新增 `--director` / `--director-llm`（编译后自动跑 director_enrich）。
- `app/tools/blockout.py`：light 只含树冠投影（无 ndl 亮斑/亮线）；`check_floating()` 修好（x/y/z 轴比较）；depth_near/far 优先。
- `app/tools/make_keyframes.py`：`cn_strength`（默认 0.5，env `KEYFRAME_CN_STRENGTH`）；特写镜（近/特）或 `depth_skip` 不上 depth；`control` 第三元素传强度。
- `app/tools/drama_i2v.py`：fps 24→**25**（帧数按 25fps、4n+1、≤121）。
- `app/tools/edit.py`：conform 帧率不一致/慢放用 `minterpolate(blend)`；gobo/lipsync 见 3d-edit-fix 文档。
- `app/tools/pro_qc.py`：新增「导演化分镜完整度」「成片重复帧」两项检查。

## 1. DSW 上要做的接入（代码）

### A. P6 总入口接入 blockout 阶段
`app/tools/short_drama.py` 的 `JIMENG_PRO_STAGES` 在 `plates` 之后、`stills` 之前插入 `"blockout"`：
- 若 `<ep>/blockout.json` 不存在且 `<ep>/bible/scenes.json` 存在 → 可选先跑 `blockout_gen.py <ep>` 自动生成（或提示人工确认几何）。
- 跑 `blockout.py <ep>/blockout.json --out <ep>/blockout`；stdout 出现 `[warn] 悬空几何` → 默认 fail（`--allow-floating` 放行）。
- 回写 `storyboard.json`：`sh["control"]={"type":"depth","image":"blockout/depth-<sid>.png"}`（特写镜写 `depth_skip:true` 不挂）、`sh["light"]="blockout/light-<sid>.png"`、`sh["cn_strength"]=sh.get("cn_strength",0.5)`。

### B. 导演化分镜进标准流程
- `short_drama.py` 的 `script` 阶段：调用 `pro_script.py <ep> --compile --strict --director-llm`（或环境变量 `PRO_DIRECTOR=1` 时启用 `--director`；建议 LLM）。
- 需要 LLM key：在 DSW `.env` 配 `DEEPSEEK_API_KEY`，或 `LLM_API_BASE`+`LLM_API_KEY`+`LLM_MODEL`（OpenAI 兼容）。无 key 时自动回退确定性模板并在日志警告。
- 导演化后 `out/director_storyboard.md` 必须存在；`director_review.pass=true`（`--strict` 会拦截）。
- `stills` 阶段 `make_keyframes.py` 直接读 enriched `first_prompt`；若分镜有 `last_prompt`（FLF），正常出落幅帧；`drama_i2v.py` 如支持首尾帧则用 `first.png`+`last.png`（现有 FLF 逻辑）。

### C. 剪辑/口型/QC 同步项（详见 3d-edit-fix 文档）
- `edit.py`：gobo 仅在 `sh.light` 且 `gobo!=false` 时叠（`gblur=sigma=6,lut=y='190+62*val/255'`，`multiply:all_opacity=0.32`，**gbrp 上 blend**）；grade 首加 `curves=all='0/0 0.8/0.78 1/0.96'`。
- `lipsync.py`：推理前 `ffmpeg -af apad -t <shot.duration>` 补音频到整镜；`trim_clip` 仅 ≤2 帧 tpad 兜底。
- `pro_qc.py` 新两项随代码自带：导演化完整度（有 director 字段才启用）、成片重复帧=0（容差 ≤2/镜）。

## 2. 跑通流程（一条龙）
```bash
PY=/mnt/workspace/venvs/av/bin/python
EP=/data/projects/shortdrama/<剧>/ep01
# 1) 初始化（或用你自己的 script.json + bible）
$PY app/tools/pro_template.py init $EP --template gufeng_zhaidou --episode 1 --title <片名> --force
# 2) 编译 + 导演化（LLM；输出分镜表 out/director_storyboard.md）
$PY app/tools/pro_script.py $EP --compile --strict --director-llm
# 3) 3D 灰模（自动生成+自检；已有 blockout.json 可跳过生成）
$PY app/tools/blockout_gen.py $EP --force
# 4) 后续阶段：blockout → stills（先 hero 1 镜确认）→ i2v → lipsync → edit → qc
$PY app/tools/short_drama.py $EP/storyboard.json --stage all
$PY app/tools/pro_qc.py $EP/storyboard.json --strict
```

## 3. 验收标准
- `director_review.pass=true`、score=100（或严格按问题清单修到 PASS）。
- `blockout` 日志无 `[warn] 悬空几何`；`light-*.png` 无纯白亮斑/横向亮线。
- 成片 `1080x1920@25fps`；`pro_qc` 新增两项 PASS（导演化完整度、重复帧=0）。
- 原有 P6 16 项 `pro_qc` 仍 PASS。
- 若对 DSW 特有代码做了修改（如 short_drama 阶段、lipsync 补长），提交 PR 回 `gyl1041/video-pipelines`，附验证日志/截图（或数值）。

## 4. 升级款模型注意（DSW 与本地差异）
| 环节 | 本地 8G | DSW（升级款） | 规则一致 |
|---|---|---|---|
| i2v | Wan2.2 TI2V-5B 8步 | **Wan2.2 A14B** 4步 lightx2v | 25fps、帧数 `ceil(dur*25)` 对齐 4n+1、≥时隙 |
| 口型 | LatentSync 1.5 (256) | **LatentSync 1.6 (512)** | 音频补到整镜时隙；口型镜不慢放 |
| 底模 | Juggernaut-XL | 按 `.env`（如 illustrious_xl） | 特写不上 depth；cn_strength 0.5 |
| 导演化 | 同一份 director_enrich.py | 同左 | LLM key 走 .env |
