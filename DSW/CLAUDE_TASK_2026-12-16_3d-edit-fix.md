# DSW Claude 任务：3D 灰模 / 拼接卡顿 / 亮斑亮线 / 悬空门窗 修复

> 日期：2026-12-16。来源：本地 demo-courtyard 样片用户反馈（镜头拼接明显卡顿、画面中间亮斑亮线、部分视角门窗悬空）。
> 目标：DSW 实例上的 P6 `jimeng_pro` 流水线同步这些修复，验证后把 DSW 侧改动提交回本仓库。
> 背景全文见 `docs/guides/blockout-depth-gobo.md` 的「2026-12-16 修订」与 `docs/skills/video-shortdrama.md` 第 ⑩ 节。

## 0. 先拉代码

```bash
cd /mnt/workspace/av && git pull
git log -1 --oneline
```

本仓库已同步的代码改动：
- `app/tools/blockout.py`：`light-*.png` 改为**只含树冠投影的 gobo 遮罩**（`0.40+0.60*blur(shadow)`，去掉 `ndl` 法线明暗，消除头球亮斑/墙顶亮线）；新增 `check_floating()` 悬空几何告警；保留 `depth_near/depth_far` 固定深度归一。
- `app/tools/edit.py`：`conform_shot()` 对帧率不一致/慢放片段改用 `minterpolate=fps=FPS:mi_mode=blend` 补帧（替代 `fps` 滤镜重复帧造成的每秒顿挫）。

如果 DSW 实例上有未提交的本地改动，先 `git stash`，pull 后再按下面清单手动合入同名修改。

## 1. 必须实现/核对的三件事

### A. 悬空门窗（blockout 几何 + 校验）
1. 对每个有 `blockout.json` 的项目重渲染：
   ```bash
   python app/tools/blockout.py <ep>/blockout.json --out <ep>/blockout
   ```
2. 日志里若出现 `[warn] 悬空几何: primitive #N ...` → **必须修 `blockout.json` 后再出图**：
   - 门框/窗框/门梁的 `z` 必须落在墙厚区间内（贴墙），立柱 `min.y` = 0（落地），且与墙体/梁有接触；
   - 任何 `min.y > 0.05` 的 box 必须与其它 primitive 接触（±0.05 容差），否则就是悬空。
3. 参考正确写法（门洞两侧立柱 + 门梁 + 半开门扇）：
   ```json
   {"type":"box","min":[-1.32,0,2.96],"max":[-1.08,2.45,3.24]},
   {"type":"box","min":[ 1.08,0,2.96],"max":[ 1.32,2.45,3.24]},
   {"type":"box","min":[-1.32,2.2,2.96],"max":[1.32,2.45,3.24]},
   {"type":"box","min":[-1.08,0.02,2.28],"max":[-1.02,2.2,3.0]}
   ```
4. 重渲染后检查 `previz-*.png` / `depth-*.png`：每个视角下的门、窗、框架必须贴墙落地，不允许出现中景里凭空站立的门框。

### B. 亮斑 / 亮线（gobo 遮罩）
1. `blockout.py` 输出 `light-*.png` 后自检：图中不允许有大面积纯白（>250）块，也不允许贯穿画面的高亮细线。
   快速检查（数值）：`light` 像素最大值区间应只来自 `0.40~1.0`；若出现成片 255 说明仍混入了 ndl 或旧版代码未生效。
2. 若 P6 `edit.py` 需要叠加 gobo（分镜带 `light` 字段且 `gobo != false`），统一用：
   ```
   [1:v]scale=W:H,format=gray,gblur=sigma=6,lut=y='190+62*val/255',format=gbrp[l]
   [v][l]blend=all_mode=multiply:all_opacity=0.32:shortest=1,format=yuv420p
   ```
   注意：blend 前必须 `format=gbrp`（yuv420p 上做 multiply 会偏青绿）；`lut` 上限 252，不能到 255；opacity 0.32 避免把「树影之外的受光地面」压成过曝亮斑。
   - 若某镜逆光（低角度太阳/耀斑）出现地面过曝亮斑，调色链首加高光 roll-off `curves=all='0/0 0.8/0.78 1/0.96'`。

### C. 拼接卡顿（帧率 + 冻结末帧）
1. **全链 25fps**：`drama_i2v.py`/i2v 生成结果若为 24fps，剪辑端 `conform_shot` 已改 `minterpolate(blend)`；新生成片段尽量直接 25fps（Wan `--fps 25`，帧数按 25fps 向上取整到 4n+1）。
2. **口型片段长度**：LatentSync/TTS 输出长度=语音长度，比镜头时隙（`duration` / `audio_sync` 到尾）短 ~0.4~0.5s 时，`lipsync.py` 的 `trim_clip` 会 `tpad clone` 冻结末帧 → 切点卡顿。
   请修改 `app/tools/lipsync.py`：在调用 LatentSync 之前，把输入音频用 `ffmpeg -af apad -t <目标时长>` 补到整镜时隙（目标时长取 shot 的 `duration`，缺省取 `audio_sync.end + tail`），使输出片段时长 == 时隙；`trim_clip` 仅做安全兜底（剩余 ≤2 帧才 tpad）。
   ```python
   # 示意：pad_audio_to_duration(src_wav, dst_wav, dur)
   # ffmpeg -y -i src -af apad -t {dur:.3f} -ar 48000 -ac 1 dst
   ```
