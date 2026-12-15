#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""P5 asset bible：校验 bible/{style,characters,scenes}.json 并给分镜拼提示词。

用法:
  python tools/asset_bible.py <ep_or_project_dir> --check
  python tools/asset_bible.py <ep_or_project_dir> --prompts
  python tools/asset_bible.py --check              # 跑内置样例（1 角色 + 1 场景 + 6 镜）

bible 布局（主文档 §3）:
  <ep>/bible/style.json       {"style": "...", "negative": "...", ...}
  <ep>/bible/characters.json  [{"id": "han_dad", "trigger": "...", "appearance": "...", ...}]
  <ep>/bible/scenes.json      [{"id": "home_livingroom", "props": [...], "light": "...", ...}]
兼容 characters/scenes 写成 {"characters": [...]} / {"scenes": [...]} 的形式。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SHOT_SIZES = {"远", "全", "中", "中近", "近", "特"}


def _read_json(p: Path):
    return json.loads(p.read_text(encoding="utf-8-sig"))


def _resolve_bible_dir(path: Path) -> Path:
    path = Path(path).resolve()
    if path.is_file():
        path = path.parent
    if (path / "bible").is_dir():
        return path / "bible"
    if (path / "style.json").is_file() and (path / "characters.json").is_file():
        return path
    # 允许传 project 目录（下面直接有 ep 目录）——找不到就报错
    raise SystemExit(f"[bible] 找不到 bible 目录（需要 bible/{{style,characters,scenes}}.json）: {path}")


def load_bible(path) -> dict:
    d = _resolve_bible_dir(Path(path))
    style_p, chars_p, scenes_p = d / "style.json", d / "characters.json", d / "scenes.json"
    for p in (style_p, chars_p, scenes_p):
        if not p.is_file():
            raise SystemExit(f"[bible] 缺少文件: {p}")
    style = _read_json(style_p)
    chars_raw = _read_json(chars_p)
    scenes_raw = _read_json(scenes_p)
    if isinstance(chars_raw, dict):
        chars_raw = chars_raw.get("characters") or list(chars_raw.values())
    if isinstance(scenes_raw, dict):
        scenes_raw = scenes_raw.get("scenes") or list(scenes_raw.values())
    characters, scenes = {}, {}
    if isinstance(chars_raw, list):
        for c in chars_raw:
            if isinstance(c, dict) and c.get("id"):
                characters[str(c["id"])] = c
            elif isinstance(c, dict):
                characters[f"_invalid_{len(characters)}"] = c
    if isinstance(scenes_raw, list):
        for s in scenes_raw:
            if isinstance(s, dict) and s.get("id"):
                scenes[str(s["id"])] = s
            elif isinstance(s, dict):
                scenes[f"_invalid_{len(scenes)}"] = s
    return {
        "dir": str(d),
        "style": style if isinstance(style, dict) else {},
        "characters": characters,
        "scenes": scenes,
        "_characters_raw": chars_raw,
        "_scenes_raw": scenes_raw,
    }


def validate_bible(bible: dict) -> list[str]:
    errs: list[str] = []
    style = bible.get("style")
    if not isinstance(style, dict):
        errs.append("style.json 必须是 JSON object")
        style = {}
    if not str(style.get("style") or "").strip():
        errs.append("style.style 必填（非空字符串）")
    if not str(style.get("negative") or "").strip():
        errs.append("style.negative 必填（非空字符串）")
    if "palette" in style and not isinstance(style["palette"], list):
        errs.append("style.palette 必须是数组")
    if "lora_weight" in style:
        try:
            float(style["lora_weight"])
        except Exception:
            errs.append("style.lora_weight 必须是数字")

    craw = bible.get("_characters_raw")
    if not isinstance(craw, list) or not craw:
        errs.append("characters.json 必须是非空数组")
    else:
        seen = set()
        for i, c in enumerate(craw):
            tag = f"characters[{i}]"
            if not isinstance(c, dict):
                errs.append(f"{tag} 必须是 object")
                continue
            cid = str(c.get("id") or "").strip()
            if not cid:
                errs.append(f"{tag}.id 必填")
            elif cid in seen:
                errs.append(f"{tag}.id 重复: {cid}")
            seen.add(cid)
            for k in ("trigger", "appearance", "wardrobe"):
                if not str(c.get(k) or "").strip():
                    errs.append(f"{tag}({cid or '?'}).{k} 必填（非空字符串）")
            if "outfit_locked" in c and not isinstance(c["outfit_locked"], bool):
                errs.append(f"{tag}({cid or '?'}).outfit_locked 必须是 bool")
            for k in ("lora_weight",):
                if k in c:
                    try:
                        float(c[k])
                    except Exception:
                        errs.append(f"{tag}({cid or '?'}).{k} 必须是数字")

    sraw = bible.get("_scenes_raw")
    if not isinstance(sraw, list) or not sraw:
        errs.append("scenes.json 必须是非空数组")
    else:
        seen = set()
        for i, s in enumerate(sraw):
            tag = f"scenes[{i}]"
            if not isinstance(s, dict):
                errs.append(f"{tag} 必须是 object")
                continue
            sid = str(s.get("id") or "").strip()
            if not sid:
                errs.append(f"{tag}.id 必填")
            elif sid in seen:
                errs.append(f"{tag}.id 重复: {sid}")
            seen.add(sid)
            if not str(s.get("location") or "").strip():
                errs.append(f"{tag}({sid or '?'}).location 必填")
            if not str(s.get("light") or "").strip():
                errs.append(f"{tag}({sid or '?'}).light 必填")
            if "props" in s and not isinstance(s["props"], list):
                errs.append(f"{tag}({sid or '?'}).props 必须是数组")
    return errs


