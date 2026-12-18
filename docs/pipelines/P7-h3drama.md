# P7 · h3drama —— 国漫风竖屏短剧（MiniMax H3 本地版）

> 本地 8G 显存能跑的 AI 漫剧/竖屏短剧流水线：**小说 → 大纲 → 画面资产 → 分镜 → 关键帧 → MiniMax H3 视频（原生带声音/对白）→ 拼接 → QC**。
> 入口：`app/tools/h3drama/`（本地镜像 `E:\AI\pipelines\h3drama`）。相比 P6（写实、多阶段拼装），P7 是 **H3 一个模型吃下画面+声音+对白**，镜头更短、更密、更快。

## 1. 为什么存在这条线

| 问题 | 解法 |
|---|---|
| 8G 显存做漫剧，Wan2.2 + TTS + Lipsync 多段串行太慢 | MiniMax H3 一段 10–15 秒内直接出「画面 + 音效 + 对白」，一次生成 |
| 手写分镜容易「几个镜头生硬拼装」 | 接入 shuohao-skills `novel-storyboard` 的 18 道门（节拍认领 / 2–5 秒切 / 对齐指令逐字对账），再加本地 `spec_gate.py` 硬门禁 |
| 视频模型对左右方位理解弱 → 人物站反、枪口不对 | 分镜 spec 强制 `blocking / axis / camera / continuity_in / cause`，prompt 必须写死「画面左/右/中」 |
| 群演长相雷同、动作穿模 | `crowd` 字段强制 ≥3 项差异化；违禁穿模词拦截 |
| 剧情跳跃、没有因果 | `cause` 字段 + STORYBOARD_RULES 的二·五节（三个问题 / 因果桥 / 伏笔回收） |

## 2. 文件

```
app/tools/h3drama/
├── h3lib.py               ComfyUI API 客户端（提交/等待/取产物/free VRAM/length_for/size_for）
├── h3_run.py              A-roll 视频生成入口（自动跑 spec_gate；--skip-gate 才绕过）
├── assets_batch.py        krea2 双采文生图批跑（画面资产 + 关键帧）
├── spec_gate.py           分镜硬门禁（12 类检查，见 §5）
├── storyboard_bridge.py   shuohao storyboard.json → shots_spec + assets_spec
├── STORYBOARD_RULES.md    分镜硬规则正文（给写稿的人和 agent 读）
├── assemble.py            ffmpeg concat + probe
└── templates/
    ├── h3_i2v_api.json        MiniMax H3 Image-to-Video（首帧/首尾帧）
    ├── h3_ref2v_api.json      MiniMax H3 Reference-to-Video（多参考图）
    ├── krea2_double_api.json  krea2 双采（7 步 + 放大 2x + 10 步）
    └── krea2_txt2img_api.json krea2 单采
```

## 3. 模型与参数（实测于 RTX 4060 Laptop 8G / 32G RAM）

### 3.1 MiniMax H3（视频 + 音频）

| 项 | 值 |
|---|---|
| UNET | `MiniMaxH3/minimax_h3_fl2va_pruned_int8_convrot.safetensors`，weight_dtype `default` |
| 文本编码器 | `qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors`，type `minimax`，device `default` |
| 视频 VAE | `minimaxH3/minimax_h3_video_vae_fp16.safetensors` |
| 音频 VAE | `minimaxH3/minimax_h3_audio_vae_fp32.safetensors` |
| 加速 LoRA | `minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors`，strength `0.75`（ref2v 模板用 `minimax_h3_turbo_v4_step600_ema_pruned_comfyui.safetensors` strength 0.7） |
| 采样（i2v 模板） | `BasicScheduler` simple，steps `10`；sampler `res_multistep`；`BasicGuider`（cfg=1 无负向） |
| 采样（ref2v 模板） | steps `12` + `SplitSigmas` step 8；sampler `euler` |
| 分辨率 | 竖屏 `480×864`（预览级，成片需 upscale） |
| 帧率 / 长度 | 24 fps；`length = round(seconds*24)` 再补到 `17n+5`（`h3lib.length_for`） |
| 种子 | 每镜固定 `seed`（分镜里自带） |
| 声音 | 模板内 `VAEDecodeAudio` + `CreateVideo`，prompt 的 `Audio:` 段直接生成音效/对白，**自带声音** |
| 显存 | 模型初始化 ~72s，之后 ~72s/step → 10 秒镜约 12 分钟（8G 勉强） |

### 3.2 krea2 双采（画面资产 / 关键帧）

| 项 | 值 |
|---|---|
| UNET | `krea2_turbo_fp8_scaled.safetensors` |
| CLIP | `qwen3vl_4b_fp8_scaled.safetensors`（type `krea2`） |
| VAE | `qwen_image_vae.safetensors` |
| LoRA | `krea2/krea2-Cc风情万种-人像.safetensors`，strength 1.0 |
| 采样 | 第一段 `KSamplerAdvanced` steps 7 cfg 1.0 euler simple（`start_at_step`=0 `end_at_step`=7）；`LatentUpscaleBy` bislerp ×2.0；第二段 steps 10（`start_at_step`=4 到 end） |
| 负向 | `ConditioningZeroOut`（cfg=1，**不能写负向词**，会被当正向吃进去） |
| 尺寸/种子 | 关键帧竖屏 `768×1376`（放大后 1536×2752）；每张 ~190s（8G） |
| 用途 | ① 角色/场景/道具设定图；② 每个 shot 的首帧 `kf_sN.png` |

