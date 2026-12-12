#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
改编质检：检查 shots.json 的「二次加工」质量（节奏 / 重点 / 对话压缩 / 镜头配额）

不做逐句搬运：短剧和小说推文必须经过改编再进流水线。本工具在写完
shots.json 后、跑 TTS 之前做一次结构性体检，防止：
- 台词太长（一句超过 30 字，TTS 出来 7 秒还没换镜）
- 平铺直叙（连续同场景、无特写、无重点）
- 节奏失衡（前 10 秒没有钩子、中段拖沓、结尾没有落点）
- 镜头过少/过多（60 秒剧集应为 12~20 镜）

用法：
    D:\\APP\\python\\python.exe tools\\adapt_check.py <ep01>/shots.json
    ... adapt_check.py <video.json> --json
    ... adapt_check.py shots.json --strict     # 有硬伤时 exit 1（流水线可用）

字段约定（可选，缺省也能跑）：
    shot_size: wide | medium | medium_close | close | extreme_close | macro | ots
    emphasis:  true            # 本镜是重点/情绪点（默认按特写算）
    pace:      fast | normal | slow
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

CPS = 4.2  # 中文口播 ~4.2 字/秒（与流水线估算一致）
DEFAULT_GAP = 180  # ms

CLOSE_KEYS = {"close", "close-up", "closeup", "medium_close", "extreme_close", "macro", "大特写", "特写", "近景", "中近景"}
WIDE_KEYS = {"wide", "extreme_wide", "full", "远景", "全景", "大全景"}
SHOT_KEYS = CLOSE_KEYS | WIDE_KEYS | {"medium", "中景", "ots", "过肩"}


def load(path: Path):
    d = json.loads(path.read_text(encoding="utf-8-sig"))
    if "shots" in d:
        return d["shots"], d
    return d.get("scenes", []), d


def text_of(sh: dict) -> str:
    return str(sh.get("text") or sh.get("cn") or sh.get("narration") or "")


def shot_size(sh: dict) -> str:
    s = (sh.get("shot_size") or "").strip().lower()
    if s in SHOT_KEYS:
        return s
    v = (sh.get("visual") or "").lower()
    for k in ("extreme close-up", "close-up", "medium close-up", "macro", "wide", "full shot", "over-the-shoulder"):
        if k in v:
            return k
    return ""


def is_close(sh: dict) -> bool:
    if sh.get("emphasis"):
        return True
    s = shot_size(sh)
    return s in CLOSE_KEYS or s in {"close-up", "medium close-up", "extreme close-up", "macro"}


def estimate(shots, gap_ms):
    durs = []
    for sh in shots:
        t = text_of(sh)
        dur = max(0.8, len(re.sub(r"[^\w\u4e00-\u9fff]", "", t)) / CPS)
        durs.append(dur)
    total = sum(durs) + gap_ms / 1000.0 * max(0, len(shots) - 1)
    return durs, total