def load_storyboard(path) -> tuple[dict, list]:
    p = Path(path)
    if p.is_file():
        sb_path = p
    elif (p / "storyboard.json").is_file():
        sb_path = p / "storyboard.json"
    else:
        raise SystemExit(f"[bible] 找不到 storyboard.json: {path}")
    sb = _read_json(sb_path)
    shots = sb.get("shots") if isinstance(sb, dict) else sb
    if not isinstance(shots, list):
        raise SystemExit(f"[bible] storyboard 必须是数组或包含 shots 数组: {sb_path}")
    return sb if isinstance(sb, dict) else {"shots": shots}, shots


def validate_storyboard(storyboard, bible: dict) -> list[str]:
    errs: list[str] = []
    shots = storyboard.get("shots") if isinstance(storyboard, dict) else storyboard
    if not isinstance(shots, list) or not shots:
        return ["storyboard.shots 必须是非空数组"]
    chars = bible.get("characters") or {}
    scenes = bible.get("scenes") or {}
    seen = set()
    for i, sh in enumerate(shots):
        tag = f"shots[{i}]"
        if not isinstance(sh, dict):
            errs.append(f"{tag} 必须是 object")
            continue
        sid = str(sh.get("id") or "").strip()
        if not sid:
            errs.append(f"{tag}.id 必填")
        elif sid in seen:
            errs.append(f"{tag}.id 重复: {sid}")
        seen.add(sid)
        tag = f"{tag}({sid or '?'})"
        scene_id = str(sh.get("scene") or "").strip()
        if not scene_id:
            errs.append(f"{tag}.scene 必填")
        elif scene_id not in scenes:
            errs.append(f"{tag}.scene={scene_id} 不在 scenes.json 中（bible 场景: {sorted(scenes)}）")
        chs = sh.get("chars")
        if not isinstance(chs, list):
            errs.append(f"{tag}.chars 必须是数组")
        else:
            for cid in chs:
                if str(cid) not in chars:
                    errs.append(f"{tag}.chars 引用不存在的角色: {cid}（bible 角色: {sorted(chars)}）")
        ss = str(sh.get("shot_size") or "").strip()
        if ss not in SHOT_SIZES:
            errs.append(f"{tag}.shot_size={ss!r} 非法（允许: {sorted(SHOT_SIZES)}）")
        for k in ("angle", "camera_move", "action", "first_prompt"):
            if not str(sh.get(k) or "").strip():
                errs.append(f"{tag}.{k} 必填（非空字符串）")
        if not isinstance(sh.get("dialogue"), list):
            errs.append(f"{tag}.dialogue 必须是数组（可空）")
        if "mode" in sh and str(sh.get("mode")) not in ("i2v", "dynamic_comic"):
            errs.append(f"{tag}.mode={sh.get('mode')!r} 非法（i2v/dynamic_comic）")
        if "transition" in sh:
            try:
                import pro_canvas as _pc
                valid_tr = _pc.VALID_TRANSITIONS
            except Exception:
                valid_tr = ("cut", "match_action", "dissolve", "black")
            if str(sh.get("transition")) not in valid_tr:
                errs.append(f"{tag}.transition={sh.get('transition')!r} 非法（允许: {', '.join(valid_tr)}）")
        if "refs" in sh and not isinstance(sh["refs"], list):
            errs.append(f"{tag}.refs 必须是数组")
    return errs


