# 模型清单与下载（ComfyUI / SD / TTS）

> 大模型不随仓库分发。用 ModelScope（国内快）或 HuggingFace 下载后放到对应目录。
> 先装：`pip install modelscope`

---

## 1. 图生视频 i2v（ComfyUI）

⚠️ **只能用普通 fp8（`fp8_e4m3fn`）或 GGUF，不要用 `_fp8_scaled`**（8G + comfy-aimdo 下会花屏）。

| 文件 | 放到 ComfyUI 目录 | 来源 |
|---|---|---|
| `Wan2_1-I2V-14B-480P_fp8_e4m3fn.safetensors` (~15.8G) | `models/diffusion_models/` | `Kijai/WanVideo_comfy` |
| `lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors` (~0.74G) | `models/loras/Lightx2v/` | `Kijai/WanVideo_comfy` |
| `umt5_xxl_fp8_e4m3fn_scaled.safetensors` (~6.7G) | `models/text_encoders/` | `Comfy-Org/Wan_2.2_ComfyUI_Repackaged` |
| `wan_2.1_vae.safetensors` (~0.24G) | `models/vae/` | `Comfy-Org/Wan_2.2_ComfyUI_Repackaged` |
| `clip_vision_h.safetensors` (~1.2G) | `models/clip_vision/` | `Comfy-Org/Wan_2.2_ComfyUI_Repackaged` |

下载命令：
```powershell
modelscope download --model Kijai/WanVideo_comfy `
  --include "Wan2_1-I2V-14B-480P_fp8_e4m3fn.safetensors" `
            "Lightx2v/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors" `
  --local_dir "D:\_dl\wan21"

modelscope download --model Comfy-Org/Wan_2.2_ComfyUI_Repackaged `
  --include "split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors" `
            "split_files/vae/wan_2.1_vae.safetensors" `
            "split_files/clip_vision/clip_vision_h.safetensors" `
  --local_dir "D:\_dl\wan21"
```
下载后按上表移动到 `<ComfyUI>/models/` 对应子目录。

**说明**：Wan2.1 I2V 是单 UNet（14B）、普通 fp8 即可跑；lightx2v 4 步蒸馏把每镜头从 ~30 分钟压到 ~3.8 分钟。`i2v_gen.py` 已内置这些文件名与参数。

---

## 2. SD 出图（Stable Diffusion WebUI）

放 `<sd-webui>/models/Stable-diffusion/`。推荐按题材选 1~3 个：

| 模型 | 题材 |
|---|---|
| `animagine-xl-3.1.safetensors`（SDXL，~6.9G） | 二次元 / 动漫 |
| 2.5D 通用（如"黑暗寿司 2.5D"） | 通用 / 现代 |
| `majicMIX realistic 麦橘写实_v7` | 写实人像 |
| niji 古风 | 东方 / 古装 |
| `flux1-dev-fp8.safetensors` + t5xxl/clip_l/ae | 高质量通用（走 ComfyUI 更佳） |

从 ModelScope / Civitai / HF 下载均可（注意模型授权）。`app/tools/models.json` 有推荐配置。

**P3 角色一致性**还需（SD 扩展）：
- IP-Adapter FaceID：`ip-adapter-faceid-plusv2_sd15`（+ 对应 LoRA）
- `insightface` 0.7.3 + `buffalo_l` 模型
- `clip_vision` CLIP-ViT-H-14（如需）
详见 AUTOMATIC1111 + ControlNet / IP-Adapter 文档。

---

## 3. TTS 模型

- **Edge-TTS**：无需模型（云端，pip 装 `edge-tts` 即用）。
- **GPT-SoVITS**：按其仓库准备 v2 基座 + 参考音频（zero-shot 即可）。参考：https://github.com/RVC-Boss/GPT-SoVITS
- **IndexTTS**：按其仓库准备权重。参考：https://github.com/index-tts/index-tts

---

## 4. 目录速查（放到 config.json）

```json
{
  "comfy_root": "<ComfyUI 目录>",
  "sd_home":    "<sd-webui 目录>",
  "tts_home":   "<GPT-SoVITS 目录>",
  "index_home": "<IndexTTS 目录>"
}
```