def main():
    ap = argparse.ArgumentParser(description="短剧/推文改编质量检查")
    ap.add_argument("shots", help="shots.json 或 video.json")
    ap.add_argument("--gap", type=int, default=0, help="镜间空隙 ms（默认读 video.json 或 180）")
    ap.add_argument("--target", type=float, default=60.0, help="目标时长秒（默认 60）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--strict", action="store_true", help="有 ERROR 时退出码 1")
    args = ap.parse_args()

    p = Path(args.shots)
    shots, cfg = load(p)
    gap = args.gap or int(cfg.get("gap_ms") or DEFAULT_GAP)
    target = args.target
    for d in (p.parent / "video.json", p):
        if d.exists() and d.suffix == ".json" and d != p:
            try:
                v = json.loads(d.read_text(encoding="utf-8-sig"))
                target = target or v.get("target_seconds") or target
            except Exception:
                pass

    durs, total = estimate(shots, gap)
    n = len(shots)
    lens = [len(re.sub(r"\s", "", text_of(s))) for s in shots]
    closes = [i for i, s in enumerate(shots, 1) if is_close(s)]
    emphasis = [i for i, s in enumerate(shots, 1) if s.get("emphasis")]
    scenes = [s.get("scene") or "" for s in shots]
    scene_changes = sum(1 for i in range(1, n) if scenes[i] != scenes[i - 1])
    same_run = 0
    max_same = 0
    for i in range(1, n):
        if scenes[i] == scenes[i - 1] and scenes[i]:
            same_run += 1
            max_same = max(max_same, same_run + 1)
        else:
            same_run = 0

    errors, warns, tips = [], [], []

    # 1) 镜头数
    lo, hi = max(8, int(target / 6)), int(target / 2.5)
    if n < lo:
        errors.append(f"镜头太少：{n} 镜，{target:g}s 目标至少 {lo} 镜（现在每镜平均 {total/max(1,n):.1f}s，会拖）")
    elif n > hi:
        warns.append(f"镜头偏多：{n} 镜，{target:g}s 建议 ≤{hi} 镜（平均 {total/max(1,n):.1f}s/镜，切太碎）")

    # 2) 台词长度
    long_lines = [(i, l) for i, l in enumerate(lens, 1) if l > 30]
    hard_long = [(i, l) for i, l in long_lines if l > 40]
    if hard_long:
        errors.append("台词过长（>40 字）：" + "、".join(f"镜{i}({l}字)" for i, l in hard_long[:6]))
    elif long_lines:
        warns.append("台词偏长（>30 字）：" + "、".join(f"镜{i}({l}字)" for i, l in long_lines[:6]))

    # 3) 特写/重点配额
    ratio = len(closes) / max(1, n)
    if ratio < 0.18:
        errors.append(f"特写/重点太少：{len(closes)}/{n}（{ratio:.0%}），要有重点，建议 20%~40%")
    elif ratio > 0.55:
        warns.append(f"特写过密：{ratio:.0%}，容易失去空间关系，建议 20%~40%")
    if not emphasis:
        warns.append("没有任何 emphasis 标记：建议至少标 2~4 个情绪/转折重点镜")

    # 4) 连续同场景
    if max_same >= 5:
        warns.append(f"连续 {max_same} 镜同场景，画面会闷，建议插入反应镜/空镜/道具特写")

    # 5) 开头钩子
    if n:
        first = shots[0]
        if lens[0] > 28:
            warns.append(f"首镜台词 {lens[0]} 字，前 3 秒抓不住人；钩子句建议 ≤ 20 字")
        if durs[0] > 5.0:
            warns.append(f"首镜 {durs[0]:.1f}s，开场太长；建议 ≤ 4s 先给冲突/悬念")

    # 6) 节奏曲线（按累计时间分块，看是否全程一个强度）
    blocks = max(1, int(round(total / 10)))
    block_chars = [0] * blocks
    t = 0.0
    for i, (sh, d) in enumerate(zip(shots, durs)):
        b = min(blocks - 1, int(t / 10))
        block_chars[b] += lens[i]
        t += d + gap / 1000.0
    vals = [x for x in block_chars if x > 0]
    if vals and max(vals) > 0 and min(vals) >= max(vals) * 0.85:
        warns.append("节奏太平：每 10 秒台词量几乎一样，建议设计 快→慢→快 的起伏")
    if vals and max(vals) < 18:
        warns.append("信息密度偏低：有 10 秒段落台词不足 18 字，考虑合并或删镜")

    # 7) 结尾落点
    if n and not emphasis[-1:] and not is_close(shots[-1]):
        tips.append("末镜既不是特写也没标重点，结尾容易泄气；建议留一个定格/道具/表情特写")

    # 8) 不适合视频的内容
    bad = []
    for i, sh in enumerate(shots, 1):
        t = text_of(sh)
        if re.search(r"(他心想|心里想|回忆起|多年以后|据说|传说中)", t):
            bad.append(i)
    if bad:
        tips.append("镜" + "、".join(map(str, bad)) + " 是心理/背景叙述，建议改成画外音、视觉隐喻或删掉")

    report = {
        "file": str(p),
        "shots": n,
        "target_seconds": target,
        "estimated_seconds": round(total, 2),
        "avg_shot_seconds": round(total / max(1, n), 2),
        "closeup_ratio": round(ratio, 3),
        "emphasis_shots": emphasis,
        "scene_changes": scene_changes,
        "max_same_scene_run": max_same,
        "errors": errors,
        "warnings": warns,
        "tips": tips,
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"=== 改编质检：{p.name} ===")
        print(f"镜头 {n} · 预计 {total:.1f}s（目标 {target:g}s）· 平均 {total/max(1,n):.1f}s/镜")
        print(f"特写/重点 {len(closes)}（{ratio:.0%}）· 换场 {scene_changes} 次 · 最长同场景 {max_same} 镜")
        for tag, items in (("ERROR", errors), ("WARN", warns), ("TIP", tips)):
            for x in items:
                print(f"  [{tag}] {x}")
        if not (errors or warns or tips):
            print("  ✅ 节奏、重点、台词长度都在合理区间")

    if args.strict and errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
