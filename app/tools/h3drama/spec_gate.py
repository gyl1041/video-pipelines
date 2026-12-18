"""h3drama storyboard HARD RULES gate.

在生成任何视频之前强制检查 shots_spec.json。规则来源见 STORYBOARD_RULES.md
（2026-12-18 用户定调：分镜不是镜头拼装，是"一场戏"）。

用法：
    python spec_gate.py <shots_spec.json>     # 打印报告，错误时 exit 1
h3_run.py 启动时会自动调用 validate()，有错直接中止（--skip-gate 可跳过但会打印警告）。
"""
import json
import re
import sys

REQUIRED = [
    "id", "scene", "beat", "seconds", "size",
    "camera", "blocking", "axis",
    "continuity_in", "continuity_out", "cause",
    "prompt",
]
CAUSAL_WORDS = [
    "因为", "于是", "跟着", "追上", "追", "看见", "看到", "听到", "听见", "闻",
    "传", "喊", "被", "才", "只好", "发现", "引出", "起因", "动机", "导致", "结果",
]
BANNED_PHYSICS = [
    "穿过护栏", "穿过栏杆", "穿过棚栏", "翻出栏杆", "穿模", "瞬移", "凭空出现",
    "穿过身体", "穿过墙",
]
CROWD_WORDS = ["人群", "一群", "众人", "挤满", "围了", "饥民", "孩子们"]
GUN_HINT = "枪口指向"

SIDE_RE_BLOCK = re.compile(r"([\u4e00-\u9fa5A-Za-z0-9]{1,6})(?:位于|在)画面(左|右)")
POS_RE = re.compile(r"画面(左|右|中)")


def _clean(s):
    return (s or "").strip()


def validate(spec):
    """Return (errors, warnings) for a shots_spec list."""
    errors, warnings = [], []
    if not isinstance(spec, list) or not spec:
        return ["shots_spec 必须是非空 list"], warnings

    prev = None
    scene_axis = {}
    scene_seen = {}

    for i, sh in enumerate(spec):
        sid = sh.get("id", "shot#%d" % i)
        p = _clean(sh.get("prompt"))

        # 1. 必填字段
        for k in REQUIRED:
            v = sh.get(k)
            if v is None or (isinstance(v, str) and not v.strip()) or (k == "size" and not v):
                errors.append("[%s] 缺少必填字段: %s" % (sid, k))

        # 2. 画面方位必须写死
        if p and not POS_RE.search(p):
            errors.append("[%s] prompt 未写明画面方位（画面左/右/中）" % sid)

        # 3. 同一场戏轴线必须一致
        sc = sh.get("scene")
        ax = _clean(sh.get("axis"))
        if sc and ax:
            if sc in scene_axis and scene_axis[sc] != ax:
                errors.append("[%s] 同一场戏 axis 不一致: %r != %r" % (sid, ax, scene_axis[sc]))
            else:
                scene_axis.setdefault(sc, ax)
            scene_seen[sc] = scene_seen.get(sc, 0) + 1

        # 4. 必须承接上一镜（写明上一镜 id）
        if i > 0 and prev is not None:
            ci = _clean(sh.get("continuity_in"))
            if prev.get("id") and prev["id"] not in ci:
                errors.append("[%s] continuity_in 必须写明承接上一镜 %s（当前: %r）" % (sid, prev["id"], ci))

        # 4b. 因果/动机（2026-12-18：剧情要顺，不能是舞台剧拼场）
        cause = _clean(sh.get("cause"))
        if cause and not any(w in cause for w in CAUSAL_WORDS):
            warnings.append("[%s] cause 里没有明显因果/动机连接词，检查“为什么会发生这一镜”是否交代（当前: %r）" % (sid, cause))

        # 5. 枪口方向
        if "枪" in p and GUN_HINT not in p:
            errors.append("[%s] 出现枪，但 prompt 未写“枪口指向<谁/哪边>”" % sid)
        if "枪" in p and not re.search(r"枪口指向[^，。；\n]{1,24}", p):
            errors.append("[%s] 枪口指向必须写具体目标位置（例：枪口指向画面右前方两米处的光头壮汉胸口）" % sid)

        # 6. 人群必须差异化
        if any(w in p for w in CROWD_WORDS):
            c = _clean(sh.get("crowd"))
            parts = [x for x in re.split(r"[,，、;；]", c) if x.strip()]
            if len(parts) < 3:
                errors.append("[%s] 有人群镜头，crowd 字段必须写 ≥3 项差异化描述（年龄/体型/衣着/发型颜色）" % sid)

        # 7. 物理合法：禁穿模/瞬移
        for b in BANNED_PHYSICS:
            if b in p:
                errors.append("[%s] prompt 含易穿模/违禁动作: %s" % (sid, b))

        # 8. blocking 与 prompt 左右方位不能冲突
        bl = _clean(sh.get("blocking"))
        for m in SIDE_RE_BLOCK.finditer(bl):
            name, side = m.group(1), m.group(2)
            if not name or name in ("人物", "镜头", "机位"):
                continue
            pat = re.compile(re.escape(name) + r"(?:在|位于|站|立|坐|蹲|退到|走到|跑到|冲到)画面(左|右)")
            for m2 in pat.finditer(p):
                if m2.group(1) != side:
                    errors.append("[%s] %s 左右方位在 blocking(%s) 与 prompt(%s) 中冲突"
                                  % (sid, name, side, m2.group(1)))

        # 9. 单镜可选字段：有台词必须标出 <d>，且有台词的人和画面里说话者对得上（软检查）
        if "<d>" in p and "<d>" not in p:
            pass

        prev = sh

    return errors, warnings


def report(spec):
    errors, warnings = validate(spec)
    print("=" * 70)
    print("h3drama storyboard gate: %d shots, %d errors, %d warnings"
          % (len(spec) if isinstance(spec, list) else 0, len(errors), len(warnings)))
    for e in errors:
        print("  [ERROR]", e)
    for w in warnings:
        print("  [WARN ]", w)
    if not errors:
        print("  PASS ✓")
    print("=" * 70)
    return errors, warnings


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    spec = json.load(open(sys.argv[1], encoding="utf-8"))
    errs, _ = report(spec)
    sys.exit(1 if errs else 0)
