# P3 小说推文流水线（角色一致性 + 多角色配音）

**脚本**：`tools/{sd_charref, sd_gen, tts_multi, make_video, qc}.py`
**skill**：`~/.claude/skills/video-novel/SKILL.md`

## 用途
连载小说推文，每集一个视频（5~10 分钟），**角色/画风/配音跨集一致**。

> **先改编，再分镜**：用户给的小说/文案禁止逐句搬运。按 [二次加工规范](../guides/adaptation.md) 删心理/背景/重复内容，补特写/反应镜/空镜/声音，压缩台词（单句≤30字），设计 钩子→升级→高潮→落点 的节奏。
> 写完 shots.json 先跑 \	ools/adapt_check.py <shots.json>\（\--strict\ 可卡流水线），通过再 TTS/出图。

## 流程
```
本集文本
  ↓ ① 分镜：切 beat → shot（speaker / visual / 景别 / 台词 / cast）
  ↓ ② 读取 series.json（角色 ref、seed、LoRA、音色、locations 场景表）
  ↓ ③ 角色一致性出图：Juggernaut XL + IP-Adapter FaceID（锁脸、构图自由）
  ↓ ④ 多角色配音：旁白 + 每角色独立音色，按 speaker 分轨
  ↓ ⑤ （可选）英雄镜头 i2v → upscale
  ↓ ⑥ Remotion 合成 + 烧字幕
  ↓ ⑦ 回写 series.json（本集参数、seed、新增角色）
final.mp4
```
```powershell
# 角色三视图（新角色首次）
D:\APP\python\python.exe tools/sd_charref.py `
  projects/novel\<系列>\series.json --char 秦禹
# 出图
D:\APP\python\python.exe tools/sd_gen.py `
  projects/novel\<系列>\ep01\video.json --engine sdxl
# 多角色配音
D:\APP\python\python.exe tools/tts_multi.py `
  projects/novel\<系列>\ep01\shots.json
# 合成 + 质检
D:\APP\python\python.exe tools/make_video.py ...
D:\APP\python\python.exe tools/qc.py ...
```

## 模型与参数（定稿 2026-12-10）
| 环节 | 模型 | 参数 |
|---|---|---|
| 底模 | **Juggernaut-XL_v9** | 人物 1024×576~1216×704 · steps **40** · cfg **5.0** · dpmpp_2m + karras · hires **1.5×** denoise **0.45~0.5** |
| 锁脸 | **IP-Adapter FaceID plusv2 SDXL** | weight **0.62** / weight_faceidv2 **0.85** / lora_strength 0.6 |
| 修脸（可选） | FaceDetailer + FaceID | guide 1024 · steps 18 · cfg 4.5 · denoise **0.55** |
| 英雄镜头 i2v | Wan2.1 I2V-14B fp8 + lightx2v | 832×480 · **4 steps / cfg 1.0 / shift 8.0 / uni_pc+simple** · ≤81 帧 · 3.5 min/镜 |
| 超分 | Real-ESRGAN x4plus | → 1920×1080 · crf 16 |
| 配音 | GPT-SoVITS v2 克隆音色 | 旁白 jingjing；角色各自 voice + speed |
| 渲染 | Remotion shot 场景 | 30 fps · 字幕 FontSize 18 |

运镜/人物/背景技巧见 [../guides/AI运镜与一致性指南.md](../guides/AI运镜与一致性指南.md)。

详见 [../models/MODELS.md](../models/MODELS.md) §1 §2 §3 §4 §5。

## series.json（跨集一致性的唯一真相）
```json
{
  "series": "秦宗罪",
  "style": { "base_model": "Juggernaut-XL-v9", "steps": 40, "cfg": 5.0,
             "sampler": "dpmpp_2m+karras", "resolution": "1216x704" },
  "locations": { "loc-street": { "env": "rainy northern street at night", "seed": 771203 } },
  "characters": {
    "秦禹": { "appearance": "...", "wardrobe": "worn charcoal wool jacket...",
              "ref_images": ["ref/秦禹-face.png"], "seed": 771203,
              "faceid_weight": 0.62, "faceidv2_weight": 0.85, "voice": "it_narrator_m" }
  },
  "narrator_voice": "jingjing",
  "episodes": [ { "ep": 1, "duration": 168, "final": "ep01/final.mp4", "created": "2026-12-11" } ]
}
```

## 红线
1. **wardrobe 是硬约束**，不是提示词——FaceID 只锁脸，锁不住帽子和衣服；写"具体颜色+材质+位置"
2. 新角色必须先出 ref 三视图定 seed，再入库
3. 每集结束**必须回写** series.json，否则下一集无法复现
4. 手部近景是硬伤（手指融合），构图规避：中景/半身、让手有遮挡
5. i2v 脸部特写会眼颤，特写用静帧或极小幅动作
