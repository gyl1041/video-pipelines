#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""director_enrich.py — 导演化分镜编译器（P0）

把「干巴巴」的分镜升级成可拍的分镜：为每个镜头补齐导演层字段，并重写
关键帧提示词 / i2v 提示词。解决：场景空、动作平、表情空、镜头无设计 → 拼接感。

用法:
  python app/tools/director_enrich.py <ep_dir|storyboard.json> [--llm] [--strict]
                                      [--md out/director_storyboard.md]
  LLM 可选：设置 DEEPSEEK_API_KEY（或 LLM_API_BASE/LLM_API_KEY/LLM_MODEL，OpenAI 兼容）
  无 LLM 时用确定性模板推断（离线可用）。

每镜新增字段（schema）:
  environment: [>=3 条具体环境细节]
  weather / sky / time_of_day / light_dir
  layers: {foreground, midground, background}
  action: {start, end}            # 动作两拍
  expression: {eyes, brows, mouth, breath}
  camera: {shot_size, angle, lens, move}
  dynamic_elements: [>=1 动态次要元素]
  sound: {ambience: [...], sfx: [...]}
  rich_prompt (英) / i2v_prompt (英，覆盖原字段)
  negative_extra
顶层新增: scene_bible（每个场景的环境/建筑/陈设/天气/光线/声音）+ director_review
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")


def log(m):
    print(f"[director {time.strftime('%H:%M:%S')}] {m}", flush=True)


# ------------------------------------------------------------------ 基础 IO
def read_json(p):
    return json.loads(Path(p).read_text(encoding="utf-8"))


def write_json(p, d):
    Path(p).write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def resolve_ep(target):
    p = Path(target).resolve()
    if p.is_file():
        return p.parent, p
    return p, p / "storyboard.json"


# ------------------------------------------------------------------ 关键词库
SCENE_ARCH = {
    "courtyard": ["weathered red-brick courtyard walls", "wooden gate with stone lintel", "grey tiled roof house"],
    "room": ["mud-brick walls", "wooden beam ceiling", "paper-lattice window", "brick kang bed"],
    "street": ["shopfront facades", "hanging lanterns", "stone-paved road", "distant pedestrians"],
    "stair": ["concrete stairwell", "metal handrail", "peeling wall paint", "bare bulb light"],
    "field": ["furrowed field", "distant treeline", "low earth ridge", "wooden fence"],
    "forest": ["dense trees", "dappled forest floor", "moss-covered rocks"],
    "temple": ["red pillars", "stone steps", "curved eaves", "incense smoke"],
    "office": ["glass partitions", "desks with monitors", "window blinds"],
    "night": ["neon reflections", "wet asphalt", "street lamps"],
}
SCENE_AMBIENCE = {
    "courtyard": ["wind in pear leaves", "distant dog bark", "soft insects", "wood creak"],
    "room": ["quiet room tone", "clock tick", "wind outside window"],
    "street": ["crowd murmur", "cart wheels", "wind in eaves"],
    "stair": ["fluorescent hum", "echoing footsteps"],
    "field": ["wind over crops", "birds"],
    "temple": ["bell resonance", "chant hum"],
}
EMOTION_MAP = {
    "calm": {"eyes": "steady calm gaze", "brows": "relaxed", "mouth": "closed, softly set", "breath": "slow and steady"},
    "tired": {"eyes": "heavy-lidded, distant", "brows": "slightly knitted", "mouth": "slightly parted then closed", "breath": "slow faint sigh"},
    "firm": {"eyes": "narrowed, locked forward", "brows": "low and straight", "mouth": "firmly set", "breath": "controlled"},
    "angry": {"eyes": "widened with pressure", "brows": "knitted hard", "mouth": "tight, jaw clenched", "breath": "short sharp breaths"},
    "sad": {"eyes": "glassy, glancing down", "brows": "inner corners raised", "mouth": "lower lip trembling", "breath": "uneven"},
    "surprise": {"eyes": "wide open", "brows": "raised", "mouth": "slightly open", "breath": "caught breath"},
    "tense": {"eyes": "focused, unblinking", "brows": "drawn together", "mouth": "pressed thin", "breath": "held then released"},
}
EMO_WORDS = [
    ("angry", ["怒", "吼", "愤", "angry", "furious", "shout"]),
    ("sad", ["悲", "泪", "哽咽", "叹", "sad", "cry", "tears"]),
    ("surprise", ["惊", "愣", "愕", "surprise", "shock", "stunned"]),
    ("tired", ["累", "疲", "无奈", "tired", "weary", "sigh"]),
    ("firm", ["坚定", "冷", "厉", "firm", "cold", "steady"]),
    ("tense", ["紧张", "屏息", "急", "tense", "urgent", "anxious"]),
]
SIZE_WORDS = [
    ("远", "extreme wide shot"), ("全", "full shot"), ("中近", "medium close-up"),
    ("中", "medium shot"), ("近", "close-up"), ("特", "extreme close-up"),
]
DEFAULT_LENS = {"远": "24mm lens", "全": "28mm lens", "中": "40mm lens", "中近": "50mm lens", "近": "85mm lens", "特": "100mm macro lens"}
DYNAMIC_BY_HINT = [
    (["wind", "breeze", "leaf", "leaves", "树", "叶", "风"], ["leaves rustling in a light breeze", "tree shadow shifting on the ground"]),
    (["sun", "light", "光", "黄昏", "日"], ["dust motes drifting in the light", "sunlight slowly shifting"]),
    (["night", "夜", "灯"], ["faint smoke curling in the night air", "distant lights flickering"]),
    (["crowd", "街", "行人", "market"], ["distant passers-by crossing the background", "a cart moving slowly at the far end"]),
    (["rain", "雨"], ["light rain streaks", "ripples in a puddle"]),
]


