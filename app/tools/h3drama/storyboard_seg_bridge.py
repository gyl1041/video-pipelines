# -*- coding: utf-8 -*-
"""storyboard_seg_bridge.py — shuohao storyboard.json → 段级 H3 生成 spec（v4，正确路径）。

背景（2026-12-18）：旧 bridge 按「切」拆成孤立单镜，丢了台词（在 segment.h3Prompt 的 <d> 里）、
丢了人物外貌/场景锚点（frame 是给挂参考图用的），导致配音乱、人物/场景错乱、镜头碎。
本 script 按「段」生成（一段 = 一次 H3 ≤15s），prompt 直接使用 segment.h3Prompt（含逐字台词 +
[镜头 k] 切点），并把 cast 外貌 + art 场景锚点注入首帧关键帧 prompt。

用法:
  python storyboard_seg_bridge.py <storyboard.json> --outline <outline.json> --cast <cast.json>
         --art <art.json> --out <dir> [--style "..."] [--seed 77000]
产出:
  <out>/segments_spec.json   → h3_seg_run.py 直接跑
  <out>/assets_spec_seg.json → assets_batch.py 出每段首帧
  <out>/segment_prompts.md   → 人工检查用
"""
import argparse
import json
import os
import re

STYLE_DEFAULT = "末世废土国漫风格，2D 国漫半写实，电影感。"


def first_line_rewrite(prompt: str) -> str:
    """把多图对齐首行改写成单图（首帧）对齐；只保留 [镜头 k] 时间轴正文。"""
    lines = prompt.strip().splitlines()
    if not lines:
        return prompt
    head = lines[0]
    if "参考图与目标视频的对齐" in head or "How the reference pictures align" in head:
        lines[0] = "图 1（首帧）对齐目标视频 0.00 秒处。"
        return "\n".join(lines)
    return prompt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("storyboard")
    ap.add_argument("--outline", required=True)
    ap.add_argument("--cast", required=True)
    ap.add_argument("--art", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--style", default=STYLE_DEFAULT)
    ap.add_argument("--seed", type=int, default=77000)
    a = ap.parse_args()

    sb = json.load(open(a.storyboard, encoding="utf-8"))
    ol = json.load(open(a.outline, encoding="utf-8"))
    cast = json.load(open(a.cast, encoding="utf-8"))
    art = json.load(open(a.art, encoding="utf-8"))

    id2name = {c["id"]: c["name"] for c in ol.get("characters", [])}
    app_by_name = {}
    for c in cast.get("characters", []):
        p = c.get("persona") or {}
        if p.get("appearance"):
            g = p.get("gender", "")
            age = p.get("ageRange", "")
            pre = (g + "，" if g else "") + (age + "，" if age else "")
            app_by_name[c["name"]] = pre + p["appearance"]
    scenes_art = {s["id"]: s for s in art.get("scenes", [])}

    def scene_desc(scene_no):
        sid = "S%02d" % int(scene_no)
        s = scenes_art.get(sid)
        if not s:
            return ""
        parts = []
        if s.get("name"):
            parts.append("场景：%s。" % s["name"])
        anc = s.get("anchors") or []
        if anc:
            parts.append("；".join("%s（%s）" % (x.get("name", ""), x.get("desc", "")) for x in anc[:4]) + "。")
        return "".join(parts)

    aspect = sb.get("aspectRatio", "16:9")
    w, h = (480, 864) if aspect == "9:16" else (864, 480)
    kw, kh = (768, 1376) if aspect == "9:16" else (1376, 768)

    out = a.out
    os.makedirs(out, exist_ok=True)
    segments, assets, md = [], [], ["# 段级生成 spec（v4）", ""]
    idx = 0
    for ep in sb.get("episodes", []):
        for seg in ep.get("segments", []):
            idx += 1
            sid = seg["id"]
            cuts = seg.get("cuts", [])
            total = sum(float(c.get("seconds", 0)) for c in cuts)
            h3p = seg.get("h3Prompt", "")
            prompt = a.style + "\n\n" + first_line_rewrite(h3p)
            segments.append({
                "id": sid,
                "scene": "E%02d-S%s" % (ep.get("ep", 1), seg.get("sceneIndex", 1)),
                "seconds": round(total, 3),
                "size": [w, h],
                "seed": a.seed + 100 + idx,
                "first": os.path.join(out, "frames_seg", "%s_f1.png" % sid),
                "prompt": prompt,
            })
            # 首帧 prompt：style + 场景锚点 + 人物外貌 + cut.frame
            first_cut = cuts[0]
            chars = []
            for cid in first_cut.get("characters", []):
                nm = id2name.get(cid, cid)
                ap = app_by_name.get(nm)
                chars.append("%s（%s）" % (nm, ap) if ap else nm)
            fprompt = "%s %s %s %s" % (
                a.style,
                scene_desc(seg.get("sceneIndex", 1)),
                ("人物：" + "；".join(chars) + "。") if chars else "",
                first_cut.get("frame", ""),
            )
            assets.append({
                "id": "%s-f1" % sid,
                "file": "frames_seg/%s_f1.png" % sid,
                "wh": [kw, kh],
                "seed": a.seed + 5000 + idx,
                "prompt": fprompt,
            })
            md += ["## %s（%ss，%d 切，场 %s）" % (sid, total, len(cuts), seg.get("sceneIndex")),
                   "", "**首帧 prompt**：", "", "```", fprompt, "```", "",
                   "**H3 prompt**：", "", "```", prompt, "```", ""]

    json.dump(segments, open(os.path.join(out, "segments_spec.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(assets, open(os.path.join(out, "assets_spec_seg.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    open(os.path.join(out, "segment_prompts.md"), "w", encoding="utf-8").write("\n".join(md))
    print("segments:", len(segments), "assets:", len(assets), "->", out)


if __name__ == "__main__":
    main()