3. **非口型短片段**：`edit.py conform_shot` 已有 ≤1.6x 慢放，保留；口型镜（`lipsync`/`lip-*.mp4`）不要用慢放，保持声画同步。

## 2. 验证清单（DSW 上务必跑）

```bash
# 1) 语法
/mnt/workspace/venvs/av/bin/python -m py_compile app/tools/blockout.py app/tools/edit.py app/tools/lipsync.py

# 2) blockout：无悬空告警 + light 无亮斑亮线
/mnt/workspace/venvs/av/bin/python app/tools/blockout.py <ep>/blockout.json --out <ep>/blockout
#    检查输出日志无 [warn] 悬空几何

# 3) 剪辑：成片后检查重复帧（理想为 0；切点允许 ≤2 帧）
python - <<'PY'
import subprocess, numpy as np
ff="ffmpeg"; f="out/final.mp4"; w,h=270,480
p=subprocess.run([ff,"-v","error","-i",f,"-vf",f"scale={w}:{h}","-f","rawvideo","-pix_fmt","gray","-"],capture_output=True)
a=np.frombuffer(p.stdout,np.uint8).reshape(-1,h,w).astype(np.float32)
d=np.abs(np.diff(a,axis=0)).mean(axis=(1,2))
print("frames",len(a),"dup transitions:",int((d<0.15).sum()))
PY

# 4) 规格
ffprobe -v error -select_streams v:0 -show_entries stream=width,height,r_frame_rate,nb_frames -of csv=p=0 out/final.mp4
# 期望 1080,1920,25/1
```

## 3. 交付

- 用 1 个 demo 镜头/项目验证上述 4 条全部通过；
- 把 DSW 侧新增/修改（尤其 `lipsync.py` 音频补长）提交 PR 到 `gyl1041/video-pipelines`，说明改了什么、验证输出（日志/数值）；
- 如 DSW 上项目有 `blockout.json` 悬空告警，修完几何后重跑 `blockout` 并把修复后的 `blockout.json` 一并提交。


---

## 4. 3D 灰模渲染器已入库 + DSW 工具版本映射（重要）

### 4.1 渲染器在哪
- 已入库：**`app/tools/blockout.py`**（纯 numpy + Pillow，无第三方 3D 依赖，Linux/Windows 通用），同本地 Windows 版一致。
- 输入 `blockout.json`（primitives + cameras + sun + canopy）→ 每镜输出 `depth-*.png` / `normal-*.png` / `light-*.png`（gobo 遮罩）/ `previz-*.png`。
- 用法：
  ```bash
  /mnt/workspace/venvs/av/bin/python app/tools/blockout.py <ep>/blockout.json --out <ep>/blockout
  ```
- 渲染日志出现 `[warn] 悬空几何` 必须修 `blockout.json` 后重跑（规则见本文 A 节）。
- 管线接入还差一步：P6 `short_drama.py` 目前**没有** `blockout` 阶段（`JIMENG_PRO_STAGES = ["script","audio","plates","stills","i2v","dc","lipsync","edit","qc"]`），`make_keyframes.py` 虽有 `--control depth` 与 per-shot `control` 字段，但还没有把 blockout 输出自动接进 storyboard；`edit.py` 也还没接 `light` gobo。**这些由 DSW Claude 按 4.3 实现**。

### 4.2 本地（8G）与 DSW（A10 24G）工具版本映射
本地 demo（`pro_local.py`）与 DSW P6 追求的是**同一条流水线原则**，但 DSW 上是**升级款模型/工具**——不要照搬本地脚本，用 DSW 对应工具并套用同样的规则：

