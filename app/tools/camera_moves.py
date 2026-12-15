#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""运镜提示词库：把「28式运镜」整理成可复用的中文提示词片段，供 i2v_gen.py 拼装。

为什么要有这个文件
------------------
画面静帧已经很精致，动起来却还是有「AI味」，问题通常不在模型，而在运镜没写进提示词。
专业运镜提示词的三段结构（照抄就能用）：

    运镜动作（含起止 + 速度） + 画面要求（主体做什么） + 画质锚点（定场句）

本模块负责第一段和第三段，第二段是 video.json 里每镜的 `i2v_prompt`（主体动作）。

分级（`wan` 字段）很重要
------------------------
本项目的 i2v 是 Wan2.1 I2V-14B **480P fp8 + lightx2v 4 步蒸馏**，832x480、65~81 帧。
它擅长「小幅、平滑、单一方向」的运镜，做不了大范围多轴复合运动：

    A  稳出：4 步蒸馏下也基本不崩，可以直接用（默认只在这些里挑）
    B  能出但形变大：中景以上、别指望一次过，崩了就换回 A 级
    C  做不出来：写进 i2v 只会得到一团糊，应该改用后期/换机位/静态转场

`C` 级条目保留在库里是当**分镜词汇表**用（写拍摄说明、跟剪辑沟通），不是给 i2v 用的。
别把它当灵丹妙药——运镜越花，画面越容易散；一镜一个动作才稳。

用法
----
    # 看全部预设（带分级）
    py tools\\camera_moves.py --list
    # 只看 A 级
    py tools\\camera_moves.py --list --grade A
    # 干跑：打印某集每镜最终会送进 Wan 的完整提示词（不占显卡）
    py tools\\camera_moves.py --check projects\\shortdrama\\第九特区\\ep01\\video.json
