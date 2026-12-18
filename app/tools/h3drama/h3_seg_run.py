# -*- coding: utf-8 -*-
"""h3_seg_run.py — 段级 H3 生成（一段 = 一次调用 ≤15s；prompt 用 shuohao h3Prompt）。

用法: python h3_seg_run.py <segments_spec.json> <out_dir> [only_ids] [--force]
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import h3lib

HERE = os.path.dirname(os.path.abspath(__file__))
TPL_PATH = os.path.join(HERE, "templates", "h3_i2v_api.json")


def run_one(seg, out_dir, tpl, prefix="video/h3seg"):
    t = json.loads(json.dumps(tpl))
    w, h = seg.get("size", [480, 864])
    length = h3lib.length_for(float(seg.get("seconds", 5)))
    t["15"]["inputs"].update({"prompt": seg["prompt"], "width": w, "height": h, "length": length})
    t["34"]["inputs"]["noise_seed"] = int(seg.get("seed", 123456))
    if seg.get("first"):
        up = h3lib._upload(seg["first"], "h3s_%s_f1.png" % seg["id"])
        t["20"]["inputs"]["image"] = up
        t["15"]["inputs"]["first_frame"] = ["20", 0]
    t["39"]["inputs"]["filename_prefix"] = prefix + "/" + seg["id"]
    t0 = time.time()
    pid = h3lib.submit(t)
    item = h3lib.wait(pid, timeout=7200)
    fs = h3lib.output_files(item)
    if not fs:
        raise RuntimeError("no output files: " + json.dumps(item)[:500])
    out = h3lib.fetch_output(fs[0], out_dir, seg["id"] + ".mp4")
    return out, round(time.time() - t0, 1), length


if __name__ == "__main__":
    spec = json.load(open(sys.argv[1], encoding="utf-8"))
    out_dir = sys.argv[2]
    only = sys.argv[3].split(",") if len(sys.argv) > 3 and not sys.argv[3].startswith("--") else None
    tpl = json.load(open(TPL_PATH, encoding="utf-8"))
    for seg in spec:
        if only and seg["id"] not in only:
            continue
        out = os.path.join(out_dir, seg["id"] + ".mp4")
        if os.path.exists(out) and os.path.getsize(out) > 100000 and "--force" not in sys.argv:
            print("[skip]", seg["id"], out, flush=True)
            continue
        p, sec, length = run_one(seg, out_dir, tpl)
        print("[ok]", seg["id"], sec, "s len", length, "->", p, flush=True)