| 步骤 | 本地 8G 参考实现 | DSW P6 对应工具（升级款） | 必须保持一致的行为 |
|---|---|---|---|
| 3D 灰模 | `blockout.py` | **`app/tools/blockout.py`（同一份）**，需新增 P6 `blockout` 阶段 | light=纯阴影遮罩；悬空校验；depth_near/far 优先 |
| 关键帧 | `pro_local.depth_txt2img`（Juggernaut-XL SDXL + ControlNet-depth + IP-Adapter FaceID + 场景母版） | **`make_keyframes.py`**（SDXL 底模由 `.env` 决定，如 `illustrious_xl`；per-shot `control:{type:"depth",image:...}`；`cn_strength` 默认 **0.5**） | 全景/中景挂 depth；**近景特写（close/medium close）不上 depth，FaceID 直出**；`cn_strength` 0.45~0.55，别调高 |
| 图生视频 | `wan22_5b_i2v.py`（Wan2.2 **TI2V-5B**，8 步 Turbo LoRA，720×1280，**25fps**） | **`drama_i2v.py`**（Wan2.2 **A14B** high/low 双专家，4 步 lightx2v，720×1280，**25fps**） | 输出 25fps；帧数 `ceil(dur*25)` 对齐 4n+1（≥镜头时隙）；提示词闭口 |
| 口型 | LatentSync **1.5（256）** | **LatentSync 1.6（512）**（`stage2_512.yaml`） | 推理前音频 `apad -t <shot.duration>` 补到整镜时隙；口型镜不慢放 |
| 剪辑/光斑/调色 | `pro_local.stage_edit` | **`edit.py`**（`conform_shot` + `retro_film_dark` + 新增 gobo） | minterpolate(blend) 帧率归一；gobo 参数(4.3)；高光 roll-off |
| 配音/音效 | `pro_local.stage_tts`（edge-tts 逐句） | **`pro_audio.py`**（drama_tts + 节拍重定时 + SFX/BGM 混音） | 口型镜 voice_at=0；其余 0.12；镜头时长=语音+pad |

### 4.3 P6 接入实现规格（DSW Claude 照此改代码）

1. **`app/tools/short_drama.py`**：`JIMENG_PRO_STAGES` 在 `plates` 之后、`stills` 之前插入 `"blockout"`。
   - 阶段逻辑：若 `<ep>/blockout.json` 存在 → 跑 `blockout.py <ep>/blockout.json --out <ep>/blockout`；捕获 stdout 中 `[warn] 悬空几何` 并记日志（默认 fail，`--allow-floating` 可放行）；然后回写 `storyboard.json`：
     - 每个分镜：`sh["control"] = {"type":"depth","image":"blockout/depth-<sid>.png"}`（仅当 depth 文件存在且该镜不是特写；特写镜写 `sh["depth_skip"]=True`）
     - `sh["light"] = "blockout/light-<sid>.png"`（存在时有）
     - `sh["cn_strength"] = sh.get("cn_strength", 0.5)`
   - 无 `blockout.json` 的项目自动跳过该阶段（向后兼容）。
2. **`app/tools/make_keyframes.py`**：
   - 读取 shot 的 `control`（已有）+ `cn_strength`；把 ControlNet 的 `strength` 从硬编码 0.6 改为 `float(sh.get("cn_strength", 0.5))`；`control_meta` 同步记录。
   - 特写镜（`shot_size` 含 close 或 `depth_skip`）即使有 `control` 也不挂 depth。
   - 底模/风格走 DSW `.env`，不要写死 Juggernaut（DSW 可用更高级底模）。
3. **`app/tools/edit.py`**：
   - `conform_shot` 增加可选 `gobo_img` 参数：传入时改走 `-filter_complex`，在 grade 之前按以下顺序叠 gobo（**必须 gbrp 上 blend，避免 yuv420p multiply 偏青绿**）：
     ```
     [1:v]scale=W:H,format=gray,gblur=sigma=6,lut=y='190+62*val/255',format=gbrp[l];
     [0:v]<现有 vf 到 format=gbrp>[v];[v][l]blend=all_mode=multiply:all_opacity=0.32[o]
     ```
     仅当 `sh.get("light")` 存在且 `sh.get("gobo", True)` 时启用；`sh["gobo"]=false` 可关。
   - 调色（`retro_film_dark` 或全局 grade）首加高光 roll-off：`curves=all='0/0 0.8/0.78 1/0.96'`，压逆光镜过曝亮斑。
4. **`app/tools/lipsync.py`**：推理前生成临时 wav：`ffmpeg -y -i <audio> -af apad -t <shot.duration> -ar 48000 -ac 1 <tmp>`，把 `<tmp>` 喂给 LatentSync；`trim_clip` 只保留 ≤2 帧 tpad 兜底。
5. **`app/tools/pro_qc.py`**（可选加项）：重复帧检查（解码后相邻帧 MAD<0.15 的帧数应为 0，切点允许 ≤2）；`light-*.png` 无 >250 纯白块/横线；门框等悬空校验。

### 4.4 验收标准（与本地 demo 一致，作为 DSW 交付门槛）
- 成片 `1080x1920 / 25fps`，全片**重复帧数=0**（切点 ≤2 帧容差）。
- `blockout.py` 日志无 `[warn] 悬空几何`；`previz/depth` 中门窗贴墙落地。
- `light-*.png` 无纯白亮斑/横向亮线；成片逆光镜地面无过曝纯白块。
- P6 现有 16 项 `pro_qc` 仍全部 PASS。