"""
import argparse
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

# 画质锚点：文章里的「电影级8K超写实，画面平稳无抖动」在本项目落地的版本。
# 832x480 的源写 8K 没有实际意义，但对文本编码器仍是有效的定场句，所以保留质感的词、去掉分辨率。
ANCHOR = "电影级画质，超写实细节，清晰锐利，光影层次分明，画面平稳不抖动"

# 动感镜头专用的锚点：这类镜头本来就要动态模糊，套「平稳不抖」会自相矛盾
ANCHOR_DYN = "电影级画质，超写实细节，动态模糊自然，节奏凌厉，主体清晰可辨"


def _m(key, cn, use, move, wan="A", anchor=None, note=""):
    return dict(key=key, cn=cn, use=use, move=move, wan=wan, anchor=anchor, note=note)


# ── 一、基础核心：推拉摇移（最容易写糊，核心是写清起止、写明速度）────────────
MOVES = [
    _m("push_in_slow", "缓慢推镜", "情绪递进、对话前铺垫、高潮蓄力",
       "镜头缓慢匀速向前推进，从全景推到人物近景，速度平缓不变"),
    _m("push_in_accel", "加速推镜", "由缓到快，视线突然被钉住",
       "镜头先缓慢推进，随后逐渐加速推向人物面部，节奏由缓转急"),
    _m("push_in_quick", "冲击推镜", "质问、压迫、猛的一下",
       "镜头快速向前推进半秒后刹住，由中景猛推到面部特写，冲击力强"),
    _m("pull_out_slow", "缓慢拉镜", "结尾收束、揭示环境、抽离情绪",
       "镜头从人物近景匀速向后拉远至全景，环境逐渐完整展开，速度平缓"),
    _m("pull_out_fast", "急速后拉", "灾难、反转、真相揭示",
       "镜头急速向后拉远，人物迅速变小，环境扑面而来，速度由慢转快",
       "B"),
    _m("pan_right", "横摇（右）", "场景介绍、视线转移",
       "机位固定不动，镜头从左向右平稳横摇，景物依次滑过画面"),
    _m("pan_left", "横摇（左）", "场景介绍、视线转移",
       "机位固定不动，镜头从右向左平稳横摇，景物依次滑过画面"),
    _m("tilt_up", "上摇（脚→头）", "角色登场、由局部到全貌",
       "机位固定不动，镜头自下而上缓慢摇起，从人物下身摇到面部"),
    _m("tilt_down", "下摇（头→脚）", "打量、审视、压迫",
       "机位固定不动，镜头自上而下缓慢摇落，从人物面部摇到桌面或下身"),
    _m("dolly_lateral", "平行横移", "人物行走、边走边说、过场",
       "镜头与主体保持平行侧向平移，随人物行进方向移动，背景缓缓流动"),
    _m("track_follow", "跟拍", "跟随人物走动",
       "镜头跟随主体同步前进，全程保持中景距离，人物始终在画面偏中位置"),

    # ── 二、经典进阶：电影感主力 ──────────────────────────────────────────
    _m("hover_zoom", "悬停变焦", "发现关键线索、点面兼顾",
       "镜头先短暂悬停展示整体，再快速变焦推向主体细节，点面兼顾"),
    _m("arc_push", "轨道弧形推镜", "对话戏、情感戏，比直线更柔",
       "镜头沿弧形轨道缓慢环绕推进，始终锁定主体，运动柔缓有呼吸感", "A"),
    _m("push_side_slow", "侧拍慢推", "台词戏、走心情绪",
       "从侧前方约四十五度角平稳慢推靠近人物，节奏均匀，情绪递进"),
    _m("low_angle_push", "低角度仰拍推", "强者登场、压迫感",
       "低机位贴近桌面高度仰角拍摄，镜头稳稳向前推进，强化主体气势",
       "B"),
    _m("backlight_push", "逆光推镜", "英雄归来、高光登场",
       "逆光环境中镜头匀速向前推进，人物轮廓泛起亮边光晕，呈半剪影",
       "A"),
    _m("gimbal_follow", "稳定跟拍", "叙事主镜头",
       "镜头以云台级稳定性同步跟随主体运动轨迹，全程无抖动", "A"),
    _m("handheld_follow", "手持跟拍", "纪实感、惊慌奔跑",
       "手持拍摄轻微晃动地跟随人物，画面带自然呼吸感起伏", "B"),
    _m("back_follow", "背影跟拍", "代入视角、暗示跟踪",
       "镜头位于人物身后跟随前进，只能看到背影，前方空间逐渐展开", "B"),
    _m("pov_follow", "POV 主观视角", "第一人称代入、追逐",
       "第一人称主观视角跟随角色前行，画面带自然呼吸感起伏", "B"),
    _m("whip_pan", "甩镜（急摇）", "场景硬切、冲击衔接",
       "镜头急速横向甩动，画面被强烈动态模糊拉糊，随后在下一画面停稳",
       "B", ANCHOR_DYN),

    # ── 三、特色创意：名场面制造机 ────────────────────────────────────────
    _m("rise_backlight", "逆光升高后拉", "开篇立世界、结尾收情绪",
       "镜头从人物近景的逆光中缓缓升高并向后拉开，展开至大全景", "B"),
    _m("vertical_rise", "垂直拉升", "空间展示、情绪沉降",
       "镜头垂直向上平稳拉升，无旋转无颠簸，空间层次逐步展开", "B"),
    _m("ground_slide", "贴地滑行", "豪车、步战、仪式感",
       "超低机位贴近地面平稳向前滑行，地面纹理快速掠过", "B"),
    _m("rack_focus", "虚实焦切换（焦点呼吸）",
       "视线引导、剧情转折、前景物体与人物切换",
       "机位固定不动，焦点在前景物体与人物面部之间来回切换，虚实如呼吸",
       "B"),
    _m("push_to_eyes", "瞳孔特写推", "震惊、瞳孔缩放",
       "镜头从中景面部继续向前推到眼部大特写，睫毛与瞳孔清晰可辨", "B"),
    _m("push_pull_breath", "呼吸式推拉", "内心挣扎、犹豫",
       "镜头向前推近一点后短暂停顿，再缓缓退回原位，如呼吸起伏"),

    # ── 四、通用高级：转场与质感的粘合剂 ──────────────────────────────────
    _m("still_breath", "呼吸运镜", "情绪特写、氛围空镜，静态画面也活着",
       "机位极轻微前后浮动，幅度很小、速度缓慢，无明显位移，如呼吸节奏"),
    _m("rise_pan_compound", "升降横移复合", "宏大场景开篇",
       "镜头同时进行垂直升降与水平横移，画面保持水平不倾斜", "B"),
    _m("occlude_transition", "遮挡无缝转场", "借前景遮挡切换时空",
       "镜头推进到前景物体完全遮挡画面，再从遮挡物另一侧穿出进入新空间",
       "B"),

    # ── C 级：Wan2.1 I2V 做不出来，留着当分镜词汇（别写进 i2v）────────────
    _m("orbit_360", "环绕运镜", "角色登场、立威（本管线改用 B 级低角度推）",
       "低角度快速环绕主体一圈，光影随镜头扫过人物", "C",
       note="Wan 480p 环绕必然糊脸，改成低角度仰拍推近"),
    _m("bullet_time", "子弹时间", "高能定格（本管线改用时间凝滞）",
       "主体凝固在画面中心，镜头三百六十度环绕，四周飞溅物悬停", "C",
       note="需要多机位/慢动作插件，Wan 单帧序列做不出"),
    _m("hitchcock", "希区柯克变焦", "心理失衡、惊变瞬间",
       "镜头推进主体的同时背景向后退去，主体大小不变而背景透视变形", "C",
       note="Wan 没有焦距参数，硬写只会整体变形"),
    _m("fpv", "FPV 穿越机", "城市穿梭、战斗追逃",
       "第一人称高速飞行，穿梭俯冲绕过障碍物，画面带动态模糊", "C"),
    _m("spiral_dive", "螺旋俯冲", "高能动作",
       "镜头高速俯冲坠向主体并做三百六十度螺旋环绕", "C"),
    _m("god_view", "上帝视角", "宏大叙事、人渺小世界大",
       "九十度垂直俯拍，镜头缓慢拉高鸟瞰全局", "B",
       note="静态俯拍图很稳，但「拉高」在 i2v 里会丢地面细节"),
    _m("snake_push", "蛇形推进", "悬疑、追逐",
       "镜头沿 S 形路线左右摆动向前推进，轨迹弯曲", "C"),
    _m("spin", "旋转镜头", "眩晕、时空切换",
       "镜头以每秒一百八十度匀速旋转", "C"),
    _m("fall_free", "坠落失重", "跌落、失重",
       "画面随角色一同向下坠落，四周景物向上飞掠", "C"),
]

MOVES_BY_KEY = {m["key"]: m for m in MOVES}

# video.json 里的 `camera` 字段是 Remotion 的 Ken Burns 兜底动画名，
# 没有显式 `move` 时按它映射到最接近的运镜预设。
CAMERA_MAP = {
    "zoomIn": "push_in_slow",
    "zoomOut": "pull_out_slow",
    "panRight": "pan_right",
    "panLeft": "pan_left",
    "panUp": "tilt_up",
    "panDown": "tilt_down",
    "still": "still_breath",
}

# 旧视频 prompt 里常混着「镜头极缓推近」这类运镜句，而且不一定在末尾。
# 运镜句统一由本模块给，主体动作句里必须清掉，否则两句话会互相打架。
_CAM_PART = re.compile(r"镜头|机位|推近|后拉|横移|横摇|摇起|俯拍|仰拍")
# 「背对镜头/面对镜头/看向镜头」是人物动作，不是运镜指令，不能整句误删
_SUBJ_LENS = re.compile(r"(?:背对|面对|正对|对着|看向|望向|直视|望着|冲着|转向|朝向|盯着|抬头看|低头看)镜头")
_TAIL_PUNCT = "，,、。.；; 　"


def get(key):
    m = MOVES_BY_KEY.get(key)
    if m is None:
        raise KeyError(f"未知运镜预设 {key!r}，可选：{', '.join(MOVES_BY_KEY)}")
    return m


def pick(sc):
    """给一个 scene 选运镜 key：显式 move > camera 字段映射 > 默认缓慢推镜。

    注意：`camera` 是 Remotion 的 Ken Burns 兜底动画名，不代表分镜意图。
    整集连续的分镜决策请用 plan()，它会带上下文（前后镜、情绪、是否换场）。
    """
    if sc.get("move"):
        return sc["move"]
    return CAMERA_MAP.get(sc.get("camera") or "", "push_in_slow")


def plan(shots, respect_explicit=True):
    """按顺序给整集分镜：返回 [(key, 理由), ...]，与 shots 等长。

    带上下文：谁先登场、上一镜用了什么、这句台词多长、是不是换场。
    """
    out = []
    seen, prev, moves = set(), None, []
    n = len(shots)
    for i, sc in enumerate(shots, 1):
        if respect_explicit and sc.get("move") in MOVES_BY_KEY:
            key, why = sc["move"], "手工指定"
        else:
            key, why = suggest(sc, idx=i, total=n, prev=prev,
                               seen_chars=seen, prev_moves=moves)
        out.append((key, why))
        who = sc.get("on_screen")
        if who:
            seen.add(who)
        moves.append(key)
        prev = sc
    return out


def strip_camera_clause(text):
    """把主体动作句里的运镜描述拆掉，只留「他做了什么」。"""
    parts = re.split(r"[，,]", text or "")
    keep = []
    for p in parts:
        if not p.strip():
            continue
        probe = _SUBJ_LENS.sub("", p)
        if _CAM_PART.search(probe):
            continue
        keep.append(p)
    return "，".join(keep).strip(_TAIL_PUNCT)


def compose(content, key, anchor=None):
    """拼最终提示词：主体动作 + 运镜句 + 画质锚点。"""
    m = get(key)
    parts = [strip_camera_clause(content), m["move"]]
    tail = anchor if anchor is not None else (m["anchor"] or ANCHOR)
    if tail:
        parts.append(tail)
    return "，".join(p for p in parts if p)


# ── 分镜决策：按剧情/场景挑运镜 ──────────────────────────────────────────
# 一集里 17 镜全写 zoomIn，观众看到的就是「PPT 缓慢放大」，这就是 AI 味的来源。
# 下面这套规则把「这一镜在剧情里干什么」翻译成运镜，并且强制轮换，避免同一动作连用。

HOT_EMO = {"angry", "surprised", "fearful", "disgusted"}   # 高张力情绪
SHORT_LINE = 6          # 台词字数 ≤ 此值，片段不足 1 秒，做不完一个推拉
_ROTATE = ["arc_push", "push_side_slow", "push_in_slow", "dolly_lateral"]
# 台词里的「压迫信号」：问句、命令、威胁词。emo 标签常常缺，文字比标签稳。
_QUEST = ("？", "?", "吗", "怎么", "为什么", "是不是")
_THREAT = ("收拾", "麻烦", "滚", "死", "杀", "打", "别", "少来", "闭嘴", "规矩")
_WIDE = ("wide", "establishing", "street", "city", "corridor", "room", "office door",
         "大全", "远景", "街", "走廊")
_FULLBODY = ("full body", "full-body", "head to toe", "全身", "站姿", "wide shot", "long shot")
# 静帧已经是近景/特写时，摇起、拉升这类要大范围画面的运镜会把画面拉崩
_NARROW = ("close up", "close-up", "medium close", "detail", "face filling")


def _emo(sc):
    e = sc.get("emo") or {}
    return {k: float(v) for k, v in e.items() if isinstance(v, (int, float))}


def _line(sc):
    """台词字段在不同阶段叫法不同：shots.json 用 text，video.json 用 narration。"""
    return (sc.get("text") or sc.get("narration") or sc.get("line") or "").strip()


def _tension(sc):
    """这一句台词的张力（0~1）：情绪标签 × 文字信号。"""
    text = _line(sc)
    emo = _emo(sc)
    t = sum(v for k, v in emo.items() if k in HOT_EMO)
    if any(q in text for q in _QUEST):
        t += 0.25
    if any(w in text for w in _THREAT):
        t += 0.25
    if "！" in text or "!" in text:
        t += 0.15
    return min(1.0, t)


def suggest(sc, idx=1, total=1, prev=None, seen_chars=None, prev_moves=()):
    """按剧情给这一镜挑运镜。返回 (key, 理由)。

    优先级：段落位置 > 镜头类型（空镜/物件/人物）> 情绪张力 > 台词长短 > 轮换。
    默认只在 wan=='A' 的预设里挑，保证 Wan2.1 I2V 480p 出得来。
    """
    seen_chars = seen_chars or set()
    prev_moves = list(prev_moves)
    who = sc.get("on_screen") or ""
    text = _line(sc)
    visual = (sc.get("visual") or "").lower()
    emo = _emo(sc)
    hot = _tension(sc)
    calm = emo.get("calm", 0.0)
    empty = not who                                   # 空镜 / 物件镜
    wide = any(w in visual for w in _WIDE)
    new_scene = prev is not None and sc.get("scene") != prev.get("scene")

    def pick_alt(first):
        """轮换：本集用得最少的优先；上一镜用过的扣一分；同分优先 first。

        只在一集里 4 种「缓推类」之间均匀分配，观众才不觉得同一招重复。
        """
        cands = [first] + [k for k in _ROTATE if k != first]
        cands = [k for k in cands if get(k)["wan"] == "A"]
        if not cands:
            return first
        last = prev_moves[-1] if prev_moves else None
        return min(cands, key=lambda k: (prev_moves.count(k) + (1 if k == last else 0),
                                         k != first))

    def R(k, why):
        """理由里带上真正选中的运镜名，避免轮换后理由对不上。"""
        return k, f"{get(k)['cn']}｜{why}"

    # 1) 收尾镜：把观众从人物身上推回世界
    if idx == total and total > 1:
        return R("pull_out_slow", "收尾：由近及远收束，环境接管画面")

    # 2) 开场镜：先交代空间，再进入人物
    if idx == 1:
        if empty:
            if wide:
                return R("pan_right", "开场空镜：横摇扫过环境，交代空间与时代")
            return R("push_in_slow", "开场：缓慢推入，把注意力收紧到主体")
        return R("arc_push", "开场有人物：弧形缓推，柔缓地带观众进场")

    # 3) 物件/线索镜：这一镜是剧情支点，要停住看
    if empty and not wide:
        if "detail" in visual or text:
            return R("hover_zoom", "道具/线索镜：悬停后变焦落到关键物，点面兼顾")
        return R("still_breath", "空镜氛围：极轻微呼吸浮动，画面安静但不死")

    # 4) 换场的大空镜：用横向运动把观众带到新空间
    if empty and new_scene:
        return R("pan_right" if idx % 2 else "pan_left", "换场空镜：横摇过渡，空间自然展开")

    # 5) 人物首次登场：静帧本来就是全身才给仰拍（脚→头），近景就弧形推
    narrow = any(w in visual for w in _NARROW)
    if who and who not in seen_chars:
        if any(w in visual for w in _FULLBODY) and not narrow:
            return R("tilt_up", f"{who} 首次登场：自下而上摇起，先给身架再给脸")
        return R("arc_push", f"{who} 首次登场：弧形缓推，稳当地把人物立住")

    # 6) 高张力（怒吼、逼问、威胁）：加速推镜，把压迫感顶上去
    if hot >= 0.6:
        return R(pick_alt("push_in_accel"), "情绪张力高：由缓转急，压力递进")

    # 7) 短促台词（「没有。」这种）：片段不到 1 秒，做不完推拉，越小越真
    if text and len(text) <= SHORT_LINE:
        return R("still_breath", f"短台词（{len(text)} 字）：几乎静止，只有呼吸和细微表情")

    # 8) 平静对白：侧向缓推 / 弧推轮换，避免一路正对镜头放大
    if calm >= 0.3:
        return R(pick_alt("push_side_slow"), "平静对白：侧向缓推类，情绪克制不走样")

    # 9) 兜底：轮换
    return R(pick_alt(_ROTATE[idx % len(_ROTATE)]), "常规叙事：缓推类轮换，避免整集同一动作")


# 景别/构图建议：静帧要按「接下来怎么动」留余地，否则 i2v 一推就出画。
# 这里只写构图余量，不重复写景别（景别已经在 visual 里），避免两句互相打架。
FRAMING = {
    "push_in_slow": "framed with wide margins and clear headroom so the camera can push in",
    "push_in_accel": "framed with clear space around the head so a push-in has somewhere to land",
    "pull_out_slow": "tightly framed with the wider surroundings still readable at the edges",
    "pull_out_fast": "tightly framed with the environment readable at the edges",
    "pan_right": "continuous scenery filling both sides of the frame, nothing cut off",
    "pan_left": "continuous scenery filling both sides of the frame, nothing cut off",
    "tilt_up": "feet and head both inside the frame, subject centred horizontally",
    "tilt_down": "head near the top of the frame with the desk and hands below",
    "dolly_lateral": "subject slightly off-centre with walking room ahead",
    "track_follow": "subject off-centre with open space in the direction of travel",
    "hover_zoom": "surrounding context still visible around the object, object not cropped",
    "arc_push": "three-quarter view with space around the subject on the arc side",
    "push_side_slow": "three-quarter view with clean space in front of the face",
    "low_angle_push": "low camera position looking slightly up, headroom above the subject",
    "backlight_push": "backlit rim light on the subject outline, space around the silhouette",
    "still_breath": "symmetrical locked-off composition, shallow depth of field",
    "rack_focus": "a foreground object and the face clearly separated in depth",
    "vertical_rise": "clear vertical structure from ground level up to the skyline",
    "rise_backlight": "subject in the lower third with open sky above for the rise",
    "ground_slide": "very low ground-level view with strong foreground surface texture",
    "occlude_transition": "a large foreground object filling one side of the frame",
    "push_in_quick": "framed with clear space around the face for a fast punch-in",
    "gimbal_follow": "subject moving through frame with clean space ahead of them",
    "handheld_follow": "subject in motion with the surrounding space visible on all sides",
    "back_follow": "over-the-shoulder view of the subject with the space ahead visible",
    "pov_follow": "first-person framing with hands or foreground edges visible at the bottom",
    "whip_pan": "strong horizontal scenery in both directions, subject sharp in the centre",
    "push_to_eyes": "eyes sharp and centred with space above and below the face",
    "push_pull_breath": "medium framing with balanced space around the subject",
    "rise_pan_compound": "wide framing with clear vertical and horizontal structure on both axes",
    "orbit_360": "subject centred with complete surroundings readable on all sides",
    "bullet_time": "subject frozen in the centre with flying debris or particles around",
    "hitchcock": "long straight corridor or aligned architecture receding behind the subject",
    "fpv": "wide forward-facing view down a corridor, street or alley with visible depth",
    "spiral_dive": "high vantage looking down at the subject with surroundings far below",
    "god_view": "top-down overhead view with the ground plane filling the frame",
    "snake_push": "winding path or corridor visible ahead of the subject",
    "spin": "symmetrical subject centred with even light on both sides",
    "fall_free": "subject with open vertical space above and rising scenery around them",
}
DEFAULT_FRAMING = "balanced cinematic composition with space around the subject for camera movement"


def framing(sc, key=None):
    """给文生图的构图/景别建议（英文，直接进 SDXL prompt）。"""
    k = key or pick(sc)
    return FRAMING.get(k, DEFAULT_FRAMING)


def _load(path):
    """支持 shots.json（{shots:[...]}）和 video.json（{scenes:[...]}）。"""
    import json
    cfg = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    return cfg, (cfg.get("shots") or cfg.get("scenes") or [])


def check(cfg_path):
    """干跑：打印每镜的运镜决策 + 最终送进 Wan 的完整提示词，不碰显卡。"""
    cfg, scenes = _load(cfg_path)
    dec = plan(scenes)
    print(f"{'镜':<4}{'运镜':<16}{'级':<3}{'台词':<22}{'决策理由'}")
    print("-" * 108)
    for i, (sc, (key, why)) in enumerate(zip(scenes, dec), 1):
        m = get(key)
        line = (sc.get("text") or sc.get("narration") or "").replace("\n", " ")
        print(f"{i:<4}{m['cn']:<14}{m['wan']:<4}{line[:20]:<22}{why}")
        print(f"      动作：{strip_camera_clause(sc.get('i2v_prompt') or '') or '（空）'}")
        print(f"      提示词：{compose(sc.get('i2v_prompt') or '', key)}")
        print(f"      构图：{framing(sc, key)}")
    ct = {}
    for key, _ in dec:
        ct[key] = ct.get(key, 0) + 1
    print("\n运镜分布：" + "，".join(f"{get(k)['cn']}×{v}" for k, v in ct.items()))


def apply_to(cfg_path, out_path=None):
    """把决策写回 shots.json 的 `move` 字段（幂等，已手工指定的保留）。"""
    import json
    cfg, scenes = _load(cfg_path)
    dec = plan(scenes)
    changed = 0
    for sc, (key, _) in zip(scenes, dec):
        if sc.get("move") != key:
            sc["move"] = key
            changed += 1
    p = Path(out_path or cfg_path)
    p.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已写入 {changed} 镜的 move 字段 -> {p}")


def main():
    ap = argparse.ArgumentParser(description="运镜提示词库 / 分镜运镜决策")
    ap.add_argument("--list", action="store_true", help="列出全部预设")
    ap.add_argument("--grade", choices=["A", "B", "C"], default="", help="只列某一级")
    ap.add_argument("--check", metavar="JSON", help="干跑：按剧情给每镜挑运镜并打印完整提示词")
    ap.add_argument("--apply", metavar="JSON", help="把决策写回该文件的 move 字段")
    ap.add_argument("--out", default="", help="--apply 的输出路径（默认原地覆盖）")
    a = ap.parse_args()
    if a.check:
        check(a.check)
        return
    if a.apply:
        apply_to(a.apply, a.out or None)
        return
    for m in MOVES:
        if a.grade and m["wan"] != a.grade:
            continue
        print(f"[{m['wan']}] {m['key']:<22} {m['cn']:<16} {m['use']}")
        print(f"      {m['move']}")
        if m["note"]:
            print(f"      ⚠ {m['note']}")
    print(f"\nA=Wan2.1 稳出  B=能出但形变大  C=做不出来（只当分镜词汇）")
    print(f"画质锚点：{ANCHOR}")


if __name__ == "__main__":
    main()
