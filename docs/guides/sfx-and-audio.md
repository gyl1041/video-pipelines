# 环境音 / 拟音 / BGM（sfx_mix）

> 解决「成片只有人声、没有环境声」的问题。纯本地、无需 GPU、无需联网素材。
> 脚本：`tools/sfx_mix.py` · 音效库：`E:\AI\assets\sfx\` · 计划：`<项目>/ep01/sfx.json`

## 一、三层声音

| 层 | 字段 | 作用 | 默认音量 |
|---|---|---|---|
| 环境床 ambience | `ambience[]` | 雨/风/城市/室内底噪，循环铺满全片，首尾淡入淡出 | -22 ~ -28 dB |
| 事件音 events | `events[]` | 脚步、枪声、开门、挥动、心跳，按秒叠加 | -8 ~ -16 dB |
| BGM | `bgm` | 可选配乐，循环 + 对白自动闪避（sidechaincompress） | -24 ~ -30 dB |

最终统一 `loudnorm I=-16 LUFS / TP=-1.5 dBTP`，不改变人声轨。

## 二、sfx.json

```json
{
  "ambience": [
    {"type": "rain", "gain_db": -24, "fade_ms": 1500},
    {"type": "wind", "gain_db": -26, "fade_ms": 2000}
  ],
  "events": [
    {"type": "footsteps", "start": 3.2, "gain_db": -16},
    {"type": "gunshot",   "start": 12.5, "gain_db": -8}
  ],
  "bgm": {"file": "bgm/tense.mp3", "gain_db": -26, "duck": true, "loop": true, "fade_ms": 800}
}
```

- `type` 见 `sfx_mix.py --list`；也可直接写 `"file": "相对/绝对路径"`。
- `start` 单位秒（相对成片）。
- `bgm` 可省略；不写则只有人声 + 环境床。

## 三、内置音效（程序化合成，首次自动生成）

| 类型 | 说明 |
|---|---|
| rain | 雨（密集 + 雨幕起伏 + 零星雨滴） |
| wind | 风（低频呼啸 + 阵风） |
| city | 城市底噪（车流/嗡鸣） |
| room | 室内底噪（空调/空间感） |
| street | 街道（城市 + 零星脚步） |
| footsteps | 连续脚步（0.55s 一步） |
| gunshot | 单发枪声（爆裂 + 低频冲击） |
| door | 开门/关门（两下闷响） |
| whoosh | 挥动/闪避/转场风声 |
| heartbeat | 心跳（紧张双跳） |
| pad | 低频和弦氛围垫 |

想要更真实：把素材放到 `E:\AI\assets\sfx\library\<类型>.wav|mp3`，**同名优先**，无需改代码。

## 四、接入流水线

### P4 短剧（默认自动）
```powershell
# --stage all 时自动在 render 后跑 sfx（没有 sfx.json 会按台词/场景 --auto 生成）
... short_drama.py <ep01>/shots.json --stage all
# 只重混
... short_drama.py <ep01>/shots.json --stage sfx
# 指定计划 / 关闭
... short_drama.py <ep01>/shots.json --stage sfx --sfx-plan sfx.json
... short_drama.py <ep01>/shots.json --stage all --no-sfx
```

### P1 / P2 / P3（make_video 自动）
- `<项目>/sfx.json` 存在即自动混；
- 或在 `video.json` 顶层写 `"sfx": {...}` / `"sfx": "sfx.json"`；
- 关闭：`make_video.py ... --no-sfx`。

### 单独处理一个成片
```powershell
... sfx_mix.py out\final.mp4 --plan sfx.json --out out\final-sfx.mp4
... sfx_mix.py out\final.mp4 --plan sfx.json --in-place
```

## 五、自动计划（--auto）

按台词 / `i2v_prompt` / `visual` / `series.locations.env` 关键词匹配：

- 场景：雨、风、雪、城市、街道、室内
- 事件：脚步、枪声、门、挥动/闪避、心跳
- 悬疑/惊悚/雨夜 → 追加低音量 `pad` 氛围垫

生成后仍是普通 `sfx.json`，**可以手改**——自动只是起点，最终以人工听感为准。

事件时间优先取 `out/props.json` 的 `audioStartFrame`（retime/overlap 后的唯一真值），没有才退回 `cues.json`；越界事件自动丢弃。

## 六、注意

- 不要把人声混进 ambience；人声轨保持原样，只叠床。
- BGM 默认 `duck: true`，对白一响自动压低，避免盖字。
- 无 GPU 占用，可与渲染并行；建议放在 render 之后、QC 之前。
- 自检：`ffprobe` 看音轨时长；`volumedetect` 看整体电平（一般 -20 ~ -16 dB mean）。