def _pick(words, text, default):
    t = str(text or "").lower()
    for k, vs in words:
        if any(v.lower() in t for v in vs):
            return k
    return default


def _emotion_of(shot):
    blob = " ".join(str(shot.get(k) or "") for k in ("emotion", "action", "action_en", "narration", "dialogue", "title"))
    for d in (shot.get("dialogue") or []):
        if isinstance(d, dict):
            blob += " " + str(d.get("emotion") or "") + " " + str(d.get("text") or "")
    return _pick(EMO_WORDS, blob, "calm")


def _shot_size_of(shot):
    ss = str(shot.get("shot_size") or "").strip()
    if ss in ("远", "全", "中", "中近", "近", "特"):
        return ss
    text = " ".join(str(shot.get(k) or "") for k in ("prompt", "first_prompt", "action", "action_en"))
    t = text.lower()
    if any(w in t for w in ("extreme wide", "wide shot", "establishing")):
        return "远"
    if any(w in t for w in ("close-up", "close up", "portrait", "face")):
        return "近"
    if any(w in t for w in ("medium close", "waist-up", "chest-up")):
        return "中近"
    return "中"


def _lens_of(shot):
    text = " ".join(str(shot.get(k) or "") for k in ("prompt", "first_prompt", "i2v_prompt"))
    m = re.search(r"\b(\d{2,3})\s*mm\b", text)
    if m:
        return f"{m.group(1)}mm lens"
    return DEFAULT_LENS.get(_shot_size_of(shot), "50mm lens")


def _scene_text(scene_entry):
    if isinstance(scene_entry, dict):
        return " ".join(str(v) for v in scene_entry.values())
    return str(scene_entry or "")


def _infer_arch(loc_text):
    t = loc_text.lower()
    for k, v in SCENE_ARCH.items():
        if k in t:
            return list(v)
    return ["old walls with visible texture", "wooden door frame", "tiled roof"]


def _infer_amb(loc_text):
    t = loc_text.lower()
    for k, v in SCENE_AMBIENCE.items():
        if k in t:
            return list(v)
    return ["quiet ambient room tone", "distant outdoor air"]


