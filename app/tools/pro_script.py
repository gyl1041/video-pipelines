#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""P6 · jimeng_pro 剧本 → 分镜编译器（音频先行工作流的上游）。

参考 `docs/guides/jimeng-ai-drama-canvas-study.md`：
  1. 台词每句 ≤15 字，逐句带 speaker / emotion；
  2. 风格、人物、场景全部来自 bible（style/characters/scenes）；
  3. 每镜给出景别/机位/运镜/动作/台词/转场/模式/关键词/音效；
  4. 先产出可配音的 script.json，TTS + 节拍回写后再 `--from-audio` 反推分镜
     （把语音起止、停顿、情绪峰值写回每镜 audio_sync，供剪辑卡点）。

用法:
  python tools/pro_script.py <ep_dir> --compile [--strict]
  python tools/pro_script.py <ep_dir> --from-audio
  python tools/pro_script.py <ep_dir/script.json> --compile
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import asset_bible as ab  # noqa: E402
import pro_canvas as pc  # noqa: E402

NARR_SPEAKERS = ("旁白", "画外音", "内心", "内心独白", "narrator", "Narrator", "narration", "")
FRONTAL_SIZES = ("中近", "近", "特")
HIGH_ENERGY_WORDS = ("冷笑", "嘲讽", "愤怒", "爆发", "震惊", "狠", "厉", "哽咽", "嘶", "怒", "急")
LOW_ENERGY_WORDS = ("平静", "克制", "低沉", "温和", "压抑", "沉默", "冷淡")


def _log(m):
    print(f"[pro_script {time.strftime('%H:%M:%S')}] {m}", flush=True)


def _resolve_ep(target) -> tuple[Path, Path]:
    p = Path(target).resolve()
    if p.is_file():
        ep_dir = p.parent
        script_p = p if p.name == "script.json" else ep_dir / "script.json"
    else:
        ep_dir = p
        script_p = ep_dir / "script.json"
    return ep_dir, script_p


def estimate_duration(shot: dict) -> float:
    """台词字数估算初始时长（0.25s 节拍对齐）；TTS 后由 pro_audio 精确回写。"""
    lines = shot.get("dialogue") or []
    if not lines:
        return float(shot.get("duration") or 3.0)
    chars = sum(len(str(x.get("text") or "").strip()) for x in lines if isinstance(x, dict))
    speech = max(0.8, chars * 0.19)
    total = 0.35 + speech + 0.18 * max(0, len(lines) - 1) + 0.55
    total = max(1.8, total)
    if shot.get("duration"):
        total = max(total, float(shot["duration"]) / 1.0)  # 保留显式计划时长
    return round(round(total / 0.25) * 0.25, 2)


def _angle_en(shot: dict) -> str:
    if shot.get("angle_en"):
        return str(shot["angle_en"]).strip()
    a = str(shot.get("angle") or "").strip()
    bits = []
    mapping = [
        ("平视", "eye-level camera"), ("俯拍", "high angle"), ("俯视", "high angle"),
        ("仰拍", "low angle"), ("仰视", "low angle"), ("特写", "tight framing"),
        ("正面", "front view"), ("背面", "back view"), ("背影", "back view"),
        ("侧面", "side profile"), ("3/4", "three-quarter view"),
        ("画右", "looking to frame right"), ("画左", "looking to frame left"),
        ("过肩", "over-the-shoulder"), ("双人", "two characters in frame"),
        ("反打", "reverse angle"),
    ]
    for zh, en in mapping:
        if zh in a and en not in bits:
            bits.append(en)
    return ", ".join(bits) if bits else a


def _move_en(shot: dict) -> str:
    if shot.get("camera_directive"):
        return str(shot["camera_directive"]).strip()
    mv = str(shot.get("camera_move") or "固定").strip()
    return pc.MOVE_EN.get(mv, mv if mv in ("static", "push_in", "pull_out_slow") else "static camera, steady frame")


def _emotion_of(shot: dict) -> str:
    for dl in shot.get("dialogue") or []:
        if isinstance(dl, dict) and str(dl.get("emotion") or "").strip():
            return str(dl["emotion"]).strip()
    return ""


def _energy_of(shot: dict) -> str:
    emo = _emotion_of(shot)
    if any(w in emo for w in HIGH_ENERGY_WORDS):
        return "high"
    if any(w in emo for w in LOW_ENERGY_WORDS):
        return "low"
    return "medium"


