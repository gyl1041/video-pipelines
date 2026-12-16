#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Seedance 2.0 式短剧提示词拼装 / 体检。

来源与取舍
----------
参考 github.com/ZeroLu/awesome-seedance 的短剧样例（雨夜情感戏、豪门真假千金），
它们有效的部分不是"Seedance 专属魔法"，而是四条可迁移的写法：

  1. 风格 → 人物（外貌+服装）→ 动作 → 环境/光 → 运镜 → 口型 → 画质锚点，信息有序；
  2. 一致性写死："脸不变、服装不变"，服装用具体单品（颜色+材质+位置），不写"警服"；
  3. 台词短、口型与台词逐字对应，情绪落到可画的微表情；
  4. 每镜只推一个主要动作，环境与光线服务于这一动作，不堆形容词。

本模块把这些落成 Wan2.2 能吃的**一整段中文**（Wan 不适合 Seedance 的多段/时间码格式，
但content 顺序与约束完全保留）。i2v_gen.py 默认调用它；`--prompt-style plain` 可退回旧拼法。

用法
----
    # 体检一集分镜：打印每镜最终提示词 + 缺项警告
    python tools/seedance_prompt.py --check <video.json|shots.json>

    # 单句试写
    python tools/seedance_prompt.py --text "女人拉住衣袖，回头看了一眼" --move arc_push
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import camera_moves as cm  # noqa: E402

SHOT_CN = {
    "wide": "全景", "extreme_wide": "大远景", "full": "全身镜头",
    "medium": "中景", "medium_close": "中近景", "close": "近景",
    "extreme_close": "大特写", "macro": "微距镜头", "ots": "过肩镜头",
    "远景": "全景", "大全景": "大远景", "全景": "全景", "中景": "中景",
    "中近景": "中近景", "近景": "近景", "特写": "近景", "大特写": "大特写",
    "过肩": "过肩镜头", "微距": "微距镜头",
}
_INFER_SHOT = (
    ("extreme close", "大特写"), ("extreme_close", "大特写"),
    ("medium close", "中近景"), ("close-up", "近景"), ("close up", "近景"),
    ("over-the-shoulder", "过肩镜头"), ("full body", "全身镜头"),
    ("full-body", "全身镜头"), ("full shot", "全身镜头"),
    ("wide", "全景"), ("establishing", "全景"), ("medium shot", "中景"),
)

STYLE_CN = {
    "realistic": "电影级写实短剧质感，真实皮肤纹理，自然光影",
    "cinematic": "电影级短剧质感，胶片颗粒，高级光影",
    "anime": "高质量动画质感，线条干净，色彩统一",
    "semi-realistic": "半写实短剧质感，细腻皮肤，电影光影",
}

EMO_CN = {
    "angry": "眉头紧锁，眼神发狠", "sad": "眼眶发红，嘴角下压",
    "sorrowful": "眼眶发红，强忍泪水", "fearful": "瞳孔收缩，呼吸急促",
    "shocked": "眼睛睁大，嘴唇微张", "surprised": "眼睛睁大，身体一僵",
    "disgusted": "皱眉别开视线", "calm": "表情克制，眼神冷静",
    "smug": "下巴微抬，嘴角带笑", "weary": "眼皮沉重，神情疲惫",
    "restrained": "下颌绷紧，眼神压着情绪", "desperate": "眼神急切，嘴唇发颤",
    "tender": "目光放软，动作放轻",
}
_ACTION_VERBS = (
    "拉", "推", "走", "跑", "转身", "回头", "抬", "低", "握", "抓", "攥", "拽",
    "看", "望", "盯", "说", "喊", "笑", "哭", "颤", "抖", "冲", "退", "坐",
    "站", "伸手", "递", "接", "摔", "砸", "抱", "扶", "点", "摇", "脱", "穿",
    "搭", "取", "放", "塞", "挤", "压", "弹", "滚", "停", "落", "跌", "坠",
    "晃", "掀", "迈", "甩", "摊", "扬", "扯", "绷", "咽", "喘", "踢", "跪",
    "扑", "拖", "挡", "卡", "堵", "探", "靠", "俯", "弯", "侧", "蹲", "拥",
    "冲上", "爬", "下楼", "上楼", "进门", "出门", "关门", "开门",
)


def _line(sc):
    """台词字段在 shots.json 叫 text，在 video.json 叫 narration。"""
    return (sc.get("text") or sc.get("narration") or sc.get("line") or "").strip()