# ------------------------------------------------------------------ Scene Bible
def build_scene_bible(storyboard, scenes_raw):
    """为每个场景生成 scene_bible：环境/建筑/陈设/天气/光线/声音。"""
    bible = {}
    if isinstance(scenes_raw, list):
        scenes_raw = {str(e.get("id") or e.get("name") or f"scene_{i+1:02d}"): e
                      for i, e in enumerate(scenes_raw) if isinstance(e, dict)}
    if not isinstance(scenes_raw, dict):
        scenes_raw = {}
    for sid, entry in scenes_raw.items():
        if isinstance(entry, dict):
            loc = str(entry.get("location") or entry.get("env") or sid)
            time_ = str(entry.get("time") or "late afternoon")
            weather = str(entry.get("weather") or "clear")
            light = str(entry.get("light") or "soft warm directional sunlight")
            props = [str(x) for x in (entry.get("props") or [])]
            palette = str(entry.get("palette") or "")
        else:
            loc = str(entry or sid)
            time_, weather, light, props, palette = "late afternoon", "clear", "soft warm directional sunlight", [], ""
        arch = _infer_arch(loc)
        # 至少 3 个道具/细节
        defaults = ["worn wooden bench", "scattered dry leaves", "distant roofline", "old stone step", "hanging cloth"]
        for d in defaults:
            if len(props) >= 5:
                break
            if d not in props:
                props.append(d)
        bible[sid] = {
            "id": sid,
            "location": loc,
            "architecture": arch,
            "props": props[:8],
            "time_of_day": time_,
            "weather": weather,
            "light_dir": light,
            "ambience": _infer_amb(loc),
            "palette": palette,
        }
    # 若 storyboard 没有 scene 字段（本地 demo 风格）：按 shot prompt 归并一个默认场景
    if not bible:
        alltext = " ".join(str(s.get("prompt") or s.get("first_prompt") or "") for s in storyboard.get("shots") or [])
        loc = "rural Chinese courtyard"
        for k, v in (("courtyard", "old rural Chinese courtyard"), ("stair", "concrete stairwell"),
                     ("street", "old town street"), ("room", "rural mud-brick room"), ("temple", "old temple hall"),
                     ("field", "open field")):
            if k in alltext.lower():
                loc = v
                break
        bible["scene_01"] = {
            "id": "scene_01",
            "location": loc,
            "architecture": _infer_arch(alltext),
            "props": ["old wooden bench", "scattered dry leaves", "low red-brick wall", "wooden gate", "stone steps"],
            "time_of_day": "late afternoon",
            "weather": "clear, warm dappled light",
            "light_dir": "low warm sun from the left-back, dappled shade",
            "ambience": _infer_amb(alltext or "courtyard"),
            "palette": "",
        }
    return bible


