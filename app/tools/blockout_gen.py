#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""blockout_gen.py — 由 storyboard/bible 自动生成 blockout.json（3D 灰模场景 + 每镜机位）

解决：手工摆 3D 场景容易出错（门窗悬空、机位不统一）。本工具按 scene bible 的
location 选模板（courtyard / room / stair / street），按 shot 的 shot_size/angle 推算机位，
生成 primitives + cameras，并调用 blockout.check_floating 自检（悬空即报错）。

用法:
  python app/tools/blockout_gen.py <ep_dir|storyboard.json> [--out <ep>/blockout.json] [--force]
"""
import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import blockout  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")


def log(m):
    print(f"[blockout_gen] {m}", flush=True)


def read_json(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def write_json(p, d):
    Path(p).write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


# ------------------------------------------------------------------ 场景模板
def _courtyard():
    prims = [
        {"type": "box", "min": [-6, -0.1, -8], "max": [6, 0, 8], "color": [120, 110, 95]},
        {"type": "box", "min": [-6, 0, -8.25], "max": [6, 3.2, -8], "color": [150, 110, 90]},
        {"type": "box", "min": [-6.25, 0, -8], "max": [-6, 2.2, 3], "color": [150, 110, 90]},
        {"type": "box", "min": [6, 0, -8], "max": [6.25, 2.2, 3], "color": [150, 110, 90]},
        {"type": "box", "min": [-6, 0, 3], "max": [-1.1, 2.2, 3.2], "color": [150, 110, 90]},
        {"type": "box", "min": [1.1, 0, 3], "max": [6, 2.2, 3.2], "color": [150, 110, 90]},
        # 门框：贴墙落地（z 落在墙厚 3~3.2 区间）
        {"type": "box", "min": [-1.32, 0, 2.96], "max": [-1.08, 2.45, 3.24], "color": [130, 100, 80]},
        {"type": "box", "min": [1.08, 0, 2.96], "max": [1.32, 2.45, 3.24], "color": [130, 100, 80]},
        {"type": "box", "min": [-1.32, 2.2, 2.96], "max": [1.32, 2.45, 3.24], "color": [130, 100, 80]},
        {"type": "box", "min": [-1.08, 0.02, 2.28], "max": [-1.02, 2.2, 3.0], "color": [120, 70, 60]},
        # 侧墙上的窗（贴墙）
        {"type": "box", "min": [-6.05, 1.0, -3.0], "max": [-5.95, 1.9, -1.8], "color": [90, 80, 70]},
        {"type": "box", "min": [5.95, 1.0, -3.0], "max": [6.05, 1.9, -1.8], "color": [90, 80, 70]},
        # 树：树干 box + 树冠 canopy
        {"type": "box", "min": [-2.2, 0, 2.2], "max": [-2.0, 2.6, 2.4], "color": [90, 70, 50]},
        # 院子陈设
        {"type": "box", "min": [2.2, 0, 1.4], "max": [3.4, 0.5, 2.0], "color": [120, 100, 80]},
    ]
    canopy = []
    # 树冠一簇小球（放在树干上方，投影出树叶光斑）
    import random
    rnd = random.Random(42)
    for _ in range(120):
        canopy.append([round(-2.1 + rnd.uniform(-1.0, 1.0), 3),
                       round(3.0 + rnd.uniform(0.0, 2.2), 3),
                       round(2.3 + rnd.uniform(-1.0, 1.0), 3),
                       round(rnd.uniform(0.28, 0.55), 3)])
    return prims, canopy, [0.45, 1.0, 0.35]


def _room():
    prims = [
        {"type": "box", "min": [-3, -0.1, -4], "max": [3, 0, 4], "color": [110, 100, 90]},
        {"type": "box", "min": [-3, 0, -4.2], "max": [3, 2.7, -4], "color": [140, 120, 100]},
        {"type": "box", "min": [-3.2, 0, -4], "max": [-3, 2.7, 4], "color": [140, 120, 100]},
        {"type": "box", "min": [3, 0, -4], "max": [3.2, 2.7, 4], "color": [140, 120, 100]},
        {"type": "box", "min": [-3, 0, 4], "max": [-0.9, 2.7, 4.2], "color": [140, 120, 100]},
        {"type": "box", "min": [0.9, 0, 4], "max": [3, 2.7, 4.2], "color": [140, 120, 100]},
        {"type": "box", "min": [-0.9, 2.1, 4.0], "max": [0.9, 2.7, 4.2], "color": [140, 120, 100]},
        # 窗（贴左墙）
        {"type": "box", "min": [-3.03, 0.9, -2.0], "max": [-2.97, 1.9, -0.6], "color": [90, 90, 80]},
        # 家具
        {"type": "box", "min": [1.4, 0, 0.4], "max": [2.6, 0.75, 1.0], "color": [110, 90, 70]},
        {"type": "box", "min": [-2.2, 0, 0.5], "max": [-1.2, 0.55, 1.5], "color": [110, 90, 70]},
    ]
    return prims, [], [0.3, 1.0, 0.5]


def _stair():
    prims = [
        {"type": "box", "min": [-2, -3.6, -2], "max": [2, 0.0, 4], "color": [110, 110, 110]},
        {"type": "box", "min": [-2.2, 0, -2.2], "max": [2.2, 2.8, -2], "color": [130, 130, 125]},
        {"type": "box", "min": [-2.2, 0, -2], "max": [-2, 2.8, 4], "color": [130, 130, 125]},
        {"type": "box", "min": [2, 0, -2], "max": [2.2, 2.8, 4], "color": [130, 130, 125]},
    ]
    for i in range(10):
        y0 = -3.6 + i * 0.36
        z0 = 2.2 - i * 0.36
        prims.append({"type": "box", "min": [-1.4, y0, z0], "max": [1.4, y0 + 0.36, z0 + 0.36],
                      "color": [120, 120, 120]})
    return prims, [], [0.2, 1.0, 0.4]


def _street():
    prims = [
        {"type": "box", "min": [-4, -0.1, -20], "max": [4, 0, 20], "color": [100, 100, 100]},
        {"type": "box", "min": [-6, 0, -20], "max": [-4, 4.0, 20], "color": [140, 130, 120]},
        {"type": "box", "min": [4, 0, -20], "max": [6, 4.0, 20], "color": [140, 130, 120]},
        {"type": "box", "min": [-4.05, 1.0, -6], "max": [-3.95, 2.1, -4.8], "color": [90, 85, 80]},
        {"type": "box", "min": [-4.05, 1.0, 2], "max": [-3.95, 2.1, 3.2], "color": [90, 85, 80]},
        {"type": "box", "min": [3.95, 1.0, -2], "max": [4.05, 2.1, -0.8], "color": [90, 85, 80]},
    ]
    return prims, [], [0.5, 0.9, 0.2]


TEMPLATES = {"courtyard": _courtyard, "room": _room, "stair": _stair, "street": _street}


def _pick_template(loc):
    t = str(loc or "").lower()
    for k in ("courtyard", "room", "stair", "street"):
        if k in t:
            return k
    if any(w in t for w in ("院", "庭")):
        return "courtyard"
    if any(w in t for w in ("楼梯", "走廊", "楼道")):
        return "stair"
    if any(w in t for w in ("街", "路", "巷")):
        return "street"
    return "room"


# ------------------------------------------------------------------ 机位推算
SIZE_CAM = {  # (dist, fov, look_y)
    "远": (9.0, 34, 1.2), "全": (5.6, 40, 1.25), "中": (3.6, 45, 1.35),
    "中近": (2.5, 48, 1.4), "近": (1.8, 50, 1.5), "特": (1.15, 55, 1.55),
}


def _shot_size_of(sh):
    ss = str(sh.get("shot_size") or "").strip()
    if ss in SIZE_CAM:
        return ss
    txt = " ".join(str(sh.get(k) or "") for k in ("prompt", "first_prompt", "action")).lower()
    if "wide" in txt or "establishing" in txt:
        return "远"
    if "close-up" in txt or "close up" in txt:
        return "近"
    if "medium close" in txt or "waist" in txt:
        return "中近"
    if "full shot" in txt or "full body" in txt:
        return "全"
    return "中"


def _cameras_for(shots):
    cams = {}
    for i, sh in enumerate(shots, 1):
        sid = sh.get("id") or f"s{i:02d}"
        ss = _shot_size_of(sh)
        dist, fov, look_y = SIZE_CAM[ss]
        ang = str(sh.get("angle") or sh.get("angle_en") or "").lower()
        x = 0.25 if i % 2 else -0.25
        y = 1.55
        if any(w in ang for w in ("俯", "high")):
            y = 2.3
        if any(w in ang for w in ("仰", "low")):
            y = 0.95
        if any(w in ang for w in ("过肩", "ots")):
            x = 0.9
        if any(w in ang for w in ("反打", "reverse")):
            x = -x
        z = 1.6 + dist  # 主体在 z=1.6
        look_x = 0.0
        cams[sid] = {
            "pos": [round(x, 3), round(y, 3), round(z, 3)],
            "look": [round(look_x, 3), round(look_y, 3), 1.6],
            "fov": fov,
            "w": int(sh.get("w", 832)),
            "h": int(sh.get("h", 1216)),
            "depth_near": round(max(0.5, dist - 3.0), 2),
            "depth_far": round(dist + 8.0, 2),
        }
    return cams


def generate(target, out=None, force=False):
    p = Path(target).resolve()
    ep_dir = p.parent if p.is_file() else p
    sb_p = p if p.is_file() else p / "storyboard.json"
    sb = read_json(sb_p)
    shots = sb.get("shots") or []
    scenes_raw = {}
    for cand in (ep_dir / "bible" / "scenes.json", ep_dir / "scenes.json"):
        if cand.is_file():
            scenes_raw = read_json(cand)
            break
    sc_loc = ""
    if isinstance(scenes_raw, dict) and scenes_raw:
        first = next(iter(scenes_raw.values()))
        sc_loc = first.get("location") if isinstance(first, dict) else str(first)
    if not sc_loc:
        sc_loc = str(sb.get("title") or "") + " " + " ".join(str(s.get("prompt") or s.get("first_prompt") or "") for s in shots[:3])
    tpl = _pick_template(sc_loc)
    prims, canopy, sun = TEMPLATES[tpl]()

    # 人物占位（固定两位，避免每镜构图漂移；用 depth 只锁大形）
    people = [
        (-0.7, 0, 1.6, 0.115, 1.62), (0.8, 0, 1.6, 0.11, 1.5),
    ]
    for (px, py, pz, r, hy) in people:
        prims.append({"type": "sphere", "c": [px, hy, pz], "r": r, "color": [200, 180, 160]})
        prims.append({"type": "box", "min": [px - 0.24, hy - 0.75, pz - 0.14],
                      "max": [px + 0.24, hy - 0.12, pz + 0.14], "color": [150, 140, 130]})
        prims.append({"type": "box", "min": [px - 0.18, 0, pz - 0.12],
                      "max": [px + 0.18, hy - 0.75, pz + 0.12], "color": [110, 100, 90]})

    spec = {
        "template": tpl,
        "primitives": prims,
        "sun": sun,
        "canopy": canopy,
        "cameras": _cameras_for(shots),
    }
    warn = blockout.check_floating(prims)
    if warn:
        for w in warn:
            log(f"[warn] 悬空几何: {w}")
        raise SystemExit("[blockout_gen] 模板生成了悬空几何，请修模板后再用")

    out_p = Path(out) if out else (ep_dir / "blockout.json")
    if out_p.exists() and not force:
        log(f"{out_p} 已存在（--force 覆盖）")
        return out_p
    write_json(out_p, spec)
    log(f"生成 {out_p} · 模板={tpl} · primitives={len(prims)} · cameras={len(spec['cameras'])}")
    return out_p


def main():
    ap = argparse.ArgumentParser(description="由 storyboard/bible 生成 blockout.json")
    ap.add_argument("target", help="ep 目录或 storyboard.json")
    ap.add_argument("--out", default="")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    generate(a.target, a.out or None, a.force)


if __name__ == "__main__":
    main()
