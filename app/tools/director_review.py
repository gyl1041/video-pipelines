#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""导演/叙事复检（Director & Narrative Review Gate）。

在出图/出视频之前，检查「导演层」是否完整、连贯、像电影：
叙事节拍、场景圣经、导演字段、镜头语言（景别/运镜）、提示词连续性、3D 灰模、桥接/转场。
FAIL 则退出码 1，不进入 stills/i2v。

用法: python director_review.py <proj_dir>
输出: <proj>/out/director_review_report.[md|json]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))


def _has(v):
    if v is None:
        return False
    if isinstance(v, str):
        return bool(v.strip()) and v.strip().lower() not in ("n/a", "none", "null", "-")
    if isinstance(v, (list, tuple, set)):
        return len(v) > 0
    if isinstance(v, dict):
        return any(_has(x) for x in v.values())
    return True


def _size_of(sh):
    c = sh.get("camera") or {}
    s = str(sh.get("shot_size") or (c.get("size") if isinstance(c, dict) else "") or sh.get("size") or "")
    sl = s.lower()
    for k in ("大特写", "特写", "近景", "中近", "中景", "全景", "远景", "extreme close", "medium close", "medium-close", "close-up", "close", "medium", "wide", "full", "establishing"):
        if k.lower() in sl:
            return k.lower()
    return s[:12]


