#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""P6 · jimeng_pro 共享配置：画布（横屏/竖屏）、字幕样式、调色、归档命名。

设计原则：
  * 旧 P4/P5 不传 canvas 时全部回落到 1920x1080 / 25fps，行为不变。
  * 新流程在 `<ep>/project.json` 或 `<ep>/storyboard.json` 里写
    `"canvas": {"width":1080,"height":1920,"fps":25,"aspect":"9:16"}`
    即可让场景板 / 关键帧 / i2v / 动态漫 / 剪辑 / QC 全链路切竖屏。
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

# 与参考方案对齐的默认值（可用 env 覆盖）
DEFAULT_ASPECT = os.environ.get("PRO_ASPECT", "9:16")
DEFAULT_FPS = int(os.environ.get("PRO_FPS", "25"))
DEFAULT_MAX_LINE_CHARS = int(os.environ.get("PRO_MAX_LINE_CHARS", "15"))
DEFAULT_TARGET_DURATION = float(os.environ.get("PRO_TARGET_DURATION", "90"))

V_SEQ = ("远", "全", "中", "中近", "近", "特")
SHOT_SIZE_EN = {
    "远": "extreme wide shot",
    "全": "full shot",
    "中": "medium shot",
    "中近": "medium close-up",
    "近": "close-up",
    "特": "extreme close-up",
}
# 运镜 → i2v 指令（只写运动/机位，不重写画面）
MOVE_EN = {
    "固定": "static camera, steady frame",
    "static": "static camera, steady frame",
    "推": "slow push in, steady frame",
    "push_in": "slow push in, steady frame",
    "拉": "slow pull out",
    "pull_out_slow": "slow pull out",
    "拉远": "slow pull out",
    "摇": "slow pan",
    "pan": "slow pan",
    "左摇": "slow pan left",
    "右摇": "slow pan right",
    "移": "slow tracking shot",
    "横移": "slow lateral tracking shot",
    "跟": "follow shot",
    "手持": "subtle handheld shake, controlled",
    "微震": "subtle handheld shake on impact",
}

VALID_TRANSITIONS = (
    "cut", "match_action", "dissolve", "fade", "fade_black", "black",
    "candle_flash", "flash", "wind",
)

GRADE_PRESETS = {
    # 参考方案：复古胶片暗调，高光泛暗金，阴影偏黛青，关键情绪用朱红点缀
    "retro_film_dark": (
        "curves=r='0/0 0.25/0.21 0.5/0.50 0.75/0.81 1/0.98':"
        "g='0/0 0.25/0.23 0.5/0.50 0.75/0.77 1/0.95':"
        "b='0/0.04 0.25/0.25 0.5/0.51 0.75/0.71 1/0.86',"
        "colorbalance=rs=-0.04:gs=0.0:bs=0.07:rm=0.03:gm=0.0:bm=-0.01:"
        "rh=0.06:gh=0.03:bh=-0.05,"
        "eq=contrast=1.07:saturation=0.94:brightness=-0.005,"
        "vignette=PI/5,"
        "noise=alls=4:allf=t+u"
    ),
    # 淡雅国风：低对比、柔和、略暖
    "guofeng_soft": (
        "curves=r='0/0 0.5/0.51 1/0.98':g='0/0 0.5/0.50 1/0.95':"
        "b='0/0.02 0.5/0.49 1/0.88',"
        "eq=contrast=1.02:saturation=0.96:brightness=0.004,"
        "noise=alls=3:allf=t+u"
    ),
    "none": "",
}


def read_json(p: Path):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))


def load_project(ep_dir) -> dict:
    ep_dir = Path(ep_dir)
    p = ep_dir / "project.json"
    if p.is_file():
        try:
            d = read_json(p)
            return d if isinstance(d, dict) else {}
        except Exception:
            return {}
    return {}


def _aspect_vertical(aspect: str, w=None, h=None) -> bool:
    a = str(aspect or "").strip().lower().replace(" ", "")
    if a in ("9:16", "vertical", "portrait", "竖屏"):
        return True
    if a in ("16:9", "horizontal", "landscape", "横屏"):
        return False
    if w and h:
        return float(h) > float(w)
    return True if a == DEFAULT_ASPECT else False


