#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""prompt_builder.py —— 中文分镜 → 本机格式提示词（英文 visual + 中文 i2v）

模板数据在 prompt_templates.json（可热更新，改完立即生效，不用重启）。
支持反馈学习：打分 → 沉淀 → 自动升版本。

用法
----
# 单句试写（只看结果）
python prompt_builder.py --text "雨夜，女主站在街头，抬头看向路灯，特写，侧光，冷漠"

# 批量补全 shots.json（缺 visual/i2v_prompt 的镜头）
python prompt_builder.py --fill E:\\AI\\projects\\shortdrama\\<项目>\\ep01\\shots.json --dry-run
python prompt_builder.py --fill ... --apply

# 反馈（rating 1~5；add 是你手动加的、希望被记住的词）
python prompt_builder.py --feedback --shot 3 --rating 5 --add "wet hair strands, rain droplets on skin"

# 用反馈更新模板包（升版本 + 自动加词）
python prompt_builder.py --learn

# 看模板包状态
python prompt_builder.py --status
"""
import argparse
import io
import json
import os
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import camera_moves as cm
except Exception:
    cm = None

_TOOLS = Path(__file__).resolve().parent
PACK_PATH = Path(os.environ.get("PROMPT_PACK") or (_TOOLS / "prompt_templates.json"))
FEEDBACK_PATH = Path(os.environ.get("PROMPT_FEEDBACK") or (_TOOLS / "prompt_feedback.jsonl"))

_cache = {"mtime": 0, "pack": None}


def pack() -> dict:
    m = PACK_PATH.stat().st_mtime
    if m != _cache["mtime"]:
        _cache["pack"] = json.loads(PACK_PATH.read_text(encoding="utf-8"))
        _cache["mtime"] = m
    return _cache["pack"]


def save_pack(p: dict):
    p["updated"] = time.strftime("%Y-%m-%d")
    PACK_PATH.write_text(json.dumps(p, ensure_ascii=False, indent=2), encoding="utf-8")
    _cache["mtime"] = 0


# ---------- 解析 ----------

def pick(table: str, text: str):
    """在词表里找第一个出现在文本里的键，返回 (中文键, 英文值) 或 (None, None)。"""
    lex = pack()["lexicon"].get(table, {})
    for k, v in lex.items():
        if k in text:
            return k, v
    return None, None


def pick_all(table: str, text: str):
    lex = pack()["lexicon"].get(table, {})
    return [(k, v) for k, v in lex.items() if k in text]


def parse(text: str, cast: list = None, location: dict = None) -> dict:
    """把中文分镜句子解析成槽位。"""
    shot_k, shot_v = pick("shot", text)
    light_k, light_v = pick("light", text)
    env_k, env_v = pick("env", text)
    pal_k, pal_v = pick("palette", text)
    emo = [v for _k, v in pick_all("emotion", text)]
    mic = [v for _k, v in pick_all("micro", text)]

    if location:
        env_v = location.get("env") or env_v or "interior"
        light_v = location.get("light") or light_v or "soft"
        pal_v = location.get("palette") or pal_v

    return {
        "shot": shot_v or "medium shot",
        "light": light_v or "soft",
        "env": env_v or "",
        "palette": pal_v or "",
        "emotions": emo,
        "micro": mic,
        "shot_cn": shot_k,
        "raw": text,
        "cast": cast or [],
    }


# ---------- 生成 ----------

def _dedupe_join(parts):
    out, seen = [], set()
    for p in parts:
        p = (p or "").strip().strip(",")
        if not p:
            continue
        key = p.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(p)
    return ", ".join(out)


def _norm_light(v: str) -> str:
    v = (v or "soft").strip()
    return v[:-5].strip() if v.lower().endswith("light") and len(v) > 6 else v


def clean_action(text: str) -> str:
    """从中文句子里去掉"景别/光线/情绪"这类不属于动作的词，留给 visual。"""
    p = pack()
    out = text
    for table in ("shot", "light", "palette", "emotion"):
        for k in p["lexicon"].get(table, {}):
            if len(k) >= 2:
                out = out.replace(k, "，")
    out = re.sub(r"[，,]{2,}", "，", out).strip("，, 。\s")
    return out


def pick_micro(s: dict, has_cast: bool):
    p = pack()
    mic = list(s["micro"])
    if not mic:
        pool = ["发丝与衣角轻微浮动", "眼神缓慢聚焦", "胸口轻微起伏"] if has_cast else \
               ["雾气缓慢流动", "光影缓慢移动", "尘埃缓慢漂浮"]
        mic = [pool[0]]
    return list(dict.fromkeys(mic))


def _norm_wardrobe(w: str) -> str:
    w = (w or "").strip()
    for pre in ("wearing ", "wears ", "dressed in "):
        if w.lower().startswith(pre):
            w = w[len(pre):]
    return w


def _age_gender(c: dict):
    app = (c.get("appearance") or "")
    age = c.get("age")
    if not age:
        m = re.search(r"(\d{1,2})\s*(?:year|years)[- ]old", app)
        age = m.group(1) if m else "28"
    gender = c.get("gender")
    if not gender:
        low = app.lower()
        if " woman" in low or "female" in low or " girl" in low:
            gender = "woman"
        elif " man" in low or "male" in low or " guy" in low:
            gender = "man"
        else:
            gender = "person"
    return age, gender


def build_visual(text: str, style: str = "realistic", cast: list = None, location: dict = None) -> str:
    p = pack()
    s = parse(text, cast, location)
    light = _norm_light(s["light"])
    shot = s["shot"]

    if cast:
        c = cast[0]
        age, gender = _age_gender(c)
        feat = (c.get("features") or "").strip()
        if not feat:
            app = (c.get("appearance") or "").strip()
            app = re.sub(r"^a?\s*[\w-]*\s*\d{1,2}\s*year[- ]old\s*", "", app, flags=re.I)
            feat = ", ".join([x.strip() for x in app.split(",") if x.strip()][:4]) or "distinct face"
        person_clause = p["templates"]["person"].format(
            age=age, gender=gender,
            features=feat,
            wardrobe=_norm_wardrobe(c.get("wardrobe", "")) or "simple dark clothing",
            expression=", ".join(s["emotions"]) or "neutral expression",
            light=light, shot=shot).replace(", ,", ",").replace(",,", ",")
        parts = [person_clause]
        if s["env"]:
            parts.append(f"at {s['env']}")
    elif s["env"]:
        parts = [s["env"], shot, f"{light} light"]
    else:
        parts = ["interior scene", shot, f"{light} light"]

    if s["palette"]:
        parts.append(f"{s['palette']} palette")
    style_pos = p["style_presets"].get(style, {}).get("positive", "")
    if style_pos:
        parts.append(style_pos)
    for extra in _learned(style):
        parts.append(extra)

    # token 级去重（按逗号切），核心信息在前
    tokens, seen = [], set()
    for chunk in _dedupe_join(parts).split(", "):
        key = chunk.strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        tokens.append(chunk.strip())
    maxw = p["rules"]["max_words"]
    return ", ".join(tokens[:maxw])


def _learned(style: str):
    """只注入被反复验证的短语（>=3 次、均分 >=4.5），最多 2 条，避免污染通用模板。"""
    p = pack()
    if not p["rules"].get("auto_inject_learned", True):
        return []
    good = [x for x in p.get("learned", []) if isinstance(x, dict)
            and x.get("hits", 0) >= p["rules"].get("learned_hits_threshold", 3)
            and x.get("avg", 0) >= 4.5]
    good.sort(key=lambda x: (-x["hits"], -x["avg"]))
    return [x["phrase"] for x in good[:2]]


def build_i2v(text: str, move_key: str = None, cast: list = None) -> str:
    p = pack()
    s = parse(text, cast)
    move = ""
    dyn = False
    if cm:
        m = None
        try:
            if move_key:
                m = next((x for x in cm.MOVES if x["key"] == move_key), None)
            elif p["rules"].get("auto_move"):
                who = cast[0]["name"] if cast else ""
                key, _why = cm.suggest({"visual": text, "text": text,
                                        "speaker": who or "旁白", "on_screen": who},
                                       idx=1, total=1, seen_chars=set(c["name"] for c in cast) if cast else set())
                m = next((x for x in cm.MOVES if x["key"] == key), None)
        except Exception:
            m = None
        if m:
            move = m["move"]
            dyn = m.get("wan") == "B" or m["key"] == "whip_pan"
    mic = "，".join(pick_micro(s, bool(cast)))
    action = clean_action(text) or text.strip("。")
    body = p["templates"]["i2v"].format(action=action, micro=mic, move=move).strip("，")
    maxc = p["rules"].get("i2v_max_chars", 60)
    if len(body) > maxc + 20:
        body = body[:maxc + 20].rstrip("，")
    anchor = p["templates"]["i2v_anchor_dyn"] if dyn else p["templates"]["i2v_anchor"]
    return f"{body}，{anchor}"


# ---------- 批量填充 ----------

SHOT_MAP = {
    "wide": "wide establishing shot", "extreme_wide": "extreme wide establishing shot",
    "full": "full shot", "medium": "medium shot", "medium_close": "medium close-up",
    "close": "close-up", "extreme_close": "extreme close-up", "macro": "macro shot",
    "ots": "over-the-shoulder shot",
    "远景": "wide establishing shot", "全景": "full shot", "中景": "medium shot",
    "中近景": "medium close-up", "近景": "close shot", "特写": "close-up",
    "大特写": "extreme close-up", "微距": "macro shot", "过肩": "over-the-shoulder shot",
}
SHOT_PHRASES = ("extreme wide establishing shot", "wide establishing shot", "full shot",
                "medium close-up", "medium shot", "close-up", "extreme close-up",
                "macro shot", "over-the-shoulder shot")


def apply_shot_size(sh: dict, visual: str) -> str:
    """按 shots.json 的 shot_size / emphasis 注入英文镜头词，避免与 visual 里已有的重复"""
    sz = sh.get("shot_size")
    if not sz and sh.get("emphasis"):
        sz = "close"
    en = SHOT_MAP.get(str(sz).strip()) if sz else None
    if not en:
        return visual
    v = visual or ""
    for k in SHOT_PHRASES:
        v = v.replace(k, "")
    v = " ".join(v.replace(", ,", ",").split())
    v = v.strip(" ,")
    out = f"{en}, {v}" if v else en
    if sh.get("emphasis"):
        out += ", dramatic emphasis, detailed texture, shallow depth of field"
    return out


def fill(shots_path: Path, apply: bool = False, only: set = None, force: bool = False):
    data = json.loads(shots_path.read_text(encoding="utf-8-sig"))
    ep_dir = shots_path.parent
    series_p = ep_dir.parent / "series.json"
    series = json.loads(series_p.read_text(encoding="utf-8-sig")) if series_p.exists() else {}
    chars = series.get("characters") or {}
    locs = series.get("locations") or {}
    style = series.get("style") if isinstance(series.get("style"), str) else "realistic"

    shots = data.get("shots", [])
    changed = 0
    for i, sh in enumerate(shots, 1):
        if only and i not in only:
            continue
        need_v = force or not sh.get("visual")
        need_i = force or not sh.get("i2v_prompt")
        sz = sh.get("shot_size") or ("close" if sh.get("emphasis") else "")
        if not (need_v or need_i or sz):
            continue
        text = sh.get("cn") or sh.get("desc") or sh.get("action") or sh.get("narration") or ""
        cast_names = sh.get("cast") or ([sh["speaker"]] if sh.get("speaker") and sh["speaker"] != "旁白" else [])
        cast = [dict(chars[n], name=n) for n in cast_names if n in chars]
        loc = locs.get(sh.get("scene")) if sh.get("scene") else None
        if need_v:
            sh["visual"] = build_visual(text, style, cast, loc)
            changed += 1
        if sz:
            newv = apply_shot_size(sh, sh.get("visual", ""))
            if newv != sh.get("visual"):
                sh["visual"] = newv
                changed += 1
        if need_i:
            sh["i2v_prompt"] = build_i2v(text, sh.get("move"), cast)
            changed += 1
        print(f"[{i:02d}] {sh.get('visual','')[:80]}")
    if apply:
        shots_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n写回 {shots_path}（{changed} 个字段）")
    else:
        print(f"\n(dry-run，{changed} 个字段待写；加 --apply 落盘)")


# ---------- 反馈与学习 ----------

def add_feedback(shot: int, rating: int, add: str = "", note: str = ""):
    rec = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "shot": shot, "rating": rating,
           "add": add.strip(), "note": note.strip()}
    with io.open(FEEDBACK_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print("recorded", rec)


def learn():
    if not FEEDBACK_PATH.exists():
        print("没有反馈记录")
        return
    p = pack()
    recs = [json.loads(l) for l in io.open(FEEDBACK_PATH, encoding="utf-8") if l.strip()]
    good = [r for r in recs if r["rating"] >= 4 and r["add"]]
    learned = {x.get("phrase"): x for x in p.get("learned", []) if isinstance(x, dict)}
    for r in good:
        for phrase in re.split(r"[,，]", r["add"]):
            phrase = phrase.strip()
            if not phrase:
                continue
            e = learned.get(phrase) or {"phrase": phrase, "hits": 0, "avg": 0.0}
            e["hits"] += 1
            e["avg"] = round((e["avg"] * (e["hits"] - 1) + r["rating"]) / e["hits"], 2)
            learned[phrase] = e
    # 只保留被采纳 >=2 次且均分 >=4 的
    kept = [v for v in learned.values() if v["hits"] >= 2 and v["avg"] >= 4.0]
    kept.sort(key=lambda x: (-x["hits"], -x["avg"]))
    p["learned"] = kept[:50]

    ver = p.get("version", "1.0.0").split(".")
    ver[-1] = str(int(ver[-1]) + 1)
    p["version"] = ".".join(ver)
    p.setdefault("changelog", []).insert(0, {
        "version": p["version"], "date": time.strftime("%Y-%m-%d"),
        "note": f"反馈学习：采纳 {len(kept)} 条短语（样本 {len(good)} 条好评）"})
    save_pack(p)
    print(f"模板包升版 {p['version']}，沉淀 {len(kept)} 条")
    for x in kept[:10]:
        print("  +", x["phrase"], x["hits"], x["avg"])


def learned_hint(style="realistic"):
    p = pack()
    items = [x["phrase"] for x in p.get("learned", [])][:6]
    return items


# ---------- 自测 ----------

def selftest():
    cases = [
        ("雨夜，女主站在街头，抬头看向路灯，特写，侧光，冷漠", None),
        ("山坳青柚林，清晨，逆光，远景，晨雾", None),
        ("手从右侧入画，托住青柚，近景，窗光", "push_in_slow"),
    ]
    for t, mv in cases:
        print("IN :", t)
        print("VIS:", build_visual(t, "cinematic"))
        print("I2V:", build_i2v(t, mv))
        print()
    print("learned:", learned_hint())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--text")
    ap.add_argument("--style", default="realistic")
    ap.add_argument("--move")
    ap.add_argument("--fill")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--feedback", action="store_true")
    ap.add_argument("--shot", type=int)
    ap.add_argument("--rating", type=int)
    ap.add_argument("--add", default="")
    ap.add_argument("--note", default="")
    ap.add_argument("--learn", action="store_true")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()

    if a.selftest:
        return selftest()
    if a.status:
        p = pack()
        print("version", p["version"], "updated", p["updated"])
        print("learned", len(p.get("learned", [])))
        print("lexicon:", {k: len(v) for k, v in p["lexicon"].items()})
        return
    if a.learn:
        return learn()
    if a.feedback:
        if not a.shot or not a.rating:
            print("需要 --shot 和 --rating")
            return
        return add_feedback(a.shot, a.rating, a.add, a.note)
    if a.fill:
        only = {int(x) for x in a.only.split(",") if x.strip().isdigit()}
        return fill(Path(a.fill), apply=a.apply and not a.dry_run, only=only, force=a.force)
    if a.text:
        print("VISUAL:", build_visual(a.text, a.style))
        print("I2V   :", build_i2v(a.text, a.move))
        return
    ap.print_help()


if __name__ == "__main__":
    main()
