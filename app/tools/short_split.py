#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
短剧拆分器（P4 前处理）：把一段长文案，按“每集约 1 分钟”自动切成多集短视频，
并生成 **场景表(locations)** 骨架 + 每集的 shots.json 骨架，供 AI 再细化成人话分镜。

为什么需要它：
  * 用户给一长段文案 → 要拆成多条独立小短剧（每条自身连贯、有起承转合）。
  * “背景要连贯、同一场景跨镜头保持一致” → 用 locations 登记每个场景的环境描述+固定 seed，
    同场景的镜头在出图时套同一 env 前缀 + 同一 seed（short_drama 会读取并应用）。

本工具只做**机械切分**（按段落/字数），语义连贯与场景识别由 AI（skill 步骤）二次加工：
  - 会尽量在段落边界断开，保证每条不断章取义；
  - 角色名识别：形如 “秦禹：⋯⋯” / “秦禹:「⋯⋯」” 的行自动拆成 speaker+text。

用法:
  py tools\\short_split.py 文案.txt --name zuihouyidan --series 最后一单 [--secs 60] [--episodes auto|N]
"""
import argparse
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CPS = 4.2          # 中文语速：字/秒
FILL = 0.85        # 有效台词占时长比例（其余给停顿/镜头）

SPEAKER_RE = re.compile(r'^\s*([\u4e00-\u9fa5A-Za-z0-9·]{1,8})\s*[:：]\s*(.+)$')


def read_text(p):
    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            return Path(p).read_text(encoding=enc)
        except Exception:
            continue
    raise SystemExit(f"读不了文件: {p}")


def split_paragraphs(text):
    # 按空行/换行切段，去掉纯空白
    parts = re.split(r'\n\s*\n|\r?\n', text)
    return [p.strip() for p in parts if p.strip()]


def para_to_shot(para, idx, scene):
    """一段文本 -> 一条 shot 骨架（含角色名拆分）。"""
    speaker, txt = "旁白", para
    m = SPEAKER_RE.match(para)
    if m:
        speaker, txt = m.group(1), m.group(2).strip().strip("「」\"“”'")
    return {
        "speaker": speaker,
        "on_screen": (None if speaker == "旁白" else speaker),
        "scene": scene,
        "text": txt,
        "visual": "",          # 待 AI 填英文静帧提示
        "camera": "zoomIn",
        "i2v_prompt": "",       # 待 AI 填中文运动
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("draft", help="文案 txt")
    ap.add_argument("--name", required=True, help="项目名（目录 projects/shortdrama/<name>）")
    ap.add_argument("--series", default=None, help="片名（写进 series.json）")
    ap.add_argument("--secs", type=int, default=60, help="每集目标时长秒（默认60）")
    ap.add_argument("--episodes", default="auto", help="auto 或 指定集数 N")
    ap.add_argument("--out", default=str(ROOT / "projects" / "shortdrama"))
    args = ap.parse_args()

    text = read_text(args.draft)
    paras = split_paragraphs(text)
    if not paras:
        raise SystemExit("文案为空")
    total_chars = sum(len(p) for p in paras)

    chars_per_ep = max(40, int(args.secs * CPS * FILL))
    if args.episodes.isdigit():
        n_ep = int(args.episodes)
    else:
        n_ep = max(1, math.ceil(total_chars / chars_per_ep))
    # 均匀装填，保持在段落边界
    target = total_chars / n_ep

    episodes, cur, cur_chars = [], [], 0
    for p in paras:
        cur.append(p); cur_chars += len(p)
        if cur_chars >= target and len(episodes) < n_ep - 1:
            episodes.append(cur); cur, cur_chars = [], 0
    if cur:
        episodes.append(cur)

    proj = Path(args.out) / args.name
    series_title = args.series or args.name
    # 场景表骨架：先给 1 个默认地点，AI 再按剧情拆/补
    locations = {
        "loc-1": {
            "env": "英文场景环境描述（如 rainy night apartment interior, dim warm lamp, cinematic）",
            "seed": 204815,
            "palette": "色调（如 冷蓝+暖黄）"
        }
    }
    series = {
        "series": series_title,
        "kind": "shortdrama",
        "fps": 30,
        "gap_ms": 180,
        "narrator_voice": "edge:zh-CN-YunjianNeural",
        "style": {"base_model": "Juggernaut-XL-v9", "engine": "sdxl", "width": 1216, "height": 704,
                  "steps": 40, "cfg": 5.0, "hires_scale": 1.5, "hires_denoise": 0.45, "palette": ""},
        "locations": locations,
        "characters": {}
    }
    (proj).mkdir(parents=True, exist_ok=True)
    (proj / "series.json").write_text(json.dumps(series, ensure_ascii=False, indent=2), encoding="utf-8")

    for ei, ep in enumerate(episodes, 1):
        shots = [para_to_shot(p, i, "loc-1") for i, p in enumerate(ep)]
        ep_dir = proj / f"ep{ei:02d}"
        ep_dir.mkdir(parents=True, exist_ok=True)
        (ep_dir / "shots.json").write_text(json.dumps(
            {"series": series_title, "episode": ei, "shots": shots}, ensure_ascii=False, indent=2),
            encoding="utf-8")
        est = sum(len(p) for p in ep) / CPS
        print(f"[ep{ei:02d}] {len(ep)} 段 / {sum(len(p) for p in ep)} 字 / 约 {est:.0f}s")

    print(f"\n完成：{proj}")
    print(f"共 {len(episodes)} 集，总 {total_chars} 字。")
    print("下一步（AI 必做）：")
    print("  1) 细化 series.json 的 locations（每换一个地点加一条，写 env+seed+palette）")
    print("  2) 每集 shots.json：把段落拆成 ≤5s/镜、补 visual(英文)+i2v_prompt(中文)+scene 标签")
    print("  3) 每集跑: py tools\\short_drama.py <ep\\shots.json>")


if __name__ == "__main__":
    main()
