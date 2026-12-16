#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""P6 · jimeng_pro 模板：古风宅斗 8 镜 / 90s / 9:16 竖屏样板 + 初始化 + 多集量产。

用法:
  python tools/pro_template.py init <ep_dir> [--template gufeng_zhaidou] [--episode 1] [--no-compile] [--force]
  python tools/pro_template.py batch <pilot_ep_dir> <out_root> --episodes 10 [--prefix ep] [--start 2]

模板完全对齐参考方案（docs/guides/jimeng-ai-drama-canvas-study.md）：
  * 台词每句 ≤15 字，逐句 speaker/emotion；
  * 8 镜 ≈90s，0.25s 节拍；每镜指定景别/机位/运镜/动作/转场/模式/关键词/音效；
  * 8 镜档案名 `01_反杀动态` ... `08_雨夜独行`；
  * 风格：东方古典、电影高对比、冷色调 + 暗金；色板 黛青/冷蓝/玄黑/朱红/素白；
  * 音效：大鼓/古琴泛音/烛火/耳光/银针破空/电子脉冲；环境床 + BGM 随人声闪避。
经过确认后，可用 `batch` 把 pilot 的 bible/script 复制成 N 集模板批量出片。
"""
from __future__ import annotations

import argparse
import copy
import json
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import pro_canvas as pc  # noqa: E402
import pro_script as ps  # noqa: E402


def _log(m):
    print(f"[pro_template {time.strftime('%H:%M:%S')}] {m}", flush=True)


def _write_json(p: Path, obj, force=True):
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.is_file() and not force:
        return False
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return True


# ---------------------------------------------------------------- 模板数据

GUOFENG_NEGATIVE = (
    "modern clothing, zipper, glasses, cyberpunk, neon lights, plastic skin, glossy 3D render, "
    "bright cheerful pastel tones, cute chibi, low quality, blurry, jpeg artifacts, watermark, text, "
    "deformed face, twisted features, extra limbs, extra fingers, bad anatomy, "
    "现代服饰, 赛博朋克, 塑料感, 明亮色调, 可爱, 低画质, 水印, 五官扭曲, 多余肢体, 清宫旗头"
)

STYLE = {
    "id": "gufeng_zhaidou_dark",
    "style": (
        "Eastern classical Chinese anime, cinematic high contrast, cold color grading with dark gold accents, "
        "ink-wash inspired textures, refined ancient costumes, dramatic candlelight, 1990s Hong Kong film still mood"
    ),
    "style_en": (
        "Eastern classical Chinese anime, cinematic high contrast, cold color grading with dark gold accents, "
        "ink-wash inspired textures, refined ancient costumes, dramatic candlelight"
    ),
    "negative": GUOFENG_NEGATIVE,
    "palette": ["黛青", "冷蓝", "玄黑", "朱红", "素白", "暗金"],
    "palette_en": ["dark teal", "cold blue", "ink black", "crimson red", "plain white", "dark gold"],
    "quality": "masterpiece, best quality, highly detailed, sharp focus, film grain",
    "lora_weight": 0.7,
    "narrator_voice": "edge:zh-CN-YunjianNeural",
}

CHARACTERS = [
    {
        "id": "suqingyue",
        "name": "苏清月",
        "trigger": "suqingyue, su qingyue",
        "appearance": "十九岁嫡女，眉眼清冷，肤白唇淡，黑发挽成简洁发髻，眼神沉静锐利",
        "appearance_en": (
            "19-year-old noble daughter, cool pale face, sharp calm dark eyes, long black hair in a simple "
            "classical bun with a single silver hairpin, slender figure"
        ),
        "wardrobe": "素白交领襦裙外罩黛青披帛，袖口暗银刺绣",
        "wardrobe_en": (
            "plain white cross-collar hanfu dress with dark teal silk shawl, subtle silver embroidery on cuffs, "
            "no modern accessories"
        ),
        "voice": "edge:zh-CN-XiaoxiaoNeural",
        "pitch": "-4Hz",
        "speed": 1.0,
        "outfit_locked": True,
        "face_features": "清冷鹅蛋脸, 细长凤眼, 淡色唇, 左眉尾一颗小痣",
    },
    {
        "id": "suyuyao",
        "name": "苏玉瑶",
        "trigger": "suyuyao, su yuyao",
        "appearance": "十八岁庶妹，瓜子脸，眼尾上挑，妆容明艳，发间插金步摇",
        "appearance_en": (
            "18-year-old younger half-sister, delicate oval face, upturned charming eyes, bright makeup, "
            "ornate gold buyao hairpin in elaborate black updo"
        ),
        "wardrobe": "朱红绣金齐胸襦裙，披绛纱，佩戴金镯",
        "wardrobe_en": (
            "crimson red high-waisted hanfu dress with gold embroidery, sheer dark red shawl, gold bracelets"
        ),
        "voice": "edge:zh-CN-XiaoyiNeural",
        "pitch": "+3Hz",
        "speed": 1.02,
        "outfit_locked": True,
        "face_features": "瓜子脸, 上挑眼, 红唇, 华丽金步摇",
    },
    {
        "id": "houye",
        "name": "侯爷",
        "trigger": "houye, marquis",
        "appearance": "三十岁上下，身形高大，剑眉薄唇，下颌线冷硬，气场威严",
        "appearance_en": (
            "30-year-old marquis, tall imposing build, sharp sword-like eyebrows, thin lips, hard jawline, "
            "cold authoritative gaze, short black hair tied in a topknot"
        ),
        "wardrobe": "玄黑暗金纹蟒袍，外披玄色大氅，腰束玉带",
        "wardrobe_en": (
            "ink-black avenue robe with dark gold python patterns, black fur-trimmed cloak over shoulders, "
            "jade belt"
        ),
        "voice": "edge:zh-CN-YunyangNeural",
        "pitch": "-3Hz",
        "speed": 0.98,
        "outfit_locked": True,
        "face_features": "剑眉, 薄唇, 冷硬下颌, 高束发",
    },
    {
        "id": "shenmi",
        "name": "神秘人",
        "trigger": "shenmi, mysterious man",
        "appearance": "身形清瘦，面容隐在斗笠阴影下，只露冷白下颌",
        "appearance_en": (
            "lean mysterious man, face hidden under a wide bamboo hat shadow, only pale jawline visible, "
            "black attire"
        ),
        "wardrobe": "玄色夜行衣，斗笠压低，腰间别银针囊",
        "wardrobe_en": (
            "ink-black night-walker outfit, low bamboo hat, silver needle pouch at waist, dark cloak"
        ),
        "voice": "edge:zh-CN-YunxiNeural",
        "pitch": "-2Hz",
        "speed": 0.96,
        "outfit_locked": True,
        "face_features": "斗笠遮脸, 冷白下颌, 玄色衣",
    },
]

SCENES = [
    {
        "id": "su_fu_ting",
        "name": "苏府正厅",
        "location": "苏府正厅，雕花木屏风、朱红长案、青铜烛台",
        "time": "夜",
        "weather": "窗外大雨",
        "props": ["青铜烛台", "青瓷茶盏", "雕花屏风", "朱红长案", "染血密信"],
        "light": "冷蓝月光从格窗透入，烛火暖光在人物侧面跳动",
        "prompt_en": (
            "ancient Chinese noble manor main hall at night, carved wooden folding screen, long crimson lacquer "
            "table, bronze candlesticks with flickering candles, rain streaking outside lattice windows, cold "
            "blue moonlight mixed with warm candle glow, deep teal shadows, dark gold highlights, empty room, "
            "no humans, cinematic film still"
        ),
        "plate_prompt": (
            "ancient Chinese noble manor main hall at night, carved wooden folding screen, long crimson lacquer "
            "table, bronze candlesticks, rain outside lattice windows, cold blue moonlight and warm candle glow, "
            "empty room, no humans, cinematic high contrast, Eastern classical anime background painting"
        ),
    },
    {
        "id": "su_fu_lang",
        "name": "苏府回廊",
        "location": "苏府回廊，木柱挂灯，廊外雨帘",
        "time": "夜",
        "weather": "大雨",
        "props": ["廊灯", "雨水", "木栏", "玉佩"],
        "light": "廊灯昏黄，雨幕反射冷蓝光",
        "prompt_en": (
            "ancient Chinese mansion covered corridor at rainy night, wooden pillars, hanging paper lanterns, "
            "curtain of rain outside, wet stone floor reflecting cold blue light, empty corridor, no humans, "
            "cinematic film still, dark teal and dark gold palette"
        ),
        "plate_prompt": (
            "ancient Chinese mansion covered corridor at rainy night, wooden pillars, hanging paper lanterns, "
            "heavy rain outside, wet stone floor reflections, empty corridor, no humans, cinematic high contrast"
        ),
    },
    {
        "id": "su_fu_yuan",
        "name": "苏府庭院",
        "location": "苏府庭院，青石小径、芭蕉、远处灯火楼阁",
        "time": "夜",
        "weather": "雨",
        "props": ["油纸伞", "青石小径", "芭蕉", "远处楼阁灯火"],
        "light": "雨夜冷蓝主调，远处灯火暗金点缀",
        "prompt_en": (
            "ancient Chinese courtyard on a rainy night, wet stone path, banana leaves, distant lit pavilion "
            "glowing dark gold, cold blue rain atmosphere, oil-paper umbrella leaning at gate, empty courtyard, "
            "no humans, cinematic film still, deep teal shadows"
        ),
        "plate_prompt": (
            "ancient Chinese courtyard on a rainy night, wet stone path, banana leaves, distant pavilion lights, "
            "cold blue rain atmosphere, empty courtyard, no humans, cinematic high contrast background painting"
        ),
    },
]

PROJECT = {
    "title": "苏府反杀夜",
    "format": "jimeng_pro",
    "profile": "jimeng_pro",
    "episode": 1,
    "canvas": {
        "width": 1080, "height": 1920, "fps": 25, "aspect": "9:16",
        "keyframe_width": 720, "keyframe_height": 1280,
    },
    "duration_mode": "target",
    "target_duration": 90,
    "beat_s": 0.25,
    "max_line_chars": 15,
    "narrator_voice": "edge:zh-CN-YunjianNeural",
    "voice_speed": 1.0,
    "color_grade": {"preset": "retro_film_dark"},
    "subtitle": {
        "font": "auto", "dialogue_size": 42, "inner_size": 26,
        "dialogue_margin_v": 150, "inner_margin_l": 36,
        "outline": 3, "max_chars": 16, "box": False, "bold": True,
    },
    "audio_design": {
        "ambience": [
            {"type": "room", "gain_db": -34, "duck": True},
            {"type": "rain", "gain_db": -31, "duck": True},
        ],
        "bgm": {"preset": "tense_guqin", "gain_db": -29, "duck": True, "loop": True},
        "events": [],
    },
}

SCRIPT = {
    "title": "苏府反杀夜",
    "episode": 1,
    "duration_mode": "target",
    "target_duration": 90,
    "beat_s": 0.25,
    "max_line_chars": 15,
    "logline": "被庶妹害死的嫡女苏清月重生在被泼毒茶的夜晚，反手做局，逼侯爷交出旧案密信与兵符。",
    "shots": [
        {
            "id": "s01",
            "scene": "su_fu_ting",
            "chars": ["suqingyue"],
            "shot_size": "中近",
            "angle": "平视",
            "camera_move": "推",
            "camera_directive": "slow push in towards her face, candle flame trembling, steady frame",
            "duration": 12,
            "action": "苏清月被推倒在地，掌心攥紧碎瓷片，缓缓抬头，眼中寒光乍现",
            "action_en": (
                "Su Qingyue struggles up from the floor, palm clenched around a shard of broken porcelain, "
                "slowly raises her head, cold resolve awakening in her eyes, candlelight flickers"
            ),
            "dialogue": [
                {"speaker": "画外音", "text": "这一世，我先要你的命。", "emotion": "冷冽", "inner": True},
                {"speaker": "suqingyue", "text": "妹妹，这杯茶该你喝了。", "emotion": "冷笑"},
            ],
            "transition": "fade",
            "mode": "i2v",
            "keywords": ["碎瓷片", "烛火", "抬头", "冷冽眼神", "逆转"],
            "shot_keywords_en": ["broken porcelain shard", "flickering candle flame", "raising head slowly", "cold determined eyes"],
            "sfx": [
                {"type": "烛火", "at": "cut", "gain_db": -20},
                {"type": "低频心跳", "at": "speech", "gain_db": -22},
            ],
            "archive_name": "01_反杀动态",
            "ref_key": "A",
        },
        {
            "id": "s02",
            "scene": "su_fu_ting",
            "chars": ["suqingyue", "suyuyao"],
            "shot_size": "中",
            "angle": "双人平视",
            "camera_move": "固定",
            "camera_directive": "static camera, slight handheld tension, two-shot facing each other",
            "duration": 10,
            "action": "苏玉瑶端着茶盏步步逼近，苏清月忽然抬手扣住她的手腕",
            "action_en": (
                "Su Yuyao walks closer holding a porcelain teacup with a sweet poisonous smile, "
                "Su Qingyue suddenly catches her wrist, both frozen in confrontation"
            ),
            "dialogue": [
                {"speaker": "suyuyao", "text": "姐姐，认命吧。", "emotion": "嘲讽"},
                {"speaker": "suqingyue", "text": "可惜，我不认。", "emotion": "冷笑"},
            ],
            "transition": "candle_flash",
            "mode": "i2v",
            "keywords": ["双人对峙", "毒茶", "扣腕", "烛光"],
            "shot_keywords_en": ["two women confrontation", "teacup", "grabbing wrist", "candle flash"],
            "sfx": [
                {"type": "酒杯碰撞", "at": "speech", "gain_db": -16},
                {"type": "压抑弦乐", "at": "cut", "gain_db": -22},
            ],
            "archive_name": "02_对峙动态",
            "ref_key": "A",
        },
        {
            "id": "s03",
            "scene": "su_fu_ting",
            "chars": ["suqingyue", "suyuyao"],
            "shot_size": "特",
            "angle": "平视",
            "camera_move": "手持",
            "camera_directive": "tight handheld shot on hands and teacup, sudden splash, subtle impact shake",
            "duration": 11,
            "action": "苏清月反手将茶盏泼向苏玉瑶，碎瓷四溅，反手一记耳光",
            "action_en": (
                "Su Qingyue reverses the teacup and splashes poisoned tea onto Su Yuyao's face, "
                "porcelain shatters, then a sharp slap, fabric and hair whip with the motion"
            ),
            "dialogue": [
                {"speaker": "suqingyue", "text": "这杯毒茶，还你。", "emotion": "冷厉"},
            ],
            "transition": "match_action",
            "mode": "i2v",
            "keywords": ["泼茶", "碎瓷", "耳光", "特写手部"],
            "shot_keywords_en": ["splashing tea", "shattering porcelain", "slap impact", "close-up"],
            "sfx": [
                {"type": "酒杯碎裂", "at": "speech", "gain_db": -10},
                {"type": "耳光", "at": "speech", "delta": 0.9, "gain_db": -8},
            ],
            "archive_name": "03_泼茶动态",
            "ref_key": "A",
        },
        {
            "id": "s04",
            "scene": "su_fu_ting",
            "chars": ["houye", "suyuyao"],
            "shot_size": "中",
            "angle": "俯拍",
            "camera_move": "横移",
            "camera_directive": "slow lateral tracking as he steps through the doorway, cloak sweeping, high angle",
            "duration": 12,
            "action": "侯爷踏入门槛，玄黑大氅带起冷风，苏玉瑶跪地哭诉",
            "action_en": (
                "The Marquis steps over the threshold in ink-black cloak, cold wind lifts the fabric, "
                "Su Yuyao drops to her knees crying and clutching his sleeve"
            ),
            "dialogue": [
                {"speaker": "houye", "text": "苏清月，你太放肆。", "emotion": "冷怒"},
                {"speaker": "suyuyao", "text": "侯爷，她要杀我！", "emotion": "哭诉"},
            ],
            "transition": "cut",
            "mode": "i2v",
            "keywords": ["侯爷入场", "玄黑大氅", "跪地哭诉", "雨夜"],
            "shot_keywords_en": ["marquis entering", "black cloak", "kneeling woman crying", "rainy doorway"],
            "sfx": [
                {"type": "利刃出鞘", "at": "cut", "gain_db": -19},
                {"type": "雨滴", "at": "cut", "gain_db": -22},
            ],
            "archive_name": "04_侯爷入场",
            "ref_key": "B",
        },
        {
            "id": "s05",
            "scene": "su_fu_ting",
            "chars": ["suqingyue", "houye"],
            "shot_size": "近",
            "angle": "仰拍",
            "camera_move": "推",
            "camera_directive": "slow low-angle push in on Su Qingyue, she tosses the bloodstained letter",
            "duration": 12,
            "action": "苏清月将染血密信甩到侯爷面前，烛火猛地一跳",
            "action_en": (
                "Su Qingyue calmly tosses a bloodstained sealed letter onto the table before the Marquis, "
                "candle flames leap sharply, his expression stiffens"
            ),
            "dialogue": [
                {"speaker": "suqingyue", "text": "侯爷，先看这个。", "emotion": "平静"},
                {"speaker": "houye", "text": "这是……密信？", "emotion": "震惊"},
            ],
            "transition": "cut",
            "mode": "i2v",
            "keywords": ["密信", "甩信", "烛火跳动", "仰拍"],
            "shot_keywords_en": ["bloodstained letter", "tossing paper", "candle flare", "low angle"],
            "sfx": [
                {"type": "纸张飘落", "at": "speech", "gain_db": -14},
                {"type": "爆发鼓点", "at": "cut", "gain_db": -16},
            ],
            "archive_name": "05_密信反击",
            "ref_key": "A",
        },
        {
            "id": "s06",
            "scene": "su_fu_lang",
            "chars": ["shenmi"],
            "shot_size": "中",
            "angle": "侧面",
            "camera_move": "跟",
            "camera_directive": "tracking shot following the mysterious man along the corridor into rain",
            "duration": 11,
            "action": "廊下黑衣人收起银针，转身没入雨幕，只留下一枚玉佩",
            "action_en": (
                "Under the corridor lanterns the mysterious man in bamboo hat retracts a silver needle, "
                "turns and vanishes into the rain curtain, leaving a jade pendant on the railing"
            ),
            "dialogue": [
                {"speaker": "shenmi", "text": "苏姑娘，好手段。", "emotion": "低沉"},
            ],
            "transition": "wind",
            "mode": "i2v",
            "keywords": ["斗笠", "银针", "雨幕", "玉佩"],
            "shot_keywords_en": ["bamboo hat", "silver needle", "rain curtain", "jade pendant"],
            "sfx": [
                {"type": "银针破空", "at": "speech", "gain_db": -12},
                {"type": "风声", "at": "cut", "gain_db": -23},
            ],
            "archive_name": "06_雨廊暗影",
            "ref_key": "B",
        },
        {
            "id": "s07",
            "scene": "su_fu_ting",
            "chars": ["houye", "suqingyue"],
            "shot_size": "中近",
            "angle": "平视",
            "camera_move": "固定",
            "camera_directive": "static medium close-up two-shot, subtle tense breathing, candle shadows",
            "duration": 10,
            "action": "侯爷捏紧密信，眼神从震怒转为忌惮，缓缓坐回主位",
            "action_en": (
                "The Marquis crushes the letter in his fist, his fury turning to wary calculation, "
                "slowly lowering himself into the main seat while Su Qingyue watches unmoved"
            ),
            "dialogue": [
                {"speaker": "houye", "text": "此事，情不可外传。", "emotion": "低沉"},
                {"speaker": "suqingyue", "text": "我要侯府兵符。", "emotion": "平静"},
            ],
            "transition": "dissolve",
            "mode": "i2v",
            "keywords": ["捏信", "忌惮眼神", "坐回主位", "筹码"],
            "shot_keywords_en": ["crushed letter", "wary eyes", "sitting back", "tension"],
            "sfx": [
                {"type": "低频心跳", "at": "speech", "gain_db": -20},
                {"type": "压抑弦乐", "at": "cut", "gain_db": -22},
            ],
            "archive_name": "07_旧案交易",
            "ref_key": "A",
        },
        {
            "id": "s08",
            "scene": "su_fu_yuan",
            "chars": ["suqingyue"],
            "shot_size": "全",
            "angle": "平视",
            "camera_move": "拉",
            "camera_directive": "slow pull out as she walks into the rain holding an oil-paper umbrella, looks back",
            "duration": 12,
            "action": "苏清月撑伞走进雨夜，回眸望向灯火通明的苏府，嘴角浮起冷笑",
            "action_en": (
                "Su Qingyue opens a plain oil-paper umbrella and walks into the rainy courtyard, "
                "glancing back at the brightly lit manor with a faint cold smile, robe hem moving in wind"
            ),
            "dialogue": [
                {"speaker": "suqingyue", "text": "这只是开始。", "emotion": "冷笑"},
            ],
            "transition": "fade_black",
            "mode": "i2v",
            "keywords": ["油纸伞", "回眸", "雨夜庭院", "冷笑"],
            "shot_keywords_en": ["oil-paper umbrella", "looking back", "rainy courtyard", "faint cold smile"],
            "sfx": [
                {"type": "沉重钟鸣", "at": "cut", "gain_db": -18},
                {"type": "雨", "at": "cut", "gain_db": -26},
            ],
            "archive_name": "08_雨夜独行",
            "ref_key": "A",
        },
    ],
}

TEMPLATES = {"gufeng_zhaidou": {"style": STYLE, "characters": CHARACTERS, "scenes": SCENES,
                               "project": PROJECT, "script": SCRIPT}}


def _apply_episode(proj: dict, script: dict, episode: int, title: str = ""):
    proj = copy.deepcopy(proj)
    script = copy.deepcopy(script)
    proj["episode"] = episode
    script["episode"] = episode
    if title:
        proj["title"] = title
        script["title"] = title
    else:
        proj["title"] = f"{proj.get('title', 'ep')}_EP{episode:02d}"
    return proj, script


def write_template(ep_dir: Path, template: str = "gufeng_zhaidou", episode: int = 1,
                   title: str = "", force: bool = True) -> dict:
    tpl = TEMPLATES.get(template)
    if not tpl:
        raise SystemExit(f"[pro_template] 未知模板 {template!r}（可用: {', '.join(TEMPLATES)}）")
    ep_dir = Path(ep_dir)
    ep_dir.mkdir(parents=True, exist_ok=True)
    proj, script = _apply_episode(tpl["project"], tpl["script"], episode, title)
    _write_json(ep_dir / "bible" / "style.json", tpl["style"], force=force)
    _write_json(ep_dir / "bible" / "characters.json", tpl["characters"], force=force)
    _write_json(ep_dir / "bible" / "scenes.json", tpl["scenes"], force=force)
    _write_json(ep_dir / "project.json", proj, force=force)
    _write_json(ep_dir / "script.json", script, force=force)
    return {"ep_dir": str(ep_dir), "episode": episode, "template": template}


def init(target, template="gufeng_zhaidou", episode=1, title="", force=False, compile_sb=True):
    ep_dir = Path(target).resolve()
    info = write_template(ep_dir, template=template, episode=episode, title=title, force=force)
    _log(f"初始化 {ep_dir}（模板 {template}，EP{episode:02d}）")
    if compile_sb:
        ps.compile_script(ep_dir, strict=False)
    return info


def batch(pilot_dir, out_root, episodes=10, prefix="ep", start=2, template=None, title="",
          force=False, compile_sb=True):
    """以 pilot 为母版克隆出 N 集目录（bible/project/script），逐集编译 storyboard。"""
    pilot = Path(pilot_dir).resolve()
    out_root = Path(out_root).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    made = []
    for k in range(episodes):
        ep_no = start + k
        sub = out_root / f"{prefix}{ep_no:02d}"
        if sub.exists() and not force:
            _log(f"[skip] {sub} 已存在（--force 覆盖模板文件）")
        if pilot.is_dir() and (pilot / "script.json").is_file():
            sub.mkdir(parents=True, exist_ok=True)
            for nm in ("script.json", "project.json"):
                src = pilot / nm
                if src.is_file():
                    d = pc.read_json(src)
                    if isinstance(d, dict):
                        d["episode"] = ep_no
                        if title:
                            d["title"] = f"{title}_EP{ep_no:02d}"
                        elif "title" in d:
                            base = str(d["title"])
                            # 去掉可能已有的 _EPxx 后缀
                            import re
                            base = re.sub(r"_EP\d+$", "", base)
                            d["title"] = f"{base}_EP{ep_no:02d}"
                        _write_json(sub / nm, d, force=True)
            bsrc = pilot / "bible"
            if bsrc.is_dir():
                bdst = sub / "bible"
                if bdst.exists() and force:
                    shutil.rmtree(bdst)
                if not bdst.exists():
                    shutil.copytree(bsrc, bdst)
        else:
            write_template(sub, template=template or "gufeng_zhaidou", episode=ep_no,
                           title=title, force=True)
        if compile_sb:
            ps.compile_script(sub, strict=False)
        made.append(str(sub))
        _log(f"生成 {sub} (EP{ep_no:02d})")
    _log(f"批量模板完成：{len(made)} 集 -> {out_root}")
    return made


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("init")
    p1.add_argument("target")
    p1.add_argument("--template", default="gufeng_zhaidou")
    p1.add_argument("--episode", type=int, default=1)
    p1.add_argument("--title", default="")
    p1.add_argument("--force", action="store_true")
    p1.add_argument("--no-compile", action="store_true")
    p2 = sub.add_parser("batch")
    p2.add_argument("pilot_dir")
    p2.add_argument("out_root")
    p2.add_argument("--episodes", type=int, default=10)
    p2.add_argument("--prefix", default="ep")
    p2.add_argument("--start", type=int, default=2)
    p2.add_argument("--template", default="")
    p2.add_argument("--title", default="")
    p2.add_argument("--force", action="store_true")
    p2.add_argument("--no-compile", action="store_true")
    p3 = sub.add_parser("list")
    a = ap.parse_args()
    if a.cmd == "init":
        init(a.target, template=a.template, episode=a.episode, title=a.title,
             force=a.force, compile_sb=not a.no_compile)
    elif a.cmd == "batch":
        batch(a.pilot_dir, a.out_root, episodes=a.episodes, prefix=a.prefix, start=a.start,
              template=a.template or None, title=a.title, force=a.force,
              compile_sb=not a.no_compile)
    else:
        print("templates:", ", ".join(TEMPLATES))


if __name__ == "__main__":
    main()