def _build_first_prompt(shot: dict, bible: dict, canvas: dict, style_extra: str = "") -> str:
    explicit = str(shot.get("first_prompt") or shot.get("first_prompt_en") or "").strip()
    if explicit:
        fp_bits = [explicit]
    else:
        ss = str(shot.get("shot_size") or "中")
        framing = pc.SHOT_SIZE_EN.get(ss, "medium shot")
        bits = [framing, _angle_en(shot)]
        act = str(shot.get("action_en") or shot.get("action") or "").strip()
        if act:
            bits.append(act)
        kws = shot.get("keywords_en") or shot.get("shot_keywords_en") or []
        if isinstance(kws, list) and kws:
            bits.append(", ".join(str(x).strip() for x in kws if str(x).strip()))
        if style_extra:
            bits.append(style_extra)
        bits.append("vertical 9:16 film composition, subject centered, cinematic framing"
                    if canvas["vertical"] else "16:9 cinematic film composition")
        fp_bits = [", ".join(x for x in bits if x)]
    tmp = dict(shot)
    tmp["first_prompt"] = ", ".join(fp_bits)
    positive, negative = ab.build_prompt(tmp, bible)
    if shot.get("negative"):
        negative = ", ".join(x for x in (negative, str(shot["negative"])) if x)
    return positive, negative


def _build_i2v_prompt(shot: dict) -> str:
    explicit = str(shot.get("i2v_prompt") or "").strip()
    if explicit:
        return explicit
    act = str(shot.get("action_en") or shot.get("action") or "").strip()
    bits = [act, _move_en(shot)]
    emo = _emotion_of(shot)
    if emo:
        bits.append(f"subtle expression: {emo}")
    energy = _energy_of(shot)
    if energy == "high":
        bits.append("decisive sharp motion, controlled, no chaotic flailing")
    elif energy == "low":
        bits.append("slow restrained micro-movement, steady breathing")
    else:
        bits.append("natural relaxed motion, subtle expression change")
    bits.append("keep composition, lighting, wardrobe and background identical to first frame, no flicker")
    return "，".join(x for x in bits if x)


def _infer_ref_key(shot: dict) -> str:
    if shot.get("ref_key"):
        return str(shot["ref_key"])
    if not (shot.get("chars") or []):
        return "wide"
    ang = str(shot.get("angle") or "")
    if any(w in ang for w in ("反打", "画左", "过肩")):
        return "OTS" if "过肩" in ang else "B"
    return "A"


def _validate_dialogue(shot: dict, sid: str, chars: dict, max_chars: int) -> list[str]:
    errs = []
    dlg = shot.get("dialogue") or []
    if not isinstance(dlg, list):
        return [f"{sid}.dialogue 必须是数组"]
    for j, dl in enumerate(dlg):
        if not isinstance(dl, dict):
            errs.append(f"{sid}.dialogue[{j}] 必须是 object")
            continue
        text = str(dl.get("text") or "").strip()
        if not text:
            errs.append(f"{sid}.dialogue[{j}].text 为空")
            continue
        n = len(text)
        if n > max_chars:
            errs.append(
                f"{sid}.dialogue[{j}] 台词 {n} 字 > {max_chars} 字（音频先行要求每句 ≤{max_chars} 字，请按标点拆句）: {text}")
        spk = str(dl.get("speaker") or "").strip()
        if spk not in NARR_SPEAKERS and spk not in chars:
            errs.append(f"{sid}.dialogue[{j}] speaker={spk!r} 不在 characters.json")
    return errs