### 3.3 其它模型（P7 可能用到）

| 任务 | 模型 / 工具 | 参数 |
|---|---|---|
| 写实底模（P6 用） | Juggernaut-XL-v9 / 林鹤-人像写实 V2.6.1 | steps 40 / cfg 5.0 / dpmpp_2m karras / hires 1.5× denoise 0.45–0.5 |
| 3D 灰模 | `blockout.py`（自写） | primitives + sun + canopy + cameras → depth/normal/light |
| 空间约束 | `controlnet-depth-sdxl-1.0.safetensors` | **cn_strength 0.45**（0.7+ 把人当雕塑）；特写改用 FaceID |
| 人脸一致性 | IP-Adapter FaceID plusv2 | SDXL weight 0.62 / faceidv2 0.85；出图时 0.55 / 0.80 |
| 情绪配音 | IndexTTS-2.5 (`E:\IndexTTS\server.py` :16861) | `POST /tts {ref_wav,text,lang,duration_factor,emo_alpha,emo_vector}` |
| 口型同步 | LatentSync 1.5 | `E:\AI\engines\LatentSync`，`.venv` py3.10；`.venv\Scripts\python.exe -m scripts.inference`，10 步，512 不行（8G 只能用 1.5=256） |
| 字体/字幕 | ffmpeg libass | FontSize 18@1080p（竖屏项目 68）、MarginV 40（竖屏 190） |
| 拼接 | ffmpeg concat | libx264 crf 18 preset medium yuv420p r 24 aac 160k faststart |

## 4. 流程

```powershell
# 0) 启动 ComfyUI（:8000，h3drama 专用实例）
D:\ComfyUI\python\python.exe -s main.py --listen 127.0.0.1 --port 8000 --disable-pinned-memory --enable-assets
#    cwd = D:\ComfyUI\ComfyUI

# 1) 写分镜 shots_spec.json（字段见 STORYBOARD_RULES.md；或由 storyboard_bridge.py 生成）

# 2) 过门禁（不过门 = 不生成）
D:\APP\python\python.exe app\tools\h3drama\spec_gate.py <proj>\shots_spec.json

# 3) 出关键帧（每个 shot 的首帧）
D:\APP\python\python.exe app\tools\h3drama\assets_batch.py <proj>\assets_spec.json <proj>
#    → <proj>\frames\kf_s1.png ...

# 4) 生成视频（h3_run 会自动再跑一次门禁）
D:\APP\python\python.exe app\tools\h3drama\h3_run.py <proj>\shots_spec.json <proj>\clips [only_ids]
#    • 每镜 ~12 分钟；异常 OOM → 重启 ComfyUI 再跑（h3_run 支持跳过已完成文件）

# 5) 拼接 + 自检
D:\APP\python\python.exe app\tools\h3drama\assemble.py <proj>\clips <proj>\out\final.mp4
```

**从小说出发的完整入口**（2026-12-18 起）：先跑 shuohao-skills 的 `novel-outline → novel-characters / novel-art / novel-script → novel-staging → novel-storyboard`，再用 `storyboard_bridge.py` 把 `storyboard.json` 变成 `shots_spec_bridge.json` + `assets_spec_bridge.json`，门禁/关键帧/视频/拼接同上面 3–5。详见 `docs/guides/novel-to-video-pipeline.md`。

## 5. spec_gate.py 硬门禁（不过 = 拒绝生成）

| 检查 | 规则 |
|---|---|
| 必填字段 | `id, scene, beat, cause, seconds, size, camera, blocking, axis, continuity_in, continuity_out, prompt` |
| 因果 | `cause` 缺连接词 → WARN；缺字段 → ERROR |
| 画面方位 | prompt 必须出现 `画面左/右/中` |
| 同场轴线 | 同一 `scene` 的 `axis` 必须完全一致 |
| 承接 | 非首镜 `continuity_in` 必须包含上一镜 id |
| 枪 | 出现「枪」必须写 `枪口指向…` 且具体到目标（如「画面左前方两米处…胸口」） |
| 人群 | 出现人群词必须填 `crowd` 且 ≥3 项差异化 |
| 物理 | 禁 `穿过护栏/翻出栏杆/穿模/瞬移/凭空出现` 等 |
| 左右冲突 | `blocking` 的「X在画面左/右」与 prompt 中同人左右不得矛盾 |

## 6. 已知坑（P7）

- ComfyUI 必须 `--disable-pinned-memory`（8G 显存）；启动 ~30s。
- H3 单镜 10s：`length=243`（`length_for(10)`），模板默认 141 仅 6 秒——**务必由 `h3_run.py` 覆盖**。
- 任务排队时别重启 ComfyUI；`/free` 后可释放显存再跑下一阶段。
- `assets_spec.json` 里 `krea2` 模板 negative 是 `ConditioningZeroOut`，**不要写负向提示词**。
- H3 prompt 里写死左右站位，否则模型自由发挥（本次 v1→v3 的根因）。
- 首帧路径要绝对路径（`h3_run.py` 直接 open 上传）。
- 关键帧 ~190s/张；10s 视频 ~12min/镜；整集 6 镜 ≈ 90 分钟（含关键帧）。
