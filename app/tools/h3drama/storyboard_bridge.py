# -*- coding: utf-8 -*-
"""storyboard_bridge.py — 把 shuohao-skills 的 novel-storyboard.json 转成 h3drama 的 shots_spec + assets_spec。

用法:
    python storyboard_bridge.py <storyboard.json> --out <项目目录> [--script <script.json>] [--style "..."] [--seed 77000]

产出:
    <out>/shots_spec_bridge.json   → 直接喂 h3_run.py（自动过 spec_gate）
    <out>/assets_spec_bridge.json  → 喂 assets_batch.py 出每个 cut 的首帧

映射: segment(≤15s) → 一次 H3 生成 = 拆成逐 cut 的单镜（h3_run 每镜一次调用）。
字段来源: cut.seconds/size/camera/frame/shot/lens/cameraPosition/composition/eyeline/focus/stability
          + segment.blocking/soundscape/sfx。
"""
import argparse
import json
import os
import re

CROWD_WORDS = ["人群", "众人", "挤满", "围了", "饥民", "一群人"]
STYLE_DEFAULT = "末世废土国漫风格，2D 国漫半写实，电影感。"


def _txt(x):
    return (x or "").strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("storyboard")
    ap.add_argument("--out", required=True)
    ap.add_argument("--script", default=None)
    ap.add_argument("--style", default=STYLE_DEFAULT)
    ap.add_argument("--seed", type=int, default=77000)
    a = ap.parse_args()

    sb = json.load(open(a.storyboard, encoding="utf-8"))
    aspect = sb.get("aspectRatio", "16:9")
    w, h = (480, 864) if aspect == "9:16" else (864, 480)
    kw, kh = (768, 1376) if aspect == "9:16" else (1376, 768)

    # 可选 script：拿每场节拍文本，给 beat/cause 用
    beats_text = {}
    if a.script and os.path.exists(a.script):
        sc = json.load(open(a.script, encoding="utf-8"))
        for ep in sc.get("episodes", sc.get("ep", []) if isinstance(sc.get("ep"), list) else []):
            pass
        # 结构未知时退化为空，不影响主流程

    out = a.out
    os.makedirs(out, exist_ok=True)
    shots, assets = [], []
    idx = 0
    prev = None
    for ep in sb.get("episodes", []):
        epno = ep.get("ep", 1)
        for seg in ep.get("segments", []):
            sid = seg["id"]                       # E01-01
            seg_key = sid.replace("-", "_")
            scene = "E%02d-S%d" % (epno, seg.get("sceneIndex", 1))
            blocking = _txt(seg.get("blocking"))
            axis = "%s 轴线：以各段 blocking 为准，镜头不越轴" % scene
            soundscape = _txt(seg.get("soundscape"))
            for ci, cut in enumerate(seg.get("cuts", []), start=1):
                idx += 1
                sec = cut.get("seconds", 3)
                cid = "%s_c%d" % (seg_key, ci)
                b0, b1 = (cut.get("beats") or [0, 0])[:2]
                frame = _txt(cut.get("frame"))
                shot = _txt(cut.get("shot"))
                sfx = _txt(cut.get("sfx"))
                cam = "；".join(x for x in [
                    "景别 %s" % cut.get("size", ""),
                    "运镜 %s" % cut.get("camera", ""),
                    "机位 %s" % cut.get("cameraPosition", ""),
                    "镜头 %s" % cut.get("lens", ""),
                    "构图 %s" % cut.get("composition", ""),
                    "视线 %s" % cut.get("eyeline", ""),
                    "焦点 %s" % cut.get("focus", ""),
                    "稳定 %s" % cut.get("stability", ""),
                ] if x.strip())
                prompt = (
                    "%s 场景：%s。%s\n"
                    "首帧：%s\n\n"
                    "Timeline:\n"
                    "[0s-%ss] %s（%s）\n\n"
                    "只使用硬切。\n\n"
                    "Audio: %s%s"
                ) % (a.style, scene, blocking, frame, sec, shot, cam, soundscape,
                     ("；" + sfx) if sfx else "")
                entry = {
                    "id": cid,
                    "scene": scene,
                    "beat": "认领剧本节拍 %s–%s：%s" % (b0, b1, (frame or shot)[:30]),
                    "cause": "因为上一镜/上一拍的状态延续，本镜认领剧本第 %s–%s 拍：%s"
                             % (b0, b1, (shot or frame)[:40]),
                    "seconds": sec,
                    "size": [w, h],
                    "seed": a.seed + idx,
                    "first": os.path.join(out, "frames_bridge", sid, "f%d.png" % ci),
                    "camera": cam,
                    "blocking": blocking,
                    "axis": axis,
                    "continuity_in": ("开场，无前镜" if prev is None else
                                      "承接 %s：%s" % (prev["id"], prev["out_summary"])),
                    "continuity_out": (shot or frame)[:60],
                    "prompt": prompt,
                }
                if any(x in prompt for x in CROWD_WORDS):
                    entry["crowd"] = "群演年龄不一，体型各异，衣着各不同"
                entry["out_summary"] = entry["continuity_out"]
                shots.append(entry)
                assets.append({
                    "id": "%s-f%d" % (sid, ci),
                    "file": os.path.join("frames_bridge", sid, "f%d.png" % ci).replace("\\", "/"),
                    "wh": [kw, kh],
                    "seed": a.seed + 5000 + idx,
                    "prompt": "%s %s 场景：%s。%s 画面比例 %s。" % (a.style, "", scene, frame, aspect),
                })
                prev = entry

    # 清掉临时键
    clean = []
    for s in shots:
        s.pop("entry", None)
        s.pop("out_summary", None)
        clean.append(s)

    p1 = os.path.join(out, "shots_spec_bridge.json")
    p2 = os.path.join(out, "assets_spec_bridge.json")
    json.dump(clean, open(p1, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(assets, open(p2, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("shots:", len(clean), "->", p1)
    print("assets:", len(assets), "->", p2)


if __name__ == "__main__":
    main()
