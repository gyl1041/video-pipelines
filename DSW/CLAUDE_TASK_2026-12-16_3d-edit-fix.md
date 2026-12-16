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