def build_prompt(shot: dict, bible: dict) -> tuple[str, str]:
    """拼 style + 角色(trigger + wardrobe) + 场景(props/light) + shot.first_prompt。

    负向统一用 style.negative。返回 (positive, negative)。
    """
    style = bible.get("style") or {}
    chars = bible.get("characters") or {}
    scenes = bible.get("scenes") or {}
    parts: list[str] = []
    base = str(style.get("style") or "").strip()
    if base:
        parts.append(base)

    for cid in (shot.get("chars") or []):
        c = chars.get(str(cid))
        if not c:
            continue
        trigger = str(c.get("trigger") or "").strip()
        name = str(c.get("name") or "").strip()
        appearance = str(c.get("appearance_en") or c.get("appearance") or "").strip()
        wardrobe = str(c.get("wardrobe_en") or c.get("wardrobe") or "").strip()
        label = " ".join(x for x in (trigger, name) if x).strip()
        if label:
            parts.append(label)
        if appearance:
            parts.append(appearance)
        if wardrobe:
            parts.append(f"wearing {wardrobe}")

    scene = scenes.get(str(shot.get("scene") or ""))
    if scene and str(scene.get("prompt_en") or "").strip():
        parts.append(str(scene["prompt_en"]).strip())
        scene = None
    if scene:
        loc_bits = []
        for k in ("location", "time", "weather"):
            v = str(scene.get(k) or "").strip()
            if v:
                loc_bits.append(v)
        if loc_bits:
            parts.append(", ".join(loc_bits))
        props = scene.get("props") or []
        if isinstance(props, list) and props:
            parts.append("props: " + ", ".join(str(x).strip() for x in props if str(x).strip()))
        light = str(scene.get("light") or "").strip()
        if light:
            parts.append("lighting: " + light)

    fp = str(shot.get("first_prompt") or "").strip()
    if fp:
        parts.append(fp)

    positive = ", ".join(x.strip(" ,") for x in parts if x and x.strip(" ,"))
    negative = str(style.get("negative") or "")
    return positive, negative


# ---------- 内置样例（T2 验收：1 角色 + 1 场景 + 6 镜） ----------
SAMPLE_BIBLE = {
    "style": {
        "style": "chinese anime style, clean lineart, cel shading, soft lighting, 2.5D animation, 4k, masterpiece",
        "negative": "text, watermark, logo, extra fingers, deformed hands, extra limbs, bad face, blurry, lowres",
        "palette": ["#2b2f3a", "#d9a26b", "#7c8a99"],
        "lora": "guoman_style_v1.safetensors",
        "lora_weight": 0.7,
    },
    "characters": {
        "han_dad": {
            "id": "han_dad", "name": "林寒", "trigger": "lhn_dad",
            "appearance": "28岁中国男性，短黑发微乱，剑眉，清瘦坚毅",
            "wardrobe": "深灰旧棉袄，米色围巾，左手腕红绳",
            "outfit_locked": True, "voice": "lanyangyang",
            "lora": "characters/han_dad/lora/lhn_dad_v1.safetensors", "lora_weight": 0.8,
        },
    },
    "scenes": {
        "home_livingroom": {
            "id": "home_livingroom", "location": "北方农村土屋客厅",
            "time": "冬日清晨", "weather": "晴，冷光",
            "props": ["土炕", "掉漆木桌", "煤炉", "窗花", "搪瓷缸"],
            "light": "窗光从画面左侧进入，暖灰调",
            "plate_wide": "scenes/home_livingroom/plates/wide.png",
        },
    },
    # raw 数组形式供 validate_bible 使用
    "_characters_raw": [],
    "_scenes_raw": [],
}
SAMPLE_BIBLE["_characters_raw"] = list(SAMPLE_BIBLE["characters"].values())
SAMPLE_BIBLE["_scenes_raw"] = list(SAMPLE_BIBLE["scenes"].values())