def _clip_text(text, limit):
    """按逗号整句截断，避免把英文环境/服装截成半个单词。"""
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    pieces = [p.strip() for p in re.split(r"[，,]", text) if p.strip()]
    out = []
    for p in pieces:
        cand = "，".join(out + [p])
        if len(cand) > limit:
            break
        out.append(p)
    # 第一句本身就超预算时整句保留，绝不从单词中间切（英文会被切成半个词）
    return "，".join(out) if out else (pieces[0] if pieces else "")
_ABSTRACT = ("氛围感", "高级感", "画面感", "情绪感", "美好", "感觉", "意境")
_ANCHOR_MARKERS = ("电影级画质", "超写实细节", "清晰锐利", "画面平稳",
                   "动态模糊自然", "节奏凌厉", "主体清晰可辨")
_SHOT_WORDS = set(SHOT_CN) | {"中近景", "大全景", "全身镜头"}


def _log(m):
    print(f"[prompt] {m}", flush=True)


def _lanes(text):
    return [p.strip() for p in re.split(r"[，,。；;]", text or "") if p.strip()]


def _clean_action(text):
    """去掉 i2v_prompt 里重复的运镜句/画质锚点/纯景别词，只留可画的主体动作。"""
    if not text:
        return ""
    text = cm.strip_camera_clause(text)
    keep = []
    for p in _lanes(text):
        if any(m in p for m in _ANCHOR_MARKERS):
            continue
        if p in _SHOT_WORDS:
            continue
        keep.append(p)
    return "，".join(keep)


def _shot_cn(sc):
    sz = str(sc.get("shot_size") or sc.get("shot") or "").strip()
    if sz in SHOT_CN:
        return SHOT_CN[sz]
    v = (sc.get("visual") or "").lower()
    for needle, cn in _INFER_SHOT:
        if needle in v:
            return cn
    return ""


def _cast_names(sc):
    names = [n for n in (sc.get("cast") or []) if n and n != "旁白"]
    if names:
        return names
    who = sc.get("on_screen") or sc.get("speaker") or ""
    return [who] if who and who != "旁白" else []


def infer_cast(sc, series):
    """显式 cast/on_screen 优先；旁白镜头从动作/画面描述里认角色名。

    ep02–ep05 有不少「旁白 + 画面里有人」的镜头，作者只写了动作（如「秦禹拎着粮袋下楼」），
    没填 cast。这里按 series.characters 的名字做一次保守匹配，供一致性约束使用。
    """
    names = _cast_names(sc)
    if names:
        return names
    chars = list(((series or {}).get("characters") or {}).keys())
    if not chars:
        return []
    # 只看动作/画面描述，不看旁白台词：旁白提到名字 ≠ 这一镜有人出镜。
    # 否则「秦禹掏出一个小袋子」的特写会被误判成人物镜，静帧反而画成全身。
    hay = " ".join([sc.get("i2v_prompt") or "", sc.get("visual") or ""])
    return [n for n in chars if n and n in hay][:3]


def _wardrobe(chars, name):
    w = (chars.get(name) or {}).get("wardrobe") or ""
    return re.sub(r"^(wearing|wears|dressed in)\s+", "", w.strip(), flags=re.I)


def _consistency(sc, series):
    """Seedance 的「脸不变、服装不变」：具体到首帧与服装单品。

    双人镜要把两个人的服装分别写清，否则「（服装：A）」会被理解成两个人都穿 A。
    """
    names = infer_cast(sc, series)
    if not names:
        return "环境与首帧保持一致，画面稳定不闪烁"
    chars = (series or {}).get("characters") or {}
    base = "人物面部、发型和服装与首帧完全一致"
    if len(names) == 1:
        w = _wardrobe(chars, names[0])
        return f"{base}（服装：{_clip_text(w, 64)}）" if w else base
    bits = []
    for n in names[:2]:
        w = _wardrobe(chars, n)
        if w:
            bits.append(f"{n}：{_clip_text(w, 40)}")
    return f"{base}（{'；'.join(bits)}）" if bits else base


def _location(sc, series, limit=80):
    scene = sc.get("scene") or ""
    loc = ((series or {}).get("locations") or {}).get(scene) or {}
    env = (loc.get("env") or "").strip()
    light = (loc.get("light") or "").strip()
    pal = (loc.get("palette") or "").strip()
    if limit <= 0:
        return ""
    parts = [_clip_text(env, max(20, limit - (len(light) + 8 if light else 0)))] if env else []
    if light:
        parts.append(light)
    if pal and len("，".join(parts)) + len(pal) + 4 <= limit:
        parts.append(f"{pal}色调")
    return _clip_text("，".join(parts), limit)