# ------------------------------------------------------------------ 确定性富化
def _det_enrich(shot, sb_scene):
    text_all = " ".join(str(shot.get(k) or "") for k in ("prompt", "first_prompt", "i2v_prompt", "action", "action_en"))
    for d in (shot.get("dialogue") or []):
        if isinstance(d, dict):
            text_all += " " + str(d.get("text") or "")
    env = []
    for k in ("props",):
        for p in sb_scene.get(k) or []:
            if p and p not in env:
                env.append(p)
    for a in sb_scene.get("architecture") or []:
        if a and a not in env:
            env.append(a)
    # 从 prompt 里补具体物件
    for w in re.findall(r"[a-zA-Z][a-zA-Z\- ]{3,30}", text_all):
        w = w.strip(" ,.")
        if len(env) >= 5:
            break
        if w.lower() not in " ".join(env).lower() and len(w.split()) <= 4:
            pass
    while len(env) < 3:
        env.append(["weathered wall surface", "uneven cobblestone ground", "soft background foliage"][len(env) % 3])
    emo_key = _emotion_of(shot)
    expr = dict(EMOTION_MAP.get(emo_key, EMOTION_MAP["calm"]))
    # 动作两拍
    act_src = str(shot.get("action") or shot.get("action_en") or "").strip()
    if not act_src:
        act_src = str(shot.get("narration") or "").strip() or "stands still, subtle breath"
        for d in (shot.get("dialogue") or []):
            if isinstance(d, dict) and d.get("text"):
                act_src = f"says: {d['text']}"
                break
    action = {"start": f"settles into position: {act_src[:80]}", "end": f"completes the beat and holds gaze ({act_src[:60]})"}
    if isinstance(shot.get("action"), dict):
        action = {"start": str(shot["action"].get("start") or action["start"]),
                  "end": str(shot["action"].get("end") or action["end"])}
    elif shot.get("action_start") or shot.get("action_end"):
        action = {"start": str(shot.get("action_start") or action["start"]),
                  "end": str(shot.get("action_end") or action["end"])}
    # 动态次要元素
    dyn = []
    for kws, opts in DYNAMIC_BY_HINT:
        if any(k.lower() in text_all.lower() for k in kws):
            for o in opts:
                if o not in dyn:
                    dyn.append(o)
    if not dyn:
        dyn = ["dust motes drifting in the light", "leaves rustling softly in a light breeze"]
    dyn = dyn[:3]
    ss = _shot_size_of(shot)
    angle = str(shot.get("angle") or shot.get("angle_en") or "eye-level").strip()
    move = str(shot.get("camera_move") or shot.get("camera_directive") or "static").strip()
    camera = {"shot_size": ss, "angle": angle, "lens": _lens_of(shot), "move": move}
    sound = {"ambience": list(sb_scene.get("ambience") or [])[:3],
             "sfx": [str(x) for x in (shot.get("sfx") or []) if isinstance(x, str)]}
    # P0: 声音拍点 sfx_plan（动作文本 → 事件；另有呼吸底噪兜底）
    sfx_plan = []
    try:
        import audio_design
        dur = float(shot.get("duration") or shot.get("dur") or 4.0)
        sfx_plan = audio_design.auto_sfx_plan(shot, dur)
    except Exception:
        sfx_plan = []
    if not sfx_plan and emo_key in ("tense", "angry", "sad", "tired"):
        sfx_plan = [{"type": "breath", "at": "speech", "delta": -0.15,
                     "gain_db": -22, "label": "呼吸（情绪底噪）"}]
    if not any(x.get("type") == "breath" for x in sfx_plan) and (shot.get("dialogue") or []):
        sfx_plan.append({"type": "breath", "at": "speech", "delta": -0.15,
                         "gain_db": -24, "label": "开口前轻呼吸"})
    return {
        "environment": env[:5],
        "weather": sb_scene.get("weather") or "clear",
        "sky": "soft clear sky with high thin clouds" if "clear" in str(sb_scene.get("weather") or "clear").lower() else str(sb_scene.get("weather")),
        "time_of_day": sb_scene.get("time_of_day") or "late afternoon",
        "light_dir": sb_scene.get("light_dir") or "soft warm directional sunlight",
        "layers": {
            "foreground": "softly out-of-focus foreground detail (branch / door edge / stone corner)",
            "midground": str(shot.get("prompt") or shot.get("first_prompt") or "the subject")[:140],
            "background": "; ".join(env[:3]),
        },
        "action": action,
        "expression": expr,
        "camera": camera,
        "dynamic_elements": dyn,
        "sound": sound,
        "sfx_plan": sfx_plan,
    }


def _cjk(x):
    return any("\u4e00" <= ch <= "\u9fff" for ch in str(x or ""))


def _en(v, default=""):
    v = str(v or "").strip()
    return v if v and not _cjk(v) else default


def _det_prompts(shot, d, original_first, original_i2v):
    env_list = [e for e in d["environment"] if not _cjk(e)] or ["weathered wall surface", "cobblestone ground", "soft background foliage"]
    env = ", ".join(env_list)
    light_txt = _en(d.get("light_dir"), "soft warm directional sunlight")
    time_txt = _en(d.get("time_of_day"), "late afternoon")
    e = d["expression"]
    c = d["camera"]
    layers = d["layers"]
    rich = ", ".join(x for x in [
        original_first.strip(" ,"),
        f"framing: {c['shot_size']} shot, {c['angle']}, {c['lens']}",
        f"action: {d['action']['start']}",
        f"expression: eyes {e['eyes']}, brows {e['brows']}, mouth {e['mouth']}",
        f"environment: {env}",
        f"light: {light_txt}, {time_txt}",
        f"foreground: {layers['foreground']}",
        f"background: {_en(layers['background'], env)}",
    ] if x)
    i2v = ", ".join(x for x in [
        original_i2v.strip(" ,") if original_i2v else "",
        f"motion: {d['action']['start']} -> {d['action']['end']}",
        f"secondary motion: {', '.join(d['dynamic_elements'][:2])}",
        f"expression holds: eyes {e['eyes']}, mouth {e['mouth']}",
        f"camera: {c['move']}",
        "balanced exposure, photorealistic film grain",
    ] if x)
    neg_extra = "floating objects, disconnected door or window frames, bright light blob in the center, horizontal light streak, overexposed blown highlights, clipped whites, extra limbs, extra hands, deformed hands, text, watermark, cartoon, 3d render"
    return rich, i2v, neg_extra


