#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""audio_design.py — 声音设计层（P0/P1/P2）

把「分镜动作拍点 → 音效事件」这条链打通：
  P0: 分镜 sfx_plan/beats → 绝对时间事件（at / at_ratio / speech+delta / cut / end）
      脚步序列化（footsteps count/interval → 单步 step 事件）、breath/cloth/rustle 等轻事件
  P1: 动作吸附（sync_to_motion）——解码镜头帧差找运动峰值，把事件吸附到动作峰值 ±window
      以及场景混响预设（scene_reverb）
  P2: 自动事件（auto_sfx_plan）——无 sfx_plan 的镜头按动作文本 + 帧差峰值自动生成事件

纯标准库（ffmpeg 仅用于解码视频，可缺省）。可被 pro_audio / pro_local 复用。

CLI:
  python app/tools/audio_design.py <ep_dir> --auto         # P2 自动补 sfx_plan 写回 storyboard
  python app/tools/audio_design.py <ep_dir> --snap         # P1 对已有剪辑做动作吸附，写报告
  python app/tools/audio_design.py <ep_dir> --plan         # 打印事件时间线
"""
import argparse
import json
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")


def log(m):
    print(f"[audio_design {time.strftime('%H:%M:%S')}] {m}", flush=True)


# ------------------------------------------------------------------ 映射表
KIND_ALIASES = {
    # 脚步
    "脚步": "footsteps", "脚步声": "footsteps", "步": "footsteps", "footsteps": "footsteps",
    "step": "step", "walk": "footsteps", "walking": "footsteps",
    # 呼吸/气声
    "呼吸": "breath", "喘气": "breath", "喘息": "breath", "叹气": "breath",
    "breath": "breath", "breathing": "breath", "sigh": "breath",
    # 拍桌/耳光/重击
    "拍桌": "slap", "拍桌子": "slap", "拍": "slap", "耳光": "slap", "扇耳光": "slap",
    "slap": "slap", "slam": "slap", "table_slap": "slap", "thud": "thud", "impact": "thud",
    # 衣物/摩擦
    "衣物": "cloth", "衣服摩擦": "cloth", "布料": "cloth", "cloth": "cloth", "rustle": "rustle",
    "摩擦": "cloth", "沙沙": "rustle",
    # 门
    "门": "door", "开门": "door", "关门": "door", "踹门": "door", "撞门": "door", "door": "door",
    # 杯/纸/刀/枪/鼓/钟/木裂
    "杯": "cup_clink", "碰杯": "cup_clink", "酒杯碰撞": "cup_clink", "cup_clink": "cup_clink",
    "碎杯": "cup_shatter", "酒杯碎裂": "cup_shatter", "cup_shatter": "cup_shatter",
    "纸": "paper", "信": "paper", "纸张": "paper", "paper": "paper",
    "剑": "sword", "拔剑": "sword", "sword": "sword",
    "枪": "gunshot", "gunshot": "gunshot",
    "鼓": "drum_hit", "鼓点": "drum_hit", "drum_hit": "drum_hit",
    "钟": "bell", "bell": "bell",
    "木断": "wood_break", "wood_break": "wood_break",
    # 环境/过渡
    "风": "wind", "风声": "wind", "wind": "wind",
    "雨": "rain", "雨声": "rain", "rain": "rain",
    "whoosh": "whoosh", "转场风声": "whoosh",
    "心跳": "heartbeat", "heartbeat": "heartbeat",
    "room": "room", "street": "street", "city": "city",
    "candle": "candle", "烛火": "candle",
}

GAIN_DEFAULT = {
    "slap": -10.0, "thud": -11.0, "drum_hit": -11.0, "cup_shatter": -12.0, "door": -14.0,
    "gunshot": -8.0, "sword": -14.0, "wood_break": -12.0, "cup_clink": -15.0,
    "footsteps": -18.0, "step": -18.0, "cloth": -24.0, "rustle": -22.0,
    "breath": -22.0, "paper": -18.0, "whoosh": -18.0, "heartbeat": -20.0,
    "bell": -14.0, "rain_drop": -20.0,
}
# 这些类型默认跟随运动峰值吸附（对白锚点事件不吸附）
MOTION_SNAP_KINDS = {"step", "footsteps", "slap", "thud", "door", "cloth", "rustle",
                     "cup_clink", "cup_shatter", "wood_break", "sword", "paper", "whoosh"}

# 动作关键词 → 事件类型（P2 自动事件 + 确定性 sfx_plan 共用）
ACTION_KEYWORDS = [
    (["拍桌", "拍桌子", "拍案", "slap the table", "slaps the table", "slam", "拍向"], "slap", 0.45),
    (["耳光", "扇", "slap his face", "slap her face"], "slap", 0.4),
    (["摔杯", "砸杯", "shatter", "shards"], "cup_shatter", 0.5),
    (["碰杯", "酒杯", "clink"], "cup_clink", 0.5),
    (["敲门", "踹门", "推门", "开门", "关门", "door", "gate"], "door", 0.15),
    (["走", "步", "跑", "walk", "walks", "step", "steps", "run", "runs", "cross"], "footsteps", 0.1),
    (["呼吸", "叹", "喘", "sigh", "breath", "breathing", "exhale"], "breath", 0.15),
    (["纸", "信", "paper", "letter", "scroll"], "paper", 0.4),
    (["拔剑", "剑", "刃", "sword", "blade"], "sword", 0.35),
    (["枪", "gun", "shot"], "gunshot", 0.35),
    (["衣", "袖", "cloth", "turning", "turns", "swish"], "cloth", 0.4),
    (["风", "wind", "breeze"], "rustle", 0.3),
]

REVERB_PRESETS = {
    # location keyword -> ffmpeg aecho filter
    "courtyard": "aecho=0.8:0.5:60|110:0.18|0.10",
    "yard": "aecho=0.8:0.5:60|110:0.18|0.10",
    "field": "aecho=0.8:0.4:50:0.14",
    "room": "aecho=0.7:0.4:25:0.12",
    "office": "aecho=0.7:0.4:25:0.12",
    "stair": "aecho=0.8:0.6:90|160:0.22|0.12",
    "street": "aecho=0.8:0.5:70:0.15",
    "temple": "aecho=0.8:0.6:110|190:0.24|0.14",
    "hall": "aecho=0.8:0.6:110|190:0.24|0.14",
}


def resolve_kind(name):
    nm = str(name or "").strip()
    if not nm:
        return None
    if nm in KIND_ALIASES:
        return KIND_ALIASES[nm]
    low = nm.lower()
    # 直接命中规范名
    if low in KIND_ALIASES.values():
        return low
    for k, v in KIND_ALIASES.items():
        if k.lower() in low:
            return v
    return nm if re.fullmatch(r"[a-z0-9_]+", low) else None


def scene_reverb(location):
    t = str(location or "").lower()
    for k, v in REVERB_PRESETS.items():
        if k in t:
            return v
    return None


# ------------------------------------------------------------------ 时间线
def _shot_timeline(sb, timeline):
    tl = {}
    for ts in (timeline or {}).get("shots") or []:
        tl[str(ts.get("id") or ts.get("shot") or "")] = ts
    out = []
    acc = 0.0
    for i, sh in enumerate(sb.get("shots") or [], 1):
        sid = str(sh.get("id") or f"s{i:02d}")
        ts = tl.get(sid) or {}
        start = float(ts.get("start") if ts.get("start") is not None else acc)
        dur = float(ts.get("duration") or sh.get("duration") or sh.get("dur") or 0)
        out.append({"id": sid, "shot": sh, "start": start, "duration": dur, "ts": ts})
        acc = start + dur
    return out


def _first_speech_local(timeline, sid):
    try:
        for e in (timeline or {}).get("entries") or []:
            if str(e.get("shot")) == str(sid):
                if e.get("local_start") is not None:
                    return float(e["local_start"])
                if e.get("start") is not None:
                    return max(0.0, float(e["start"]) - float((next((s for s in timeline.get("shots") or [] if str(s.get("id")) == str(sid)), {}) or {}).get("start") or 0))
    except Exception:
        pass
    return 0.18


def _norm_items(sh):
    items = []
    for key in ("sfx_plan", "sfx"):
        for it in (sh.get(key) or []):
            if isinstance(it, str):
                items.append({"type": it, "source": key})
            elif isinstance(it, dict):
                d = dict(it)
                d.setdefault("source", key)
                items.append(d)
    for b in (sh.get("beats") or []):
        if isinstance(b, dict) and b.get("sfx"):
            s = b["sfx"]
            d = dict(s) if isinstance(s, dict) else {"type": str(s)}
            if d.get("at") is None and b.get("t") is not None:
                d["at"] = b["t"]
            if d.get("at_ratio") is None and b.get("t_ratio") is not None:
                d["at_ratio"] = b["t_ratio"]
            d.setdefault("source", "beats")
            items.append(d)
    return items


def parse_events(sb, timeline):
    """把分镜里的 sfx_plan/sfx/beats 解析成绝对时间事件列表。"""
    events = []
    for st in _shot_timeline(sb, timeline):
        sh, sid = st["shot"], st["id"]
        shot_start, dur = st["start"], st["duration"]
        if dur <= 0:
            continue
        first_speech = _first_speech_local(timeline, sid)
        for idx, it in enumerate(_norm_items(sh)):
            raw = it.get("type") or it.get("kind") or it.get("event") or ""
            kind = resolve_kind(raw)
            if not kind:
                continue
            # 时间锚点
            off = None
            at = it.get("at")
            if isinstance(at, (int, float)):
                off = float(at)
            elif it.get("at_ratio") is not None:
                off = dur * float(it["at_ratio"])
            elif it.get("t") is not None:
                off = float(it["t"])
            elif it.get("t_ratio") is not None:
                off = dur * float(it["t_ratio"])
            elif at in ("speech", "dialogue", "line"):
                off = first_speech + float(it.get("delta") or 0.0)
            elif at == "cut":
                off = 0.0
            elif at == "end":
                off = max(0.0, dur - 0.4)
            elif it.get("offset") is not None:
                off = float(it["offset"])
            elif kind == "breath":
                # 呼吸默认在开口前 0.15s
                off = max(0.0, first_speech + float(it.get("delta") or -0.15))
            else:
                off = 0.18
            off = max(0.0, off)
            anchored = (at in ("speech", "dialogue", "line") or it.get("sync_to_motion") is False
                        or kind == "breath")
            gain = it.get("gain_db")
            if gain is None:
                gain = GAIN_DEFAULT.get(kind, -15.0)
            label = it.get("label") or raw or kind
            base = {
                "shot": sid, "kind": kind, "gain_db": float(gain), "label": label,
                "source": it.get("source") or "sfx_plan",
                "variant": it.get("variant"),
                "pitch": it.get("pitch"),
                "sync_to_motion": (not anchored) and (kind in MOTION_SNAP_KINDS),
                "at_abs_within_shot": off,
            }
            if kind in ("footsteps",):
                cnt = it.get("count")
                interval = float(it.get("interval") or 0.32)
                if cnt is None:
                    cnt = max(1, int(round((dur - off) * 1.55)))
                cnt = max(1, int(cnt))
                # 第一步在锚点，之后按步频推进（轻微 jitter 由 mixer pitch/gain 做）
                for k in range(cnt):
                    t = off + k * interval
                    if t > dur - 0.05:
                        break
                    e = dict(base)
                    e.update({"kind": "step", "start": round(shot_start + t, 3),
                              "label": f"{label}#{k+1}", "sync_to_motion": not anchored})
                    events.append(e)
                continue
            e = dict(base)
            e["start"] = round(shot_start + off, 3)
            if kind == "breath":
                e.setdefault("dur", 1.1)
                e["dur"] = float(it.get("dur") or 1.1)
            if it.get("dur"):
                e["dur"] = float(it["dur"])
            events.append(e)
    events.sort(key=lambda x: x["start"])
    return events


# ------------------------------------------------------------------ P1 运动峰值
def _ffmpeg_bin():
    for cand in (os.environ.get("FFMPEG"), r"E:\ffmpeg-5.1.2-essentials_build\bin\ffmpeg.exe",
                 "ffmpeg"):
        if cand and (cand == "ffmpeg" or Path(cand).is_file()):
            return cand
    return "ffmpeg"


def _ffprobe_bin():
    ff = _ffmpeg_bin()
    if ff != "ffmpeg":
        p = Path(ff).with_name("ffprobe.exe")
        if p.is_file():
            return str(p)
    return "ffprobe"


def probe_fps(path):
    try:
        out = subprocess.run([_ffprobe_bin(), "-v", "error", "-select_streams", "v:0",
                              "-show_entries", "stream=r_frame_rate", "-of",
                              "default=nw=1:nk=1", str(path)],
                             capture_output=True, text=True, timeout=20)
        s = (out.stdout or "").strip().splitlines()[0]
        if "/" in s:
            a, b = s.split("/")
            return float(a) / max(float(b), 1e-6)
        return float(s)
    except Exception:
        return 25.0


def motion_curve(video, w=48, h=32):
    """解码为小灰度帧，返回每帧帧差能量（0..1 归一化）与 fps。"""
    ff = _ffmpeg_bin()
    try:
        r = subprocess.run([ff, "-v", "error", "-i", str(video),
                            "-vf", f"scale={w}:{h},format=gray", "-f", "rawvideo", "-"],
                           capture_output=True, timeout=180)
        raw = r.stdout
    except Exception:
        return [], 25.0
    n = w * h
    frames = len(raw) // n
    if frames < 3:
        return [], 25.0
    diffs = []
    prev = raw[:n]
    for i in range(1, frames):
        cur = raw[i * n:(i + 1) * n]
        s = 0
        for a, b in zip(prev, cur):
            s += abs(a - b)
        diffs.append(s / (n * 255.0))
        prev = cur
    mx = max(diffs) or 1.0
    diffs = [d / mx for d in diffs]
    return diffs, probe_fps(video)


def motion_peaks(curve, fps, min_gap=0.28, rel=0.35):
    """局部峰值（0.35s 窗口内最大且 >= 全局 35%）。"""
    if not curve:
        return []
    gap = max(1, int(min_gap * fps))
    peaks = []
    for i, v in enumerate(curve):
        if v < rel:
            continue
        lo, hi = max(0, i - gap), min(len(curve), i + gap + 1)
        if v >= max(curve[lo:hi]) - 1e-9:
            t = i / fps
            if peaks and t - peaks[-1] < min_gap:
                if v > curve[int(peaks[-1] * fps)] if int(peaks[-1] * fps) < len(curve) else True:
                    peaks[-1] = t
            else:
                peaks.append(round(t, 3))
    return peaks


def find_clip(ep_dir, sid):
    ep = Path(ep_dir)
    cands = [f"clips/raw-{sid}.mp4", f"clips/raw_{sid}.mp4", f"clips/i2v-{sid}.mp4",
             f"clips/i2v_{sid}.mp4", f"clips/{sid}.mp4", f"clips/lip-{sid}.mp4"]
    for c in cands:
        p = ep / c
        if p.is_file():
            return p
    # 通配
    for pat in (f"clips/*raw*{sid}*.mp4", f"clips/*{sid}*.mp4"):
        got = sorted(ep.glob(pat))
        if got:
            return got[0]
    return None


def snap_events_to_motion(events, ep_dir, timeline=None, window=0.6, dry=False):
    """把 sync_to_motion 的事件吸附到镜头运动峰值。"""
    ep = Path(ep_dir)
    shot_starts = {}
    if timeline:
        for ts in timeline.get("shots") or []:
            shot_starts[str(ts.get("id"))] = float(ts.get("start") or 0)
    cache = {}
    report = {"moved": 0, "total": 0, "details": []}
    for e in events:
        if not e.get("sync_to_motion"):
            continue
        sid = str(e.get("shot") or "")
        report["total"] += 1
        if sid not in cache:
            clip = find_clip(ep, sid)
            curve, fps = motion_curve(clip) if clip else ([], 25.0)
            cache[sid] = (curve, fps, clip)
        curve, fps, clip = cache[sid]
        if not curve:
            continue
        ss = shot_starts.get(sid)
        if ss is None:
            ss = 0.0
        local = e["start"] - ss
        w = int(window * fps)
        i0 = max(0, int((local - window) * fps))
        i1 = min(len(curve), int((local + window) * fps) + 1)
        if i1 <= i0:
            continue
        seg = curve[i0:i1]
        pv = max(seg)
        if pv < 0.3:
            continue
        pi = i0 + seg.index(pv)
        new_t = pi / fps
        if abs(new_t - local) > 0.04:
            e["start"] = round(ss + new_t, 3)
            e["snapped"] = True
            report["moved"] += 1
            report["details"].append({"shot": sid, "label": e.get("label"),
                                      "from": round(ss + local, 3), "to": e["start"]})
    return events, report


def auto_sfx_plan(shot, duration):
    """P2：没有 sfx_plan 的镜头，按动作文本生成事件草稿（相对时间，at_ratio）。"""
    blob = " ".join(str(shot.get(k) or "") for k in
                    ("action", "action_en", "action_start", "action_end", "prompt", "narration"))
    for d in (shot.get("dialogue") or []):
        if isinstance(d, dict):
            blob += " " + str(d.get("text") or "")
    ad = shot.get("action")
    if isinstance(ad, dict):
        blob += " " + str(ad.get("start") or "") + " " + str(ad.get("end") or "")
    out = []
    used = set()
    for kws, kind, ratio in ACTION_KEYWORDS:
        if any(k.lower() in blob.lower() for k in kws):
            if kind in used:
                continue
            used.add(kind)
            if kind == "footsteps":
                out.append({"type": "footsteps", "at_ratio": ratio, "count": max(1, int(duration * 1.5)),
                            "gain_db": GAIN_DEFAULT["footsteps"], "label": "auto:step"})
            elif kind == "breath":
                out.append({"type": "breath", "at": "speech", "delta": -0.15,
                            "gain_db": GAIN_DEFAULT["breath"], "label": "auto:breath"})
            else:
                out.append({"type": kind, "at_ratio": ratio, "gain_db": GAIN_DEFAULT.get(kind, -15),
                            "label": f"auto:{kind}"})
            if len(out) >= 4:
                break
    return out


def apply_auto_events(storyboard_path, timeline=None, write=True):
    p = Path(storyboard_path)
    sb = json.loads(p.read_text(encoding="utf-8"))
    if timeline is None:
        tp = p.parent / "audio" / "timeline.json"
        if tp.is_file():
            timeline = json.loads(tp.read_text(encoding="utf-8"))
    tl = {str(ts.get("id")): float(ts.get("duration") or 0)
          for ts in (timeline or {}).get("shots") or []}
    n = 0
    for i, sh in enumerate(sb.get("shots") or [], 1):
        if sh.get("sfx_plan") or sh.get("sfx"):
            continue
        sid = str(sh.get("id") or f"s{i:02d}")
        dur = float(sh.get("duration") or sh.get("dur") or tl.get(sid) or 3.0)
        got = auto_sfx_plan(sh, dur)
        if got:
            sh["sfx_plan"] = got
            n += 1
    if write and n:
        p.write_text(json.dumps(sb, ensure_ascii=False, indent=2), encoding="utf-8")
    return n, sb


def _load_tl(ep_dir):
    tp = Path(ep_dir) / "audio" / "timeline.json"
    if tp.is_file():
        try:
            return json.loads(tp.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


def main():
    ap = argparse.ArgumentParser(description="声音设计层：sfx_plan → 事件时间线 / 运动吸附 / 自动事件")
    ap.add_argument("target", help="ep 目录或 storyboard.json")
    ap.add_argument("--auto", action="store_true", help="P2: 给无 sfx_plan 的镜头自动补事件并写回 storyboard")
    ap.add_argument("--snap", action="store_true", help="P1: 用镜头帧差峰值吸附事件，写 out/sfx_snap_report.json")
    ap.add_argument("--plan", action="store_true", help="打印解析后的事件时间线")
    ap.add_argument("--window", type=float, default=0.6)
    a = ap.parse_args()
    p = Path(a.target).resolve()
    ep_dir, sb_path = (p.parent, p) if p.is_file() else (p, p / "storyboard.json")
    sb = json.loads(sb_path.read_text(encoding="utf-8"))
    tl = _load_tl(ep_dir)
    if a.auto:
        n, sb = apply_auto_events(sb_path, tl, write=True)
        log(f"auto: {n} 个镜头补了 sfx_plan")
    events = parse_events(sb, tl)
    if a.snap:
        events, rep = snap_events_to_motion(events, ep_dir, tl, window=a.window)
        out = ep_dir / "out" / "sfx_snap_report.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"snap: {rep['moved']}/{rep['total']} 事件吸附 → {out}")
    if a.plan:
        for e in events:
            print(f"{e['start']:8.2f}s  {e['kind']:10s} gain={e.get('gain_db')}  {e.get('shot')}  {e.get('label')}")


if __name__ == "__main__":
    main()