def _is_moving(sh):
    c = sh.get("camera") or {}
    if isinstance(c, dict):
        mv = str(c.get("move") or c.get("movement") or c.get("motion") or "")
    else:
        mv = str(c)
    mv = mv + " " + str(sh.get("camera_move") or "") + " " + str(sh.get("camera") or "")
    return bool(re.search(r"(push|推进|pan|摇|track|跟|dolly|orbit|环绕|tilt|升降|handheld|手持|move|运镜|拉|移)", mv, re.I)) and not re.search(r"\bstatic\b|静止|固定", mv, re.I)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("proj")
    args = ap.parse_args()
    proj = Path(args.proj).resolve()
    sb = json.loads((proj / "storyboard.json").read_text(encoding="utf-8"))
    shots = sb.get("shots", [])
    bible = sb.get("scene_bible") or sb.get("scenes") or {}
    checks = []

    def add(i, name, ok, detail=""):
        checks.append({"id": i, "name": name, "status": "PASS" if ok else "FAIL", "detail": detail})

    # ---- DR-01 场景圣经
    scenes = []
    for sh in shots:
        sc = sh.get("scene") or sh.get("scene_id") or "scene_01"
        if sc not in scenes:
            scenes.append(sc)
    miss = []
    for sc in scenes:
        b = bible.get(sc)
        if not isinstance(b, dict):
            miss.append(f"{sc}:missing")
            continue
        keys = [k for k in ("location", "time", "weather", "light_dir", "details", "dressing", "props", "sound", "ambience") if _has(b.get(k))]
        if len(keys) < 3:
            miss.append(f"{sc}:fields={keys}")
    add("DR-01", "场景圣经完整(location/time/weather+陈设+声音)", not miss, f"bad={miss}")

    # ---- DR-02 镜头与场景 bible 的时辰/天气一致
    bad = []
    for i, sh in enumerate(shots, 1):
        if sh.get("transition_card"):
            continue
        sc = sh.get("scene") or "scene_01"
        b = bible.get(sc) or {}
        for k in ("time", "time_of_day", "weather"):
            sv = sh.get(k)
            bv = b.get(k)
            if _has(sv) and _has(bv) and str(sv) != str(bv):
                bad.append(f"{sh.get('id', i)}.{k}:{sv}!={bv}")
    add("DR-02", "镜头时间/天气与场景一致", not bad, f"bad={bad}")

    # ---- DR-03 导演字段完整（8 字段）
    need = ("environment", "layers", "action", "expression", "camera", "dynamic_elements", "sound")
    miss_d = []
    for i, sh in enumerate(shots, 1):
        if sh.get("transition_card"):
            continue
        lacking = [k for k in need if not _has(sh.get(k))]
        if lacking:
            miss_d.append(f"{sh.get('id', i)}:{','.join(lacking)}")
    add("DR-03", "每镜导演字段完整(环境/三层/动作/表情/镜头/动态/声音)", len(miss_d) <= max(0, len([s for s in shots if not s.get('transition_card')]) // 10),
        f"lacking={miss_d[:8]}{'...' if len(miss_d) > 8 else ''}")

    # ---- DR-04 有台词镜必须有动作（动作服务台词）
    no_act = []
    for i, sh in enumerate(shots, 1):
        if sh.get("dialogue") and not _has(sh.get("action")):
            no_act.append(str(sh.get("id", i)))
    add("DR-04", "对话镜有明确动作/微动作", not no_act, f"bad={no_act}")

    # ---- DR-05 无旁白
    narr = [s.get("id") for s in shots if s.get("narration") and s.get("narration_type") not in ("inner", "inner_voice", "os")]
    add("DR-05", "无旁白", not narr, f"bad={narr}")

    # ---- DR-06 换场景桥接
    hc = []
    for s1, s2 in zip(shots, shots[1:]):
        if (s1.get("scene") or "") != (s2.get("scene") or ""):
            if not (s1.get("transition_card") or s2.get("transition_card") or s1.get("bridge") or s2.get("bridge")):
                hc.append(f"{s1.get('id')}->{s2.get('id')}")
    add("DR-06", "换场景有桥接镜/转场卡", not hc, f"hard_cuts={hc}")

    # ---- DR-07 内心话不口型
    bad = [s.get("id") for s in shots if s.get("narration_type") in ("inner", "inner_voice", "os") and s.get("lipsync")]
    add("DR-07", "内心话 lipsync=false", not bad, f"bad={bad}")

    # ---- DR-08 镜头语言：景别多样 + 至少 1 个运动镜头/场 + 不连续 3 镜同景别
    by = {}
    for sh in shots:
        if sh.get("transition_card"):
            continue
        by.setdefault(sh.get("scene") or "scene_01", []).append(sh)
    bad = []
    for sc, ss in by.items():
        sizes = [_size_of(s) for s in ss]
        moves = sum(1 for s in ss if _is_moving(s))
        if len(ss) >= 3 and len(set(sizes)) < 2:
            bad.append(f"{sc}:同一景别")
        if len(ss) >= 3 and moves == 0:
            bad.append(f"{sc}:全静止")
        for k in range(len(sizes) - 2):
            if sizes[k] and sizes[k] == sizes[k + 1] == sizes[k + 2]:
                bad.append(f"{sc}:连续3镜{sizes[k]}")
                break
    add("DR-08", "镜头语言(景别多样/每场有运动镜/无连续同景别)", not bad, f"bad={bad}")

    # ---- DR-09 时长节奏（同场不等长）
    bad = []
    for sc, ss in by.items():
        ds = [round(float(s.get("dur") or s.get("duration") or 0), 1) for s in ss if s.get("dur")]
        if len(ds) >= 3 and len(set(ds)) == 1:
            bad.append(f"{sc}:等长{ds[0]}")
    add("DR-09", "镜头时长有长短节奏", not bad, f"bad={bad}")

    # ---- DR-10 提示词连续性
    bad = []
    for i, sh in enumerate(shots, 1):
        if sh.get("transition_card"):
            continue
        if not _has(sh.get("prompt")) and not _has(sh.get("i2v_prompt")):
            bad.append(f"{sh.get('id', i)}:no-prompt")
    add("DR-10", "每镜有出图/视频提示词", not bad, f"bad={bad}")
    # 同场光线词冲突
    confl = []
    for sc, ss in by.items():
        tods = {str(s.get("time_of_day") or "") for s in ss if _has(s.get("time_of_day"))}
        if len(tods) > 1:
            confl.append(f"{sc}:{sorted(tods)}")
    add("DR-10b", "同场 prompt 时间/光线不冲突", not confl, f"bad={confl}")

    # ---- DR-11 3D 灰模 / depth
    bo = proj / "blockout.json"
    bdir = proj / "blockout"
    scene_specs = {sc: (bdir / f"{sc}.json") for sc in scenes}
    has_any_scene_spec = any(sp.exists() for sp in scene_specs.values())
    miss_sp = [sc for sc, sp in scene_specs.items() if not sp.exists()]
    bo_ok = True
    info = "no blockout.json"
    if miss_sp and has_any_scene_spec:
        bo_ok = False
        info = f"缺场景灰模={miss_sp}（应 blockout/<scene>.json）"
        add("DR-11", "3D 灰模/深度图(悬空校验/每镜 depth)", False, info)
    if miss_sp and not has_any_scene_spec and not bo.exists() and len(scenes) > 1:
        add("DR-11", "3D 灰模/深度图(悬空校验/每镜 depth)", False,
            f"多场景({scenes})但无 blockout/<scene>.json，回场无法保持空间一致")
        bo = None
    if bo is not None and bo.exists():
        try:
            import blockout as bk
            data = json.loads(bo.read_text(encoding="utf-8"))
            prob = bk.check_floating(data) if hasattr(bk, "check_floating") else []
            prims = data.get("primitives") or data.get("objects") or []
            cams = data.get("cameras") or data.get("camera") or []
            info = f"prims={len(prims)} cams={len(cams)} floating={len(prob)}"
            bo_ok = len(prims) > 0 and not prob
            # 若 blockout 存在，非卡片镜应有 depth 图
            dep = proj / "blockout"
            if dep.exists():
                miss_d = [s.get("id") for i, s in enumerate(shots, 1)
                          if not s.get("transition_card") and not (dep / f"depth-{s.get('id', f's{i:02d}')}.png").exists()]
                if miss_d:
                    bo_ok = False
                    info += f" missing_depth={len(miss_d)}"
        except Exception as e:
            bo_ok = False
            info = f"err:{e}"
    elif bo is not None:
        if has_any_scene_spec:
            info = f"scene specs={sorted(scene_specs)}"
        else:
            info = "warn: no blockout (室外/多人场景应补 3D 灰模)"
            bo_ok = False
    if not any(c["id"] == "DR-11" for c in checks):
        add("DR-11", "3D 灰模/深度图(悬空校验/每镜 depth)", bo_ok, info)

    fails = [c for c in checks if c["status"] == "FAIL"]
    ok = not fails
    out = []
    out.append("# Director & Narrative Review")
    out.append("")
    out.append(f"**结论：{'PASS' if ok else 'FAIL'}** · {len(checks)-len(fails)}/{len(checks)}")
    out.append("")
    out.append("| 编号 | 检查项 | 结果 | 详情 |")
    out.append("|---|---|---|---|")
    for c in checks:
        out.append(f"| {c['id']} | {c['name']} | {c['status']} | {str(c['detail'])[:180]} |")
    od = proj / "out"
    od.mkdir(exist_ok=True)
    (od / "director_review_report.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    (od / "director_review_report.json").write_text(json.dumps({"ok": ok, "checks": checks}, ensure_ascii=False, indent=2),
                                                    encoding="utf-8")
    print("\n".join(out))
    print("\n[director_review]", "PASS" if ok else f"FAIL ({len(fails)})")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