# ------------------------------------------------------------------ LLM 富化（可选）
def _find_llm(task="director"):
    # 2026-12-16: task-aware routing -> MiniMax M Plan via LiteLLM, DeepSeek official fallback
    try:
        from llm_router import find_llm as _route_llm
        routed = _route_llm(task)
        if routed:
            return routed
    except Exception:
        pass
    base = os.environ.get("LLM_API_BASE")
    key = os.environ.get("LLM_API_KEY")
    model = os.environ.get("LLM_MODEL")
    if base and key:
        return base.rstrip("/"), key, model or "deepseek-chat"
    # 旧本地/本机约定：DeepSeek 直连
    key = key or os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        for cand in (Path.home() / ".litellm" / ".env",
                     Path.home() / ".openclaw" / "workspace" / ".credentials" / "deepseek.txt"):
            try:
                if cand.is_file():
                    t = cand.read_text(encoding="utf-8", errors="ignore")
                    m = re.search(r"DEEPSEEK_API_KEY\s*=\s*(\S+)", t)
                    if m:
                        key = m.group(1).strip().strip('"').strip("'")
                        break
                    if cand.suffix == ".txt":
                        key = t.strip().splitlines()[0].strip()
                        break
            except Exception:
                pass
    if key:
        return "https://api.deepseek.com", key, model or "deepseek-chat"
    return None


