#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
P5 动漫短剧 · 资产圣经（bible）加载 / 校验 / prompt 拼装

bible/ 三件套（都在项目目录下）：
  style.json      : 风格串 / 负向 / LoRA / ckpt / 尺寸 / steps / cfg / clip_skip
  characters.json : 角色卡（id -> trigger/appearance/wardrobe/voice/lora/seed）
  scenes.json     : 场景卡（id -> location/time/weather/props/light/palette/plate_prompt）

storyboard.json 里每镜的 chars[] / scene 必须能在 bible 里找到，否则中止——
这是为了防止"镜头引用了不存在的角色/场景"导致模型自由发挥、各镜割裂。

用法:
  py tools\\asset_bible.py <项目目录> [--check]
"""
import argparse
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")


def load_json(p: Path):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))


def load_bible(proj_dir) -> dict:
    b = Path(proj_dir) / "bible"
    return {
        "style": load_json(b / "style.json"),
        "characters": load_json(b / "characters.json"),
        "scenes": load_json(b / "scenes.json"),
    }


def load_storyboard(proj_dir) -> dict:
    p = Path(proj_dir) / "storyboard.json"
    if not p.exists():
        raise SystemExit(f"[bible] 缺 storyboard.json: {p}")
    return load_json(p)


def validate(proj_dir, bible=None, sb=None):
    """返回 (errors, warnings)。"""
    bible = bible or load_bible(proj_dir)
    sb = sb or load_storyboard(proj_dir)
    errs, warns = [], []
    for k in ("style", "characters", "scenes"):
        if k not in bible:
            errs.append(f"bible 缺 {k}.json")
    chars = bible.get("characters", {})
    scenes = bible.get("scenes", {})
    shots = sb.get("shots", [])
    if not shots:
        errs.append("storyboard.json 没有 shots")
    ids = set()
    for i, s in enumerate(shots, 1):
        sid = s.get("id") or f"shot-{i:02d}"
        if sid in ids:
            errs.append(f"{sid}: id 重复")
        ids.add(sid)
        sc = s.get("scene")
        if not sc:
            errs.append(f"{sid}: 缺 scene")
        elif sc not in scenes:
            errs.append(f"{sid}: scene '{sc}' 不在 scenes.json")
        for c in s.get("chars", []):
            if c not in chars:
                errs.append(f"{sid}: 角色 '{c}' 不在 characters.json")
        for d in s.get("dialogue", []) or []:
            sp = d.get("speaker")
            if sp and sp not in ("旁白", "narrator", "narration") and sp not in chars:
                errs.append(f"{sid}: 台词 speaker '{sp}' 不在 characters.json")
        if not s.get("action") and not s.get("first_prompt"):
            warns.append(f"{sid}: 既没有 action 也没有 first_prompt")
        mode = s.get("mode", "i2v")
        if mode not in ("i2v", "dynamic_comic"):
            errs.append(f"{sid}: mode 只能是 i2v / dynamic_comic（当前 {mode}）")
        if s.get("shot_size") is None:
            warns.append(f"{sid}: 缺 shot_size（口型/剪辑会用到）")
        if s.get("transition") and s["transition"] not in ("cut", "match_action", "dissolve", "black"):
            warns.append(f"{sid}: transition '{s['transition']}' 非标准")
    return errs, warns


SHOT_SIZE_TAGS = {
    "全景": "wide shot, full body",
    "中景": "medium shot",
    "中近": "upper body",
    "近": "close-up",
    "特写": "close-up, face focus",
}
ANGLE_TAGS = {
    "平视": "eye level",
    "平视 3/4 侧面": "eye level, three-quarter view",
    "3/4 侧面": "three-quarter view",
    "3/4 侧面，看向画面右侧": "three-quarter view, looking to the side",
    "3/4 侧面，看向画面左侧": "three-quarter view, looking to the side",
    "俯视": "from above",
    "仰视": "from below",
}


def character_prompt(c: dict) -> str:
    parts = [c.get("trigger", ""), c.get("appearance", ""), c.get("wardrobe", "")]
    return ", ".join(x.strip(" ,") for x in parts if x and x.strip(" ,"))


def scene_prompt(sc: dict) -> str:
    # SDXL 动漫模型吃 Danbooru 风格 tag；中文自然语言场景描述几乎不生效（会默认成日式房间）
    if sc.get("tags"):
        return str(sc["tags"])
    parts = []
    for k in ("location", "time", "weather"):
        v = sc.get(k)
        if v:
            parts.append(str(v))
    props = sc.get("props") or []
    if props:
        parts.append("props: " + ", ".join(props))
    if sc.get("light"):
        parts.append("lighting: " + str(sc["light"]))
    if sc.get("palette"):
        parts.append("color palette: " + str(sc["palette"]))
    return ", ".join(parts)


def build_prompt(shot: dict, bible: dict) -> tuple:
    """返回 (positive, negative)。风格 + 场景 + 角色(trigger+appearance+wardrobe) + 镜别/机位/动作。"""
    style = bible["style"]
    chars = bible["characters"]
    scenes = bible["scenes"]
    sc = scenes.get(shot.get("scene"), {})
    parts = [style.get("style", "")]
    parts.append(scene_prompt(sc))
    # 场景板生成时传 chars=[] 即可得到无人物空镜
    for cid in shot.get("chars", []) or []:
        c = chars.get(cid)
        if c:
            parts.append(character_prompt(c))
    # 服饰锁定（同角色同场服装不漂）
    wl = shot.get("wardrobe_lock") or {}
    for cid, txt in wl.items():
        if txt and str(txt).isascii():
            parts.append(str(txt))
    for k in ("geography", "screen_direction"):
        v = shot.get(k)
        if v and str(v).isascii():
            parts.append(str(v))
    ss = shot.get("shot_size")
    if ss:
        parts.append(SHOT_SIZE_TAGS.get(ss, ss if str(ss).isascii() else ""))
    ang = shot.get("angle")
    if ang:
        parts.append(ANGLE_TAGS.get(ang, str(ang) if str(ang).isascii() else ""))
    if shot.get("first_prompt"):
        parts.append(str(shot["first_prompt"]))
    elif shot.get("action"):
        parts.append(str(shot["action"]))
    parts.append(style.get("suffix", ""))
    pos = ", ".join(x.strip(" ,") for x in parts if x and x.strip(" ,"))
    neg = style.get("negative", "")
    return pos, neg


def build_video_prompt(shot: dict, bible: dict, camera_phrase: str = "") -> str:
    """给视频模型（Wan）用的结构化中文提示词：场景描述 / 空间关系与通用提示词 / 本镜头。
    参照即梦短剧画布的分节写法（方位、站位、服饰、动作时序）。"""
    chars = bible["characters"]
    scenes = bible["scenes"]
    style = bible["style"]
    sc = scenes.get(shot.get("scene"), {})
    p1 = []
    for k, label in (("location", "场景"), ("time", "时间"), ("weather", "天气"), ("light", "光线")):
        if sc.get(k):
            p1.append(f"{label}：{sc[k]}")
    p1.append("画面比例：16:9 横屏")
    if style.get("style_desc"):
        p1.append("风格：" + style["style_desc"])
    elif style.get("style"):
        p1.append("风格：" + style["style"].split(",")[0])
    parts = ["【一、场景描述】" + "；".join(p1)]
    sec2 = []
    if shot.get("geography"):
        sec2.append(str(shot["geography"]))
    wl = shot.get("wardrobe_lock") or {}
    wl_txt = "；".join(f"{chars[c].get('name', c)}：{v}" for c, v in wl.items() if c in chars and v)
    if wl_txt:
        sec2.append("服饰锁定：" + wl_txt)
    if shot.get("screen_direction"):
        sec2.append("画面朝向：" + str(shot["screen_direction"]))
    if sec2:
        parts.append("【二、空间关系与通用提示词】" + "；".join(sec2))
    sec3 = []
    if shot.get("shot_size"):
        sec3.append("镜别：" + str(shot["shot_size"]))
    if shot.get("angle"):
        sec3.append("机位：" + str(shot["angle"]))
    if camera_phrase:
        sec3.append("运镜：" + camera_phrase)
    if shot.get("action"):
        sec3.append("动作：" + str(shot["action"]))
    if sec3:
        parts.append("【三、本镜头】" + "；".join(sec3))
    return "。".join(parts) + "。"


def loras_for(shot: dict, bible: dict) -> list:
    """[(lora_name, weight)]：风格 LoRA + 角色 LoRA（如果配置了）。"""
    style = bible["style"]
    out = []
    if style.get("lora"):
        out.append((style["lora"], float(style.get("lora_weight", 0.7))))
    for item in style.get("loras") or []:
        if isinstance(item, (list, tuple)) and len(item) >= 1:
            out.append((item[0], float(item[1] if len(item) > 1 else 0.7)))
    for cid in shot.get("chars", []) or []:
        c = bible["characters"].get(cid, {})
        if c.get("lora"):
            out.append((c["lora"], float(c.get("lora_weight", 0.8))))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("proj")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--print", dest="do_print", action="store_true")
    args = ap.parse_args()
    proj = Path(args.proj).resolve()
    bible = load_bible(proj)
    sb = load_storyboard(proj)
    errs, warns = validate(proj, bible, sb)
    for w in warns:
        print("[warn]", w)
    for e in errs:
        print("[err]", e)
    if args.do_print:
        for i, s in enumerate(sb["shots"], 1):
            pos, neg = build_prompt(s, bible)
            print(f"--- {i:02d} {s.get('id','')} [{s.get('mode','i2v')}]")
            print("POS:", pos[:500])
            print("NEG:", neg[:200])
    if errs:
        raise SystemExit(1)
    if args.check or not args.do_print:
        print(f"[ok] bible 校验通过：{len(sb['shots'])} 镜 / {len(bible['characters'])} 角色 / {len(bible['scenes'])} 场景")


if __name__ == "__main__":
    main()