def _emotion(sc):
    emo = sc.get("emo") or {}
    if isinstance(emo, dict):
        hot = sorted(((k, v) for k, v in emo.items()
                      if isinstance(v, (int, float))), key=lambda kv: -kv[1])
        for k, v in hot:
            if v >= 0.35 and k in EMO_CN:
                return EMO_CN[k]
    raw = sc.get("emotion") or sc.get("mood") or ""
    if isinstance(raw, (list, tuple)):
        raw = "，".join(str(x) for x in raw)
    raw = str(raw).strip()
    if raw:
        return raw if re.search(r"[一-鿿]", raw) else EMO_CN.get(raw.lower(), "")
    # 没有结构化情绪时，从台词里取最稳的可画信号
    text = _line(sc)
    if any(w in text for w in ("哭", "泪", "别走", "求你")):
        return "眼眶发红，强忍情绪"
    if any(w in text for w in ("？", "?", "为什么", "怎么")):
        return "眼神紧绷，情绪压着"
    if any(w in text for w in ("！", "!", "滚", "闭嘴", "住手")):
        return "情绪激动，动作带力"
    if any(w in text for w in ("怕", "颤", "抖")):
        return "呼吸发紧，嘴唇轻颤"
    return ""


def _lip(sc):
    if sc.get("lip") is False:
        return ""
    speaker = (sc.get("speaker") or "").strip()
    text = _line(sc).replace("\n", " ").strip().strip("“”\"'")
    if not text or speaker in ("", "旁白", "narrator"):
        return ""
    if len(text) > 28:
        text = text[:28].rstrip("，。！？?!")
    return f"{speaker}开口说“{text}”，口型自然，表情随台词变化"


def compose(sc, move_key=None, series=None, anchor=None, style=None,
            include_move=True, max_chars=380):
    """把一镜拼成 Wan2.2 的中文提示词。

    sc         video.json/shots.json 的单镜
    move_key   camera_moves 的预设 key；None 时按剧情自动挑
    series     series.json（可选，用于服装/场景/风格）
    include_move  False = 只用 --no-camera-move 的旧行为，不写运镜句
    """
    if move_key is None:
        move_key = cm.pick(sc)
    m = cm.get(move_key) if move_key else None
    if anchor is None:
        anchor = (m or {}).get("anchor") or cm.ANCHOR

    st = style or (series or {}).get("style") or "realistic"
    if not isinstance(st, str):
        st = "realistic"
    style_cn = STYLE_CN.get(st, STYLE_CN["realistic"])

    shot = _shot_cn(sc)
    action = _clean_action(sc.get("i2v_prompt"))
    if not action:
        action = _clean_action(_line(sc)) if sc.get("on_screen") else ""
    emotion = _emotion(sc)
    lip = _lip(sc)
    body = ""
    if action:
        body = action + (f"，{emotion}" if emotion and emotion not in action else "")
    elif emotion:
        body = emotion

    # 尾部这些是硬信息（运镜/一致性/口型/锚点），不能被环境挤掉。
    # 先按最长环境拼，超预算再逐档缩短环境，而不是从整句末尾硬截。
    tail = [p for p in (m["move"] if include_move and m else "",
                        _consistency(sc, series), lip, anchor) if p]
    head = [p for p in (style_cn, shot, body) if p]

    text = ""
    for lim in (90, 70, 50, 0):
        env = _location(sc, series, limit=lim)
        parts = list(head)
        if env:
            parts.append(f"环境：{env}")
        parts.extend(tail)
        # 句内去重，避免「环境：X，X」或动作里已经带了情绪又追加一遍
        out, seen = [], set()
        for p in parts:
            p = p.strip("，, ")
            if not p:
                continue
            k = p.lower()
            if k in seen:
                continue
            seen.add(k)
            out.append(p)
        text = "，".join(out)
        if len(text) <= max_chars:
            break
    return text.rstrip("，,")


