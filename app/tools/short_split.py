#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
短剧拆分器（P4 前处理，句级安全切分）

把一段长文案，按“每集约 1 分钟”切成多条短视频，生成：
  * series.json（含 locations 场景表 + 空 characters）
  * 每集 shots.json 骨架（**按整句装进每集，绝不把一句话/一段台词切一半**）

【重要】
- 只在【句末标点 。！？!?… 】处断句；角色名“X：”自动识别为 speaker。
- 每集是否“剧情完整、不卡在半句”由 AI 再复核：脚本只保证句子完整，剧情节点由 AI 调。
- 控制拆几集：用 --episodes N；否则按字数自动估算。

用法:
  py tools\\short_split.py 文案.txt --name zuihouyidan --series 最后一单 [--secs 60] [--episodes auto|N]
"""
import os
import argparse
import json
import math
import re
from pathlib import Path

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
CPS = 4.2          # 中文语速：字/秒
FILL = 0.85        # 有效台词占比

SPEAKER_RE = re.compile(r'^\s*([\u4e00-\u9fa5A-Za-z0-9·]{1,8})\s*[:：]\s*(.+)$')
SENT_END = re.compile(r'(?<=[。！？!?…])')


def read_text(p):
    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            return Path(p).read_text(encoding=enc)
        except Exception:
            continue
    raise SystemExit(f"读不了文件: {p}")


def split_units(text):
    """切成 (speaker, sentence) 单元；句子完整，不切半句。"""
    units = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        m = SPEAKER_RE.match(line)
        spk, body = ("旁白", line)
        if m:
            spk = m.group(1)
            body = m.group(2).strip().strip("「」\"“”'")
        # 句末断句；若无标点整行算一句
        parts = [s.strip() for s in SENT_END.split(body) if s.strip()]
        if not parts:
            parts = [body]
        for s in parts:
            units.append((spk, s))
    return units


def unit_to_shot(spk, sent, scene):
    return {
        "speaker": spk,
        "on_screen": (None if spk == "旁白" else spk),
        "scene": scene,
        "text": sent,
        "visual": "",        # 待 AI 填英文静帧提示
        "camera": "zoomIn",
        "i2v_prompt": "",     # 待 AI 填中文运动
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("draft", help="文案 txt")
    ap.add_argument("--name", required=True, help="项目名（projects/shortdrama/<name>）")
    ap.add_argument("--series", default=None, help="片名")
    ap.add_argument("--secs", type=int, default=60, help="每集目标时长秒（默认60）")
    ap.add_argument("--episodes", default="auto", help="auto 或 集数 N")
    ap.add_argument("--out", default=str(ROOT / "projects" / "shortdrama"))
    args = ap.parse_args()

    text = read_text(args.draft)
    units = split_units(text)
    if not units:
        raise SystemExit("文案为空")
    total_chars = sum(len(u[1]) for u in units)

    chars_per_ep = max(40, int(args.secs * CPS * FILL))
    if args.episodes.isdigit():
        n_ep = max(1, int(args.episodes))
    else:
        n_ep = max(1, math.ceil(total_chars / chars_per_ep))
    target = total_chars / n_ep

    # 句级装箱：整句进集，尽量均分，绝不切句
    episodes, cur, cur_chars = [], [], 0
    for u in units:
        cur.append(u); cur_chars += len(u[1])
        if cur_chars >= target and len(episodes) < n_ep - 1:
            episodes.append(cur); cur, cur_chars = [], 0
    if cur:
        episodes.append(cur)

    proj = Path(args.out) / args.name
    series_title = args.series or args.name
    series = {
        "series": series_title, "kind": "shortdrama", "fps": 30, "gap_ms": 180,
        "narrator_voice": "edge:zh-CN-YunjianNeural",
        "style": {"base_model": "Juggernaut-XL-v9", "engine": "sdxl", "width": 1216, "height": 704,
                  "steps": 40, "cfg": 5.0, "hires_scale": 1.5, "hires_denoise": 0.45, "palette": ""},
        "locations": {"loc-1": {"env": "英文场景环境描述（rainy night apartment, dim lamp, cinematic）",
                                "seed": 204815, "palette": "冷蓝+暖光"}},
        "characters": {}
    }
    proj.mkdir(parents=True, exist_ok=True)
    (proj / "series.json").write_text(json.dumps(series, ensure_ascii=False, indent=2), encoding="utf-8")

    for ei, ep in enumerate(episodes, 1):
        shots = [unit_to_shot(spk, s, "loc-1") for (spk, s) in ep]
        ep_dir = proj / f"ep{ei:02d}"
        ep_dir.mkdir(parents=True, exist_ok=True)
        (ep_dir / "shots.json").write_text(json.dumps(
            {"series": series_title, "episode": ei, "shots": shots}, ensure_ascii=False, indent=2),
            encoding="utf-8")
        chars = sum(len(s) for _, s in ep)
        est = chars / CPS
        first = ep[0][1][:24]
        last = ep[-1][1][:24]
        print(f"[ep{ei:02d}] {len(ep)} 句 / {chars} 字 / 约 {est:.0f}s")
        print(f"         首句：{first}")
        print(f"         末句：{last}")

    print(f"\n完成：{proj}")
    print(f"共 {len(episodes)} 集，总 {total_chars} 字。")
    print("⚠️ 已保证【整句不切半】；但『每集剧情是否完整』需 AI 复核（别停在半截情节）。")
    print("\n下一步（逐步找用户确认）：")
    print("  1) AI 复核 → 列出每集『剧情梗概 + 时长』→ 让用户选【生成哪一集 / 全部】")
    print("  2) 细化 series.json：locations(每地点 env+seed+palette)、characters(外貌+ref+voice)")
    print("  3) 让用户确认【底模】和【每个角色的配音】")
    print("  4) 先出【1 张样例图】给用户确认，OK 后再: py tools\\short_drama.py <选中集>\\shots.json")


if __name__ == "__main__":
    main()