def _llm_call(llm, system, user, timeout=120):
    base, key, model = llm
    url = base + ("/v1/chat/completions" if base.endswith("/v1") else "/chat/completions")
    if base.endswith("/v1"):
        url = base + "/chat/completions"
    body = json.dumps({
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0.6,
        "response_format": {"type": "json_object"},
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    content = data["choices"][0]["message"]["content"]
    return json.loads(content)


LLM_PROMPT = """你是资深影视短剧导演+分镜师。基于给定的「场景设定」和「镜头原始信息」，把这个镜头的导演层信息补全，要求具体、可视化、可拍摄，避免空泛形容词。
只输出 JSON 对象，字段严格如下：
{
 "environment": ["至少3条具体的环境/建筑/陈设细节（英文，可被图像模型画出）", ...],
 "weather": "英文", "sky": "英文", "time_of_day": "英文", "light_dir": "英文（光线方向+质感）",
 "layers": {"foreground": "英文前景元素", "midground": "英文主体", "background": "英文背景"},
 "action": {"start": "英文起幅动作", "end": "英文落幅动作"},
 "expression": {"eyes": "英文", "brows": "英文", "mouth": "英文", "breath": "英文"},
 "camera": {"shot_size": "远/全/中/中近/近/特 之一", "angle": "英文", "lens": "英文如 50mm lens", "move": "英文"},
 "dynamic_elements": ["至少1个动态次要元素（英文）", ...],
 "sound": {"ambience": ["英文环境声", ...], "sfx": ["英文事件音", ...]},
 "sfx_plan": [{"type": "footsteps|step|breath|slap|thud|door|cloth|rustle|paper|sword|gunshot|cup_clink|cup_shatter|whoosh|drum_hit|bell", "at_ratio": 0.0-1.0, "gain_db": -18, "count": 2, "interval": 0.32, "label": "中文说明（如：右手拍桌）"}],
 "rich_prompt": "英文，给 SDXL 关键帧的文生图 prompt：保留原始主体/人物外观，加入环境细节、天气光线、表情、动作、前景/背景层次、镜头参数。150-220词",
 "i2v_prompt": "英文，给图生视频：动作从 start 到 end 的具体运动 + 1-2 个次要动态 + 镜头运动 + 表情保持。若对白镜，加 'mouth closed, speaking softly'（嘴型交口型模型）。60-120词",
 "negative_extra": "英文负向词（不要悬空门窗/亮斑亮线/过曝/多余手指/文字水印等）"
}"""


def _llm_enrich(llm, shot, sb_scene, base_info):
    user = json.dumps({
        "side_scene_bible": sb_scene,
        "shot": {k: shot.get(k) for k in ("id", "scene", "shot_size", "angle", "camera_move", "action",
                                          "action_en", "dialogue", "narration", "prompt", "first_prompt",
                                          "i2v_prompt", "emotion") if shot.get(k)},
        "deterministic_draft": base_info,
    }, ensure_ascii=False)
    return _llm_call(llm, LLM_PROMPT, user)


# ------------------------------------------------------------------ 主流程
def enrich(storyboard_path, use_llm=False, strict=False, md_path=None, force=False):
    sb_path = Path(storyboard_path)
    ep_dir = sb_path.parent
    sb = read_json(sb_path)
    shots = sb.get("shots") or []
    if not shots:
        raise SystemExit("[director] storyboard 没有 shots")

    scenes_raw = {}
    for cand in (ep_dir / "bible" / "scenes.json", ep_dir / "scenes.json"):
        if cand.is_file():
            scenes_raw = read_json(cand)
            break
    scene_bible = sb.get("scene_bible") or build_scene_bible(sb, scenes_raw)
    if not isinstance(scene_bible, dict) or not scene_bible:
        scene_bible = build_scene_bible(sb, scenes_raw)

    llm = _find_llm() if use_llm else None
    if use_llm and not llm:
        log("[warn] 未找到 LLM key（DEEPSEEK_API_KEY / LLM_API_KEY），回退确定性模板")
    log(f"enrich {len(shots)} shots · llm={'on' if llm else 'off'} · scenes={len(scene_bible)}")

    default_scene_id = next(iter(scene_bible.keys()))
    for i, sh in enumerate(shots, 1):
        sid = str(sh.get("id") or f"s{i:02d}")
        sc_key = str(sh.get("scene") or "")
        if sc_key not in scene_bible:
            # 本地 demo 风格：按 prompt 匹配场景关键词
            joined = " ".join(str(v) for v in scene_bible.values())
            text = str(sh.get("prompt") or sh.get("first_prompt") or "")
            best, bs = default_scene_id, 0
            for sid2, ent in scene_bible.items():
                loc = str(ent.get("location") or "").lower()
                hit = sum(1 for w in re.split(r"[^a-z]+", loc) if len(w) > 3 and w in text.lower())
                if hit > bs:
                    best, bs = sid2, hit
            sc_key = best
        sc = scene_bible[sc_key]
        base = _det_enrich(sh, sc)
        if llm and not sh.get("_director_locked"):
            try:
                got = _llm_enrich(llm, sh, sc, base)
                if isinstance(got, dict):
                    for k, v in got.items():
                        if v:
                            base[k] = v
                    # 连续性：天气/时辰/光线方向统一用 scene bible 的口径（逐镜措辞差异仅保留为 light_detail）
                    if isinstance(got.get("light_dir"), str) and got["light_dir"].strip():
                        base["light_detail"] = got["light_dir"].strip()
                    for ck in ("weather", "time_of_day", "light_dir"):
                        if sc.get(ck):
                            base[ck] = sc[ck]
                    log(f"{sid} LLM ok")
            except Exception as e:
                log(f"{sid} LLM 失败，用确定性草稿: {e}")

        orig_first = str(sh.get("original_first_prompt") or sh.get("prompt") or sh.get("first_prompt") or "")
        orig_i2v = str(sh.get("original_i2v_prompt") or sh.get("i2v_prompt") or "")
        sh["original_first_prompt"] = orig_first
        sh["original_i2v_prompt"] = orig_i2v
        rich, i2v, neg_extra = _det_prompts(sh, base, orig_first, orig_i2v)
        if isinstance(base.get("rich_prompt"), str) and base["rich_prompt"].strip():
            rich = base["rich_prompt"].strip()
        if isinstance(base.get("i2v_prompt"), str) and base["i2v_prompt"].strip():
            i2v = base["i2v_prompt"].strip()
        if isinstance(base.get("negative_extra"), str) and base["negative_extra"].strip():
            neg_extra = base["negative_extra"].strip()

        # 写回分镜
        for k in ("environment", "weather", "sky", "time_of_day", "light_dir", "layers",
                  "action", "expression", "camera", "dynamic_elements", "sound"):
            sh[k] = base[k]
        if base.get("sfx_plan") is not None and (force or not sh.get("sfx_plan")):
            sh["sfx_plan"] = base["sfx_plan"]
        sh["lens"] = sh["camera"].get("lens")
        sh["negative_extra"] = neg_extra
        # 统一字段：P6 用 first_prompt/negative，本地 demo 用 prompt/neg
        if "first_prompt" in sh or sh.get("shot_size"):
            sh["first_prompt"] = rich
        if "prompt" in sh:
            sh["prompt"] = rich
        sh["i2v_prompt"] = i2v
        # 负向合并（去重）
        for nk in ("negative", "neg"):
            if nk in sh:
                cur = str(sh.get(nk) or "")
                if neg_extra not in cur:
                    sh[nk] = (cur + ", " + neg_extra).strip(", ")
        sh["director"] = True
        log(f"{sid} env={len(sh['environment'])} dyn={len(sh['dynamic_elements'])} cam={sh['camera'].get('shot_size')}/{sh['camera'].get('move')}")

    sb["scene_bible"] = scene_bible
    sb["director"] = True
    review = director_review(shots)
    sb["director_review"] = review
    write_json(sb_path, sb)

    # Markdown 可读分镜
    md = render_md(sb, review)
    if md_path is None:
        md_path = ep_dir / "out" / "director_storyboard.md"
    md_p = Path(md_path)
    md_p.parent.mkdir(parents=True, exist_ok=True)
    md_p.write_text(md, encoding="utf-8")
    log(f"写回 {sb_path.name} · 可读分镜 {md_p}")
    log(f"导演评审: {'PASS' if review['pass'] else 'FAIL'} score={review['score']} issues={len(review['issues'])}")
    if strict and not review["pass"]:
        raise SystemExit("[director] 导演评审未通过（--strict）:\n  - " + "\n  - ".join(review["issues"][:20]))
    return sb, review


def director_review(shots):
    issues = []
    total = 0
    got = 0
    for i, sh in enumerate(shots, 1):
        sid = sh.get("id") or f"s{i:02d}"
        checks = []
        env = sh.get("environment") or []
        checks.append(("环境细节>=3", len(env) >= 3))
        checks.append(("动态次要元素>=1", len(sh.get("dynamic_elements") or []) >= 1))
        act = sh.get("action") or {}
        checks.append(("动作起落两拍", bool(str(act.get("start") or "").strip()) and bool(str(act.get("end") or "").strip())))
        ex = sh.get("expression") or {}
        checks.append(("表情四要素", all(str(ex.get(k) or "").strip() for k in ("eyes", "brows", "mouth", "breath"))))
        cam = sh.get("camera") or {}
        checks.append(("运镜四要素", all(str(cam.get(k) or "").strip() for k in ("shot_size", "angle", "lens", "move"))))
        for name, ok in checks:
            total += 1
            if ok:
                got += 1
            else:
                issues.append(f"{sid}: {name} 缺失")
    # 连续性
    by_scene = {}
    for sh in shots:
        by_scene.setdefault(sh.get("scene") or "_", []).append(sh)
    for sc, arr in by_scene.items():
        if len(arr) < 2:
            continue
        keys = ["weather", "time_of_day", "light_dir"]
        for k in keys:
            vals = {str(s.get(k) or "") for s in arr}
            if len(vals) > 1:
                issues.append(f"场景 {sc} 连续性不一致: {k}={vals}")
    # 景别递进/节奏
    sizes = [str((s.get("camera") or {}).get("shot_size") or s.get("shot_size") or "") for s in shots]
    if len(sizes) >= 3 and len(set(sizes)) == 1:
        issues.append("所有镜头景别相同，缺少远近变化")
    if len(shots) >= 3:
        durs = [float(s.get("duration") or s.get("dur") or 0) for s in shots]
        if durs and max(durs) - min(durs) < 0.05 and max(durs) > 0:
            issues.append("所有镜头时长完全相同，缺少节奏变化")
    score = round(100.0 * got / max(total, 1), 1)
    hard = [x for x in issues if ("缺失" in x or "连续性" in x)]
    return {"pass": len(hard) == 0 and score >= 95, "score": score, "issues": issues}


def render_md(sb, review):
    shots = sb.get("shots") or []
    lines = [f"# 导演化分镜 · {sb.get('title') or ''}", "",
             f"> 导演评审: **{'PASS' if review['pass'] else 'FAIL'}** · 得分 {review['score']} · 生成 {time.strftime('%Y-%m-%d %H:%M:%S')}", ""]
    sb_b = sb.get("scene_bible") or {}
    if sb_b:
        lines.append("## 场景圣经（Scene Bible）")
        for sid, sc in sb_b.items():
            lines.append(f"- **{sid}**：{sc.get('location')} ｜ 时辰 {sc.get('time_of_day')} ｜ 天气 {sc.get('weather')} ｜ 光线 {sc.get('light_dir')}")
            lines.append(f"  - 建筑：{'; '.join(sc.get('architecture') or [])}")
            lines.append(f"  - 陈设：{'; '.join((sc.get('props') or [])[:6])}")
            lines.append(f"  - 环境声：{'; '.join(sc.get('ambience') or [])}")
        lines.append("")
    lines.append("## 分镜表")
    lines.append("")
    lines.append("| 镜 | 时长 | 景别/角度/焦段/运镜 | 环境细节 | 动作(起→落) | 表情(眼/眉/嘴/呼吸) | 动态元素 | 对白/旁白 |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for i, sh in enumerate(shots, 1):
        sid = sh.get("id") or f"s{i:02d}"
        c = sh.get("camera") or {}
        act = sh.get("action") or {}
        e = sh.get("expression") or {}
        texto = ""
        if sh.get("narration"):
            texto = str(sh["narration"])
        elif sh.get("dialogue"):
            if isinstance(sh["dialogue"], str):
                texto = sh["dialogue"]
            else:
                texto = " / ".join(f"{d.get('speaker','')}:{d.get('text','')}" for d in sh["dialogue"] if isinstance(d, dict))
        dur = sh.get("duration") or sh.get("dur") or ""
        cam_s = f"{c.get('shot_size','')} / {c.get('angle','')} / {c.get('lens','')} / {c.get('move','')}"
        exp_s = f"{e.get('eyes','')}; {e.get('brows','')}; {e.get('mouth','')}; {e.get('breath','')}"
        lines.append("| {} | {} | {} | {} | {} → {} | {} | {} | {} |".format(
            sid, dur, cam_s.replace("|", "/"),
            "; ".join(str(x) for x in (sh.get("environment") or [])).replace("|", "/"),
            str(act.get("start", "")).replace("|", "/")[:60], str(act.get("end", "")).replace("|", "/")[:60],
            exp_s.replace("|", "/"), "; ".join(sh.get("dynamic_elements") or []).replace("|", "/"),
            texto.replace("|", "/").replace("\n", " "),
        ))
    if review.get("issues"):
        lines.append("")
        lines.append("## 评审问题")
        for x in review["issues"]:
            lines.append(f"- {x}")
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description="导演化分镜编译器：为 storyboard 补齐导演层字段并重写提示词")
    ap.add_argument("target", help="ep 目录或 storyboard.json")
    ap.add_argument("--llm", action="store_true", help="用 LLM（DeepSeek/OpenAI 兼容）逐镜富化，否则确定性模板")
    ap.add_argument("--strict", action="store_true", help="导演评审不通过则退出码 1")
    ap.add_argument("--md", default="", help="可读分镜输出路径（默认 <ep>/out/director_storyboard.md）")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    ep_dir, sb_path = resolve_ep(a.target)
    if not sb_path.is_file():
        raise SystemExit(f"[director] 找不到 storyboard: {sb_path}")
    md = a.md or None
    enrich(sb_path, use_llm=a.llm, strict=a.strict, md_path=md, force=a.force)


if __name__ == "__main__":
    main()