def compile_script(target, script_arg=None, strict=False) -> Path:
    ep_dir, default_script = _resolve_ep(target)
    script_p = Path(script_arg).resolve() if script_arg else default_script
    if not script_p.is_file():
        raise SystemExit(f"[pro_script] 找不到 script.json: {script_p}")
    script = pc.read_json(script_p)
    if not isinstance(script, dict):
        raise SystemExit("[pro_script] script.json 必须是 JSON object")
    proj = pc.load_project(ep_dir)
    bible = ab.load_bible(ep_dir)
    errs = ab.validate_bible(bible)
    if errs:
        raise SystemExit("[pro_script] bible 校验失败:\n  - " + "\n  - ".join(errs))
    chars = bible["characters"]
    scenes = bible["scenes"]
    style = bible["style"]

    canvas = pc.resolve_canvas(ep_dir, {
        k: v for k, v in script.items() if k in ("canvas", "width", "height", "aspect", "fps")
    })
    # project.json 的 canvas 优先（若存在）
    proj_canvas = pc.resolve_canvas(ep_dir, {})
    if isinstance(proj.get("canvas"), dict):
        canvas = proj_canvas

    max_chars = int(
        script.get("max_line_chars")
        or proj.get("max_line_chars")
        or pc.DEFAULT_MAX_LINE_CHARS
    )
    shots_in = script.get("shots") or []
    if not isinstance(shots_in, list) or not shots_in:
        raise SystemExit("[pro_script] script.shots 必须是非空数组")

    # 旧 storyboard 里已生成的运行期字段（重编译时保留，避免丢失 clip 索引）
    old_path = ep_dir / "storyboard.json"
    old_by_id = {}
    if old_path.is_file():
        try:
            old = pc.read_json(old_path)
            old_by_id = {str(s.get("id")): s for s in (old.get("shots") or []) if isinstance(s, dict)}
        except Exception:
            old_by_id = {}

    style_palette = style.get("palette") or []
    style_extra = ""
    if isinstance(style_palette, list) and style_palette:
        style_extra = "color palette " + " ".join(str(x) for x in style_palette)

    all_errs = []
    warnings = []
    shots_out = []
    seen = set()
    for i, sh in enumerate(shots_in):
        sid = str(sh.get("id") or f"s{i+1:02d}")
        tag = f"shots[{i}]({sid})"
        shot_errs = []
        if sid in seen:
            shot_errs.append(f"{tag}.id 重复")
        seen.add(sid)
        scene_id = str(sh.get("scene") or "").strip()
        if scene_id not in scenes:
            shot_errs.append(f"{tag}.scene={scene_id!r} 不在 scenes.json")
        chs = sh.get("chars")
        if not isinstance(chs, list):
            shot_errs.append(f"{tag}.chars 必须是数组")
            chs = []
        for cid in chs:
            if str(cid) not in chars:
                shot_errs.append(f"{tag}.chars 引用不存在的角色 {cid!r}")
        ss = str(sh.get("shot_size") or "").strip()
        if ss not in pc.V_SEQ:
            shot_errs.append(f"{tag}.shot_size={ss!r} 非法（远/全/中/中近/近/特）")
        for k in ("angle", "camera_move", "action"):
            if not str(sh.get(k) or "").strip():
                shot_errs.append(f"{tag}.{k} 必填")
        tr = str(sh.get("transition") or "cut").strip()
        if tr not in pc.VALID_TRANSITIONS:
            shot_errs.append(f"{tag}.transition={tr!r} 非法（{', '.join(pc.VALID_TRANSITIONS)}）")
        shot_errs += _validate_dialogue(sh, sid, chars, max_chars)
        mode = str(sh.get("mode") or "").strip()
        if mode and mode not in ("i2v", "dynamic_comic"):
            shot_errs.append(f"{tag}.mode={mode!r} 非法（i2v/dynamic_comic）")
        if not mode:
            dlg = sh.get("dialogue") or []
            mode = "dynamic_comic" if (dlg and ss in FRONTAL_SIZES) else "i2v"
        if sh.get("chain"):
            if i == 0:
                shot_errs.append(f"{tag}.chain=true 不能用于第 1 镜")
            else:
                prev = shots_in[i - 1]
                if str(prev.get("scene")) != scene_id or str(prev.get("angle")) != str(sh.get("angle")):
                    shot_errs.append(f"{tag}.chain=true 仅限同场同机位连续动作（上一镜场景/机位不同）")
        if not isinstance(sh.get("sfx") or [], list):
            shot_errs.append(f"{tag}.sfx 必须是数组（可空）")

        if shot_errs:
            all_errs.extend(shot_errs)
            continue

        first_prompt, negative = _build_first_prompt(sh, bible, canvas, style_extra)
        out = {
            "id": sid,
            "scene": scene_id,
            "chars": [str(c) for c in chs],
            "shot_size": ss,
            "angle": str(sh.get("angle") or "").strip(),
            "angle_en": _angle_en(sh),
            "camera_move": str(sh.get("camera_move") or "固定").strip(),
            "camera_directive": _move_en(sh),
            "duration": float(sh.get("duration")) if sh.get("duration") else estimate_duration(sh),
            "action": str(sh.get("action") or "").strip(),
            "action_en": str(sh.get("action_en") or "").strip(),
            "dialogue": [
                {
                    "speaker": str(d.get("speaker") or "").strip(),
                    "text": str(d.get("text") or "").strip(),
                    "emotion": str(d.get("emotion") or "").strip(),
                    **({"speed": d["speed"]} if d.get("speed") is not None else {}),
                    **({"inner": True} if d.get("inner") else {}),
                }
                for d in (sh.get("dialogue") or [])
            ],
            "transition": tr,
            "mode": mode,
            "first_prompt": first_prompt,
            "last_prompt": str(sh.get("last_prompt") or "").strip(),
            "i2v_prompt": _build_i2v_prompt(sh),
            "negative": negative,
            "refs": list(sh.get("refs") or [f"scenes/{scene_id}/plates/{_infer_ref_key(sh)}.png"]),
            "chain": bool(sh.get("chain")),
            "archive_name": pc.default_archive_name(sh, i + 1),
            "sfx": sh.get("sfx") or [],
            "energy": _energy_of(sh),
            "keywords": sh.get("keywords") or sh.get("shot_keywords") or [],
        }
        for k in ("denoise", "seed", "ref_crop", "control", "no_face", "frames", "i2v_seed",
                  "lip", "speed", "camera_directive"):
            if k in sh and k not in out:
                out[k] = sh[k]
        if sh.get("camera_directive"):
            out["camera_directive"] = str(sh["camera_directive"])
            out["i2v_prompt"] = _build_i2v_prompt(sh)
        # 保留旧运行期产物引用
        prev = old_by_id.get(sid) or {}
        for k in ("clip", "clips", "clip_dc", "clip_lip", "clip_frames", "clip_fps",
                  "clip_engine", "i2v_elapsed_s", "lip_offset_ms", "audio", "audio_sync",
                  "keyframe_meta"):
            if k in prev:
                out[k] = prev[k]
        shots_out.append(out)

    if all_errs:
        raise SystemExit("[pro_script] script 校验失败:\n  - " + "\n  - ".join(all_errs))

    # 节奏/构图序列软告警
    for a, b in zip(shots_out, shots_out[1:]):
        if a.get("shot_size") == b.get("shot_size"):
            warnings.append(f"相邻镜头景别相同 {a['id']}/{b['id']} = {a['shot_size']}")
    total = round(sum(float(s["duration"]) for s in shots_out), 3)
    target = script.get("target_duration") or proj.get("target_duration")
    if target and abs(total - float(target)) > 2.0:
        warnings.append(f"初始时长合计 {total:.2f}s 与目标 {float(target):.1f}s 有差距（TTS 后会按节拍回写）")

    audio_design = {}
    if isinstance(proj.get("audio_design"), dict):
        audio_design.update(proj["audio_design"])
    if isinstance(script.get("audio_design"), dict):
        audio_design.update(script["audio_design"])

    sb = {
        "format": "jimeng_pro",
        "profile": "jimeng_pro",
        "title": script.get("title") or proj.get("title") or ep_dir.name,
        "episode": script.get("episode") or proj.get("episode") or 1,
        "fps": canvas["fps"],
        "canvas": {
            "width": canvas["width"], "height": canvas["height"],
            "fps": canvas["fps"], "aspect": canvas["aspect"],
            "keyframe_width": canvas["keyframe_width"],
            "keyframe_height": canvas["keyframe_height"],
        },
        "duration_mode": script.get("duration_mode") or proj.get("duration_mode") or (
            "target" if target else "audio"),
        "target_duration": float(target) if target else None,
        "beat_s": float(script.get("beat_s") or proj.get("beat_s") or 0.25),
        "max_line_chars": max_chars,
        "narrator_voice": script.get("narrator_voice") or proj.get("narrator_voice")
        or style.get("narrator_voice") or "edge:zh-CN-YunjianNeural",
        "voice_speed": script.get("voice_speed", proj.get("voice_speed", 1.0)),
        "audio_design": audio_design,
        "subtitle": script.get("subtitle") or proj.get("subtitle") or {},
        "color_grade": script.get("color_grade") or proj.get("color_grade") or "",
        "shots": shots_out,
        "total_duration": total,
    }
    old_path.write_text(json.dumps(sb, ensure_ascii=False, indent=2), encoding="utf-8")
    _log(f"编译完成 {old_path.name}: {len(shots_out)} 镜 / {total:.2f}s / "
         f"{canvas['aspect']} {canvas['width']}x{canvas['height']} / 台词≤{max_chars} 字")
    for w in warnings:
        _log(f"[warn] {w}")
    if warnings and strict:
        raise SystemExit("[pro_script] --strict：存在告警，中止")
    return old_path