def resolve_canvas(ep_dir, sb: dict | None = None) -> dict:
    """合并 project.json / storyboard.canvas / env，返回统一画布配置。

    返回字段：
      width/height/fps/aspect/vertical
      keyframe_width/keyframe_height  （关键帧 & i2v 生成分辨率）
    """
    ep_dir = Path(ep_dir)
    proj = load_project(ep_dir)
    sb = sb or {}
    cfg = {}
    if isinstance(proj.get("canvas"), dict):
        cfg.update(proj["canvas"])
    if isinstance(sb.get("canvas"), dict):
        cfg.update(sb["canvas"])
    # 兼容顶层简写
    for k in ("width", "height", "fps", "aspect", "keyframe_width", "keyframe_height"):
        if k in proj and isinstance(proj[k], (int, float, str)):
            cfg.setdefault(k, proj[k])
        if k in sb and isinstance(sb[k], (int, float, str)):
            cfg.setdefault(k, sb[k])
    if isinstance(proj.get("resolution"), (list, tuple)) and len(proj["resolution"]) >= 2:
        cfg.setdefault("width", proj["resolution"][0])
        cfg.setdefault("height", proj["resolution"][1])
    if isinstance(sb.get("resolution"), (list, tuple)) and len(sb["resolution"]) >= 2:
        cfg.setdefault("width", sb["resolution"][0])
        cfg.setdefault("height", sb["resolution"][1])

    # 旧 P4/P5 项目没有 canvas 配置，必须继续落回横屏 1920x1080；
    # 只有显式画布，或 P6 项目（jimeng_pro / 存在 script.json）才默认竖屏。
    is_pro = (str(sb.get("profile") or sb.get("format") or "") == "jimeng_pro"
              or (ep_dir / "script.json").is_file())
    raw_aspect = cfg.get("aspect")
    if raw_aspect:
        vertical = _aspect_vertical(raw_aspect, cfg.get("width"), cfg.get("height"))
    elif cfg.get("width") and cfg.get("height"):
        vertical = float(cfg["height"]) > float(cfg["width"])
    elif is_pro:
        vertical = _aspect_vertical(DEFAULT_ASPECT)
    else:
        vertical = False
    aspect = "9:16" if vertical else "16:9"
    if vertical:
        w = int(cfg.get("width", 1080))
        h = int(cfg.get("height", 1920))
        kw = int(cfg.get("keyframe_width", 720))
        kh = int(cfg.get("keyframe_height", 1280))
    else:
        w = int(cfg.get("width", 1920))
        h = int(cfg.get("height", 1080))
        kw = int(cfg.get("keyframe_width", 1280))
        kh = int(cfg.get("keyframe_height", 720))
    fps = int(cfg.get("fps", sb.get("fps") or proj.get("fps") or DEFAULT_FPS))
    return {
        "width": w, "height": h, "fps": fps,
        "aspect": "9:16" if vertical else "16:9",
        "vertical": vertical,
        "keyframe_width": kw, "keyframe_height": kh,
        "keyframe_w": kw, "keyframe_h": kh,
    }


def get_subtitle_cfg(ep_dir, sb: dict | None = None) -> dict:
    proj = load_project(ep_dir)
    sb = sb or {}
    cfg = {
        "font": "auto",
        "dialogue_size": 42,
        "inner_size": 26,
        "dialogue_margin_v": 108,
        "inner_margin_l": 36,
        "outline": 3,
        "max_chars": 16,
        "box": False,
        "bold": True,
    }
    for src in (proj.get("subtitle") or {}, sb.get("subtitle") or {}):
        if isinstance(src, dict):
            cfg.update(src)
    # 竖屏底部安全区（避开平台 UI/按钮）
    canvas = resolve_canvas(ep_dir, sb)
    if canvas["vertical"] and "dialogue_margin_v" not in (sb.get("subtitle") or {}) \
            and "dialogue_margin_v" not in (proj.get("subtitle") or {}):
        cfg["dialogue_margin_v"] = 150
    return cfg


def get_grade_cfg(ep_dir, sb: dict | None = None) -> dict | str:
    proj = load_project(ep_dir)
    sb = sb or {}
    g = sb.get("color_grade") or proj.get("color_grade") or ""
    if not g:
        return ""
    if isinstance(g, str):
        return g
    if isinstance(g, dict):
        return g
    return ""


def grade_filters(grade) -> str:
    """把 color_grade 配置转成 ffmpeg 滤镜串（不含首尾逗号）。"""
    if not grade:
        return ""
    if isinstance(grade, str):
        preset = GRADE_PRESETS.get(grade)
        if preset is None:
            # 当作自定义 ffmpeg 滤镜串
            return grade
        return preset
    preset_name = str(grade.get("preset") or "none")
    base = GRADE_PRESETS.get(preset_name, "")
    parts = [base] if base else []
    if grade.get("lut"):
        lut = Path(str(grade["lut"]))
        if lut.is_file():
            parts.append(f"lut3d={lut}")
    if grade.get("filters"):
        parts.append(str(grade["filters"]))
    if grade.get("grain") is not None:
        # 替换/追加颗粒强度（简单重写 noise alls）
        parts = [re.sub(r"noise=alls=\d+:allf=[^,]+", f"noise=alls={int(grade['grain'])}:allf=t+u", p)
                 for p in parts]
        if not any("noise=" in p for p in parts):
            parts.append(f"noise=alls={int(grade['grain'])}:allf=t+u")
    return ",".join(p for p in parts if p)


def safe_name(s: str) -> str:
    s = str(s or "").strip()
    s = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", s)
    s = re.sub(r"\s+", "_", s)
    return s.strip("._-") or "shot"


def default_archive_name(shot: dict, idx: int) -> str:
    if str(shot.get("archive_name") or "").strip():
        return safe_name(shot["archive_name"])
    hint = str(shot.get("slug") or "").strip()
    if not hint:
        # 从 action 取一个短词（去掉标点与空白）
        act = re.sub(r"[，。！？；：、,.!?;:\s]+", "", str(shot.get("action") or ""))
        hint = act[:6]
    mode = str(shot.get("mode") or "i2v")
    suffix = "动态漫" if mode == "dynamic_comic" else "动态"
    return safe_name(f"{idx:02d}_{hint}{suffix}")


def shot_is_inner(entry: dict) -> bool:
    """判断字幕条目是否属于内心独白/旁白（侧边小字）。"""
    if entry.get("inner") or entry.get("style") == "inner":
        return True
    if entry.get("is_narration"):
        return True
    spk = str(entry.get("speaker") or "").strip()
    return spk in ("旁白", "画外音", "内心", "内心独白", "narrator", "Narrator", "narration")