SAMPLE_STORYBOARD = {
    "episode": "drama_pilot",
    "shots": [
        {"id": "s01", "scene": "home_livingroom", "chars": [], "shot_size": "全",
         "angle": "平视广角", "camera_move": "pull_out_slow", "duration": 5,
         "action": "镜头建立土屋客厅，晨光从左侧窗户照入", "dialogue": [],
         "transition": "cut", "mode": "i2v", "first_prompt": "empty rustic living room, morning light",
         "last_prompt": "", "refs": ["scenes/home_livingroom/plates/wide.png"], "chain": False},
        {"id": "s02", "scene": "home_livingroom", "chars": ["han_dad"], "shot_size": "中",
         "angle": "平视 3/4 侧面", "camera_move": "固定", "duration": 4,
         "action": "林寒坐在炕边抬头", "dialogue": [{"speaker": "han_dad", "text": "先吃，爸不饿。", "emotion": "克制"}],
         "transition": "cut", "mode": "i2v", "first_prompt": "man sitting by kang table",
         "last_prompt": "", "refs": ["scenes/home_livingroom/plates/A.png"], "chain": False},
        {"id": "s03", "scene": "home_livingroom", "chars": ["han_dad"], "shot_size": "中近",
         "angle": "过肩看画右", "camera_move": "固定", "duration": 4,
         "action": "林寒把碗向前递", "dialogue": [{"speaker": "han_dad", "text": "快吃吧。", "emotion": "温和"}],
         "transition": "cut", "mode": "dynamic_comic", "first_prompt": "over the shoulder, man holding bowl",
         "last_prompt": "", "refs": ["scenes/home_livingroom/plates/A.png"], "chain": False},
        {"id": "s04", "scene": "home_livingroom", "chars": ["han_dad"], "shot_size": "近",
         "angle": "反打看画左", "camera_move": "固定", "duration": 4,
         "action": "林寒低头沉默", "dialogue": [{"speaker": "han_dad", "text": "爸没事。", "emotion": "压抑"}],
         "transition": "cut", "mode": "dynamic_comic", "first_prompt": "close up, man looking down",
         "last_prompt": "", "refs": ["scenes/home_livingroom/plates/B.png"], "chain": False},
        {"id": "s05", "scene": "home_livingroom", "chars": ["han_dad"], "shot_size": "特",
         "angle": "平视特写", "camera_move": "固定", "duration": 4,
         "action": "林寒眼眶微红", "dialogue": [{"speaker": "han_dad", "text": "别问了。", "emotion": "哽咽"}],
         "transition": "cut", "mode": "dynamic_comic", "first_prompt": "extreme close up, red eyes",
         "last_prompt": "", "refs": ["scenes/home_livingroom/plates/A.png"], "chain": False},
        {"id": "s06", "scene": "home_livingroom", "chars": [], "shot_size": "远",
         "angle": "背影拉远", "camera_move": "pull_out_slow", "duration": 5,
         "action": "镜头拉远露出整间土屋", "dialogue": [{"speaker": "旁白", "text": "那年冬天，雪下得很大。", "emotion": "平静"}],
         "transition": "cut", "mode": "i2v", "first_prompt": "wide shot of room, cold winter morning",
         "last_prompt": "", "refs": ["scenes/home_livingroom/plates/wide.png"], "chain": False},
    ],
}


def _self_test() -> int:
    errs = validate_bible(SAMPLE_BIBLE)
    errs += validate_storyboard(SAMPLE_STORYBOARD, SAMPLE_BIBLE)
    if errs:
        print("[bible] SAMPLE CHECK FAIL")
        for e in errs:
            print("  -", e)
        return 1
    for sh in SAMPLE_STORYBOARD["shots"]:
        pos, neg = build_prompt(sh, SAMPLE_BIBLE)
        if not pos or sh["first_prompt"] not in pos or not neg:
            print(f"[bible] SAMPLE CHECK FAIL build_prompt {sh['id']}")
            return 1
        if sh["chars"]:
            c = SAMPLE_BIBLE["characters"][sh["chars"][0]]
            if c["trigger"] not in pos or c["wardrobe"] not in pos:
                print(f"[bible] SAMPLE CHECK FAIL 角色 trigger/wardrobe 未拼入 {sh['id']}")
                return 1
        sc = SAMPLE_BIBLE["scenes"][sh["scene"]]
        if sc["light"] not in pos or not all(p in pos for p in sc["props"]):
            print(f"[bible] SAMPLE CHECK FAIL 场景 props/light 未拼入 {sh['id']}")
            return 1
    print(f"[bible] SAMPLE CHECK OK: 1 角色 / 1 场景 / {len(SAMPLE_STORYBOARD['shots'])} 镜；"
          f"build_prompt 含 style+trigger+wardrobe+props+light+first_prompt")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="?", default="", help="ep/project 目录或 storyboard.json；留空跑内置样例")
    ap.add_argument("--check", action="store_true", help="校验 bible（以及存在的 storyboard.json）")
    ap.add_argument("--prompts", action="store_true", help="打印每镜 build_prompt 结果")
    a = ap.parse_args()

    if not a.path:
        sys.exit(_self_test())

    bible = load_bible(a.path)
    errs = validate_bible(bible)
    sb_path = None
    p = Path(a.path)
    for cand in (p if p.is_file() else p / "storyboard.json",
                 p if p.is_file() else p / "bible" / "storyboard.json"):
        if cand.is_file():
            sb_path = cand
            break
    shots = []
    sb = None
    if sb_path:
        sb, shots = load_storyboard(sb_path)
        errs += validate_storyboard(sb, bible)
    if errs:
        print(f"[bible] CHECK FAIL ({len(errs)} 项)")
        for e in errs:
            print("  -", e)
        sys.exit(1)
    print(f"[bible] CHECK OK: {bible['dir']} · {len(bible['characters'])} 角色 / "
          f"{len(bible['scenes'])} 场景" + (f" / {len(shots)} 镜" if sb_path else ""))
    if a.prompts and shots:
        for sh in shots:
            pos, neg = build_prompt(sh, bible)
            print(f"\n[{sh.get('id')}]\nPOS: {pos}\nNEG: {neg}")


if __name__ == "__main__":
    main()
