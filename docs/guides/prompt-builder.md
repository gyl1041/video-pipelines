# 提示词生成器（prompt_builder）

> 中文分镜 → 本机格式提示词（英文 `visual` + 中文 `i2v_prompt`），模板可热更新，带反馈学习。
> 位置：`tools/prompt_builder.py` + `prompt_templates.json`

---

## 为什么要有它

以前每条镜头都要手写两段提示词：
- 英文 `visual`（喂 SDXL）——格式容易漏、光向容易忘
- 中文 `i2v_prompt`（喂 Wan2.1）——容易写成"画质词堆砌"而忘了动作

生成器把**格式经验固化成模板**，人只写中文剧情，剩下的交给它。

---

## 命令

```powershell
# 单句试写（不落盘）
D:\APP\python\python.exe tools/prompt_builder.py ^
  --text "雨夜，秦禹抬头看向远处，特写，侧光，隐忍"

# 批量补全（只补缺失字段；--force 全量重写）
... prompt_builder.py --fill <项目>\ep01\shots.json --dry-run
... prompt_builder.py --fill <项目>\ep01\shots.json --apply
... prompt_builder.py --fill shots.json --apply --only 3,5,7 --force

# 反馈 → 学习 → 升版
... prompt_builder.py --feedback --shot 3 --rating 5 --add "wet hair strands, rain droplets on skin"
... prompt_builder.py --learn

# 看状态 / 自测
... prompt_builder.py --status
... prompt_builder.py --selftest
```

---

## 输入约定（shots.json）

```json
{
  "i": 3,
  "cn": "雨夜，秦禹抬头看向远处，特写，侧光，隐忍",
  "speaker": "秦禹",
  "cast": ["秦禹"],
  "scene": "loc-street",
  "move": "push_in_slow"
}
```
- `cn`（或 `desc` / `action` / `narration`）是唯一的自然语言输入
- 生成器会自动从 `series.json` 取该角色的 `appearance / wardrobe / seed` 和该场景的 `env / light / palette`
- `move` 留空则按 `camera_moves.suggest()` 自动选（A 级）

---

## 输出示例

输入：`雨夜，秦禹抬头看向远处，特写，侧光，隐忍`

**visual（英文，给 SDXL）**
```
23 year old man, Han Chinese man from northeast China, 182cm tall, short black buzzcut,
prominent brow ridge, wearing a worn faded dark charcoal wool jacket over a plain dark navy shirt,
collar edge frayed, restrained anger, jaw tight, eyes wet but steady, side light, close-up,
highly detailed skin texture, sharp focus, shallow depth of field, at rainy night street,
wet asphalt, reflections, cinematic lighting, volumetric light, film grain, anamorphic lens
```

**i2v_prompt（中文，给 Wan2.1）**
```
雨夜，秦禹抬头看向远处，雨水顺发梢滴落，缓缓抬头，镜头沿弧形轨道缓慢环绕推进，
始终锁定主体，运动柔缓有呼吸感，电影级画质，超写实细节，清晰锐利，光影层次分明，画面平稳不抖动
```

---

## 模板包结构（`prompt_templates.json`）

| 键 | 内容 |
|---|---|
| `version` / `changelog` | 版本 + 变更记录（学习时自动 +1） |
| `style_presets` | realistic / cinematic / gufeng / product 四套风格词 |
| `negatives_base` | 固定负向词 |
| `templates` | person / scene / mixed / i2v / 两套质量锚点 |
| `lexicon` | 情绪 18 · 景别 10 · 光线 17 · 环境 35 · 色调 11 · 微动作 16 |
| `rules` | 词数上限、i2v 字数、是否自动选运镜、学习注入阈值 |
| `learned` | 反馈沉淀的短语（带命中次数与均分） |

**热更新**：修改 JSON 保存即生效（脚本按 mtime 重载），不用重启、不用改代码。

### 加词只要一行
```json
"lexicon": { "emotion": { "癫狂": "manic, wild eyes, twitching smile" } }
```
下次生成就会用上。这是"越用越准"最直接的路径。

---

## 反馈学习机制

```
生成 → 出图/出片 → 你打分（1~5）+ 写下想保留的词
     → --learn 把"≥2 次、均分≥4"的短语沉淀进 learned
     → 版本号 +1，changelog 记录
     → 之后 build_visual 自动追加高置信短语（≤2 条，阈值 3 次 + 4.5 分）
```

设计上刻意**保守**：
- 短语必须**反复**被采纳（≥2 次）才沉淀
- 注入必须**高置信**（≥3 次 + 均分 ≥4.5）才生效
- 最多注入 2 条，防止模板被个别偏好污染
- 全部记录在 `prompt_feedback.jsonl`，随时可回滚

---

## 三个使用建议

1. **先跑 `--dry-run` 看 3~5 镜**，格式对了再 `--apply`
2. **不要用 `--force` 覆盖已经调好的镜头**，只补缺失字段效率最高
3. 发现某类镜头总是需要加同一个词（如"wet hair"）→ 直接加进 lexicon，比反复手写省事

---

## 与其它文档的关系

| 文档 | 管什么 |
|---|---|
| [提示词技巧速查.md](prompt-techniques.md) | 语言与公式（为什么这么写） |
| **本文** | 把公式变成可执行工具（怎么自动写） |
| [AI运镜与一致性指南.md](camera-and-consistency.md) | 运镜库 + 人物/背景一致性（拍什么） |
| [分镜脚本规范-Bible.md](storyboard-bible.md) | 片级设定书（片子的整体设计） |

---

*2026-12-11 · v1.0.0 · 模板包随反馈自动升版*