def reverse_from_audio(target) -> dict:
    """音频后置反推：把 TTS/节拍数据写回分镜（audio_sync + 节奏提示）。

    - 每镜写入 speech 起止、句间停顿、能量、是否卡在拍点、语速；
    - 高能量镜追加强动作提示（若 i2v_prompt 尚无），低能量镜追加克制微动提示；
    - 已有 clip 保留，不破坏已生成片段索引。
    """
    ep_dir, _ = _resolve_ep(target)
    sb_path = ep_dir / "storyboard.json"
    beats_p = ep_dir / "audio" / "beats.json"
    if not sb_path.is_file() or not beats_p.is_file():
        _log("缺 storyboard.json 或 audio/beats.json，跳过 --from-audio")
        return {}
    sb = pc.read_json(sb_path)
    beats = pc.read_json(beats_p)
    beat_shots = {str(x.get("id")): x for x in (beats.get("shots") or [])}
    timeline = {}
    tlp = ep_dir / "audio" / "timeline.json"
    if tlp.is_file():
        timeline = pc.read_json(tlp)
    entries_by_shot = {}
    for e in timeline.get("entries") or []:
        entries_by_shot.setdefault(str(e.get("shot")), []).append(e)
    for i, sh in enumerate(sb.get("shots") or []):
        sid = str(sh.get("id"))
        b = beat_shots.get(sid)
        if not b:
            continue
        speech = b.get("speech") or []
        local_speech = [
            {
                "speaker": x.get("speaker"),
                "start": round(float(x.get("local_start", x.get("start", 0))) , 3)
                if "local_start" in x else round(float(x.get("start", 0)) - float(b.get("start", 0)), 3),
                "end": round(float(x.get("local_end", x.get("end", 0))), 3)
                if "local_end" in x else round(float(x.get("end", 0)) - float(b.get("start", 0)), 3),
                "emotion": x.get("emotion", ""),
            }
            for x in speech
        ]
        sh["audio_sync"] = {
            "start": b.get("start"), "end": b.get("end"), "duration": b.get("duration"),
            "energy": b.get("energy"),
            "pauses": b.get("pauses") or [],
            "beat_cut": bool(b.get("on_beat", True)),
            "rhythm_cps": b.get("rhythm_cps"),
            "speech": local_speech,
        }
        # 按节拍反推分镜提示：只微调运动/情绪，不改构图与首帧
        energy = str(b.get("energy") or "medium")
        ip = str(sh.get("i2v_prompt") or "")
        if energy == "high" and "sharp" not in ip and "decisive" not in ip:
            sh["i2v_prompt"] = (ip + "，emotion beat: sharp decisive motion, controlled").strip("，")
        elif energy == "low" and "restrained" not in ip:
            sh["i2v_prompt"] = (ip + "，emotion beat: slow restrained micro-movement").strip("，")
        if b.get("cut_on_beat") is False:
            sh["cut_on_beat"] = False
        else:
            sh["cut_on_beat"] = True
        if b.get("transition_hint") and str(sh.get("transition") or "cut") in ("cut", ""):
            sh["transition"] = b["transition_hint"]
    sb_path.write_text(json.dumps(sb, ensure_ascii=False, indent=2), encoding="utf-8")
    _log(f"--from-audio 反推完成：{len(beat_shots)} 镜写回 audio_sync / 节奏提示")
    return sb


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target", help="<ep_dir> 或 script.json")
    ap.add_argument("--script", default="", help="显式指定 script.json")
    ap.add_argument("--compile", action="store_true", help="script.json -> storyboard.json")
    ap.add_argument("--from-audio", action="store_true", help="audio/beats.json -> 回写分镜节奏")
    ap.add_argument("--strict", action="store_true", help="有告警即失败")
    ap.add_argument("--director", action="store_true",
                    help="编译后跑导演化分镜：补齐环境/动作/表情/运镜字段并重写提示词（离线确定性）")
    ap.add_argument("--director-llm", action="store_true",
                    help="导演化分镜用 LLM（DeepSeek/OpenAI 兼容）逐镜富化，需 API key")
    a = ap.parse_args()
    if not a.compile and not a.from_audio:
        a.compile = True
    if a.compile:
        compile_script(a.target, script_arg=a.script or None, strict=a.strict)
    if a.from_audio:
        reverse_from_audio(a.target)
    if a.director or a.director_llm:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import director_enrich
        ep_dir, sb_path = director_enrich.resolve_ep(a.target)
        if not sb_path.is_file():
            raise SystemExit(f"[pro_script] 导演化分镜缺少 storyboard: {sb_path}")
        director_enrich.enrich(sb_path, use_llm=bool(a.director_llm), strict=a.strict)


if __name__ == "__main__":
    main()