# ── 体检 ────────────────────────────────────────────────────────────────
def lint(sc, series, prompt):
    w = []
    text = _line(sc)
    if len(text) > 30:
        w.append(f"台词 {len(text)} 字 >30，短剧建议拆句")
    if not sc.get("i2v_prompt"):
        w.append("缺 i2v_prompt：只有运镜，主体不会动")
    elif len(sc["i2v_prompt"]) > 80:
        w.append(f"i2v_prompt {len(sc['i2v_prompt'])} 字 >80，动作容易被稀释")
    elif not any(v in sc["i2v_prompt"] for v in _ACTION_VERBS):
        w.append("i2v_prompt 里没有明确动作动词")
    if not infer_cast(sc, series):
        w.append("未标注 cast/on_screen：若本镜有人出镜，人物一致性无从约束")
    if not sc.get("scene"):
        w.append("缺 scene 标签：拿不到环境/光/色调")
    elif series and sc["scene"] not in (series.get("locations") or {}):
        w.append(f"scene={sc['scene']} 不在 series.locations")
    for a in _ABSTRACT:
        if a in (sc.get("i2v_prompt") or ""):
            w.append(f"抽象词「{a}」→ 换成可画的物体/动作/微表情")
    # Seedance 6.3 的文件特写：只让大字/印章可读，明确不要密集小字，否则 Wan 会画成乱码
    act = sc.get("i2v_prompt") or ""
    text_prop = any(t in act for t in ("档案", "文件", "报纸", "招牌", "标语", "证件", "屏幕", "手机盒"))
    readable = any(k in act for k in ("上面写", "写着", "文字", "字幕", "大字", "印章", "号码", "编号"))
    if text_prop and readable and not any(h in act for h in ("大字", "清晰可读", "不要密集")):
        w.append("文字道具要可读：建议加「只需看清大字/印章，不要密集小字」，Wan 画小字会糊")
    if len(prompt) > 380:
        w.append(f"最终提示词 {len(prompt)} 字偏长（>380）")
    return w


def _load(path):
    cfg = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    return cfg, (cfg.get("scenes") or cfg.get("shots") or [])


def _series_for(cfg_path):
    sp = Path(cfg_path).parent.parent / "series.json"
    if sp.exists():
        try:
            return json.loads(sp.read_text(encoding="utf-8-sig"))
        except Exception:
            return {}
    return {}


def infer_cast_file(path, apply=False):
    """把旁白镜头里「画面已经有人」的 cast/on_screen 补上（只补缺的）。"""
    cfg_path = Path(path).resolve()
    cfg, scenes = _load(cfg_path)
    series = _series_for(cfg_path)
    changed = 0
    for i, sc in enumerate(scenes, 1):
        if _cast_names(sc):
            continue
        names = infer_cast(sc, series)
        if not names:
            continue
        src = (sc.get("i2v_prompt") or _line(sc))[:40]
        print(f"{i:02d} cast={names}  ← {src}")
        if apply:
            sc["cast"] = names
            if not sc.get("on_screen"):
                sc["on_screen"] = names[0]
        changed += 1
    if apply:
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n写回 {cfg_path}（补 {changed} 镜）")
    else:
        print(f"\n(dry-run，可补 {changed} 镜；加 --apply 落盘)")


def check(path):
    cfg_path = Path(path).resolve()
    cfg, scenes = _load(cfg_path)
    series = _series_for(cfg_path)
    dec = cm.plan(scenes)
    bad = 0
    for i, (sc, (key, why)) in enumerate(zip(scenes, dec), 1):
        prompt = compose(sc, key, series=series)
        warns = lint(sc, series, prompt)
        bad += bool(warns)
        print(f"\n{i:02d} [{key}] {cm.get(key)['cn']}　{_line(sc)[:26]}")
        print(f"    {prompt}")
        for x in warns:
            print(f"    ! {x}")
    print(f"\n共 {len(scenes)} 镜，{bad} 镜有提醒。")
    print("提示：提示词已按 Seedance 的「风格→人物→动作→环境→运镜→口型→锚点」排序；"
          "warning 不阻塞出片，但建议在 TTS 前改掉。")


def main():
    ap = argparse.ArgumentParser(description="Seedance 式提示词拼装 / 体检")
    ap.add_argument("--check", metavar="JSON", help="检查一集 video.json / shots.json")
    ap.add_argument("--infer-cast", metavar="JSON",
                    help="从 i2v_prompt/visual 里认角色名，补 cast/on_screen（配 --apply）")
    ap.add_argument("--apply", action="store_true", help="配合 --infer-cast 写回文件")
    ap.add_argument("--text", default="", help="单句动作描述（试写）")
    ap.add_argument("--move", default="", help="运镜 key（配合 --text）")
    ap.add_argument("--cast", default="", help="逗号分隔角色名（配合 --text）")
    ap.add_argument("--scene", default="", help="场景 key（配合 --text）")
    a = ap.parse_args()
    if a.check:
        check(a.check)
    elif a.infer_cast:
        infer_cast_file(a.infer_cast, apply=a.apply)
    elif a.text:
        sc = {"i2v_prompt": a.text, "text": "", "cast": [x for x in a.cast.split(",") if x],
              "on_screen": a.cast.split(",")[0] if a.cast else "", "scene": a.scene}
        print(compose(sc, a.move or None))
    else:
        ap.print_help()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
