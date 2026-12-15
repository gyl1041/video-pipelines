# 3D 灰模 → 同一空间多机位 + 光影控制

> 2026-12-16。目标：解决专业 AI 短剧里「同一场景多个机位却像跨地拍」「人物说话时没有光斑/明暗跟动」两类问题。

## 一句话
**先锁死三维空间，只换机位相机**，把几何（深度/法线）与光照（受光图）交给 SDXL + ControlNet 约束，再在后期叠加 gobo 光斑。

## 为什么需要 3D 灰模

纯 txt2img 每镜独立采样，同一楼梯间/小院会被生成成几个不同空间（实测灰度均差 30~49/255），硬切在一起必然割裂。IP-Adapter Plus 只能锁「风格/材质」，**保不住建筑几何**。要真正「同一空间不同视角」，必须施加三维几何约束。

## 工具：`app/tools/blockout.py`

纯 numpy 渲染，无第三方 3D 依赖。输入 `blockout.json`，输出每镜 4 张图。

### 输入 `blockout.json`
```json
{
  "primitives": [
    {"type": "box",    "min": [-1.5, -0.1, -8], "max": [1.5, 0, 8], "color": [150,150,150]},
    {"type": "sphere", "c": [-0.8, 1.6, 1.6], "r": 0.115}
  ],
  "sun":    [0.45, 1.0, 0.35],
  "canopy": [[-1.2, 4.1, 0.42, 0.4], [-1.1, 3.9, 0.5, 0.35], "... 一簇小球 ..."],
  "cameras": {
    "s01": {"pos": [0.3, 1.5, 5.4], "look": [0.05, 1.35, 1.3], "fov": 46, "w": 832, "h": 1216}
  }
}
```
- 人物占位 = 头球 + 颈球 + 肩球 + 躯干/四肢 box。
- `sun` = 指向太阳的单位向量（定死光照方向，所有机位一致）。
- `canopy` = 树冠小球簇，投影出树叶光斑（gobo）。

### 输出（每镜）
| 文件 | 用途 |
|---|---|
| `depth-XX.png` | 近白远黑，喂 ControlNet-depth |
| `normal-XX.png` | 法线（+X→R +Y→G +Z→B），可选后续法线 ControlNet |
| `light-XX.png` | 受光图（太阳 + 树冠投影），后期叠加 gobo |
| `previz-XX.png` | 光照着色预览，人工核对机位/构图 |

```bash
python app/tools/blockout.py <ep>/blockout.json --out <ep>/blockout
```

⚠️ 深度按帧内 2%~98% 拉伸（近白远黑）；不要用固定 far 归一，否则全图近白、对比度归零，ControlNet 失效。

## 关键帧：SDXL + ControlNet-depth + FaceID

- 写实底模用 **Juggernaut-XL**（SDXL）。`majicMIX realistic` 是 SD1.5，拉到 832×1216 必出塑料感。
- `make_keyframes.py` 已支持 `--control depth <img>`；`pro_local.py` 的 `depth_txt2img` 组合 ControlNet-depth + IP-Adapter FaceID + 可选场景母版（`scene_ref` → IP-Adapter Plus style transfer）。

### 🔴 `cn_strength` 默认 0.5，别调高
粗灰模的 depth 在 0.7+ 会被 SDXL 当成「球/石块/墙体雕塑」，人物反而消失；0.45~0.55 时 depth 只锁构图/背景结构，人物交给 prompt + FaceID。实测：0.85 → 墙面圆雕；0.45 → 正常人物。

### 模型
`controlnet-depth-sdxl-1.0.safetensors`（2.5GB fp16，放 `models/controlnet/`）。
- 下载源：ModelScope `AI-ModelScope/controlnet-depth-sdxl-1.0` 的 **`.fp16.safetensors`**（hf-mirror 易 429；ModelScope 主文件 5GB 且 header 与文件大小不符，务必用 `.fp16`）。

## 光影：gobo 光斑叠加（编辑阶段）
- `stage_blockout` 把每镜 `light-XX.png` 写进 storyboard 的 `light` 字段。
- `stage_edit` 检测到 `light` 且 `gobo!=false`：受光图 remap 到 0.62~1.0 → **multiply** 叠加到该镜片段（光斑随空间/机位一致）。
- 树冠 `canopy` 投影出真实树叶光斑；太阳方位 `sun` 定死，光照方向所有机位一致。

## 同期修的三个硬 bug
1. **口型提前 120ms**：lipsync 镜 `voice_at=0`（嘴/声/字幕对齐）；旁白镜才 0.12。
2. **i2v 提示词闭口**：不写「张着嘴喊/lips moving」，嘴型交给 LatentSync。
3. **连续 room tone**：整条时间线低频 room tone + 50Hz 电嗡，消除分段拼接感。

## 多角色同镜不乱（本地 8G 现实）
Wan2.2 5B 无多主体参考 → 只能地区提示（Attention Couple）或分层合成。复杂打斗/物理落地/真实影子跟动需云端大模型（Kling/Seedance）或 2D 骨骼（Live2D/Spine）。
