#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""电影化短剧（cinema-v2）剧本/分镜校验与编译。

cinema-v2 和旧版「小说推文逐句配图」的根本区别：
  * 以「场次 scene」为单位组织：每场固定地点/光线/陈设/机位（plate），
    同场景的镜头只换机位、景别、轴线，背景由同一张场景 plate 裁切而来；
  * 故事靠**场景动作 + 角色对白**推进，禁止旁白解说（speaker=旁白 直接报错）；
  * 允许无台词的动作镜/反应镜/空镜插入镜（text 为空 + duration_s）；
  * 对口型镜头必须正对/看向镜头，禁止「回头/转身/背对/侧对」动作（会把脸转走，
    LatentSync 无脸可贴、身份漂移——第九特区 ep01 的头号翻车点）。

目录约定（ep_dir，例如 第九特区/ep01_cinema/）：
  screenplay.json   —— 本文件输入（人写/LLM 写，场次+镜头）
  shots.json        —— 编译出的扁平分镜，供 tts_multi / cinema_stills / i2v 使用
  plates/           —— 每场场景底图（由 cinema_stills.py 生成）
  stills/           —— 每镜关键帧 + 末帧（用于首尾帧 i2v）
  out/              —— 配音、cues、成片

用法：
  python tools/cinema_prep.py <ep_dir_or_screenplay.json> --compile
  python tools/cinema_prep.py <ep_dir_or_screenplay.json> --check --strict
"""
import argparse
import json
import re
import sys
from pathlib import Path

SHOT_SIZES = {
    "establishing", "extreme_wide", "wide", "full", "medium", "medium_close",
    "close", "extreme_close", "ots", "insert", "macro", "reaction",
}
WIDE = {"establishing", "extreme_wide", "wide"}
SILENT_KINDS = {"establishing", "action", "reaction", "insert", "transition"}
FORBIDDEN_LIP = ("回头", "转身", "背对", "背向", "侧对", "侧身", "转过头", "转过去",
                 "走开", "离开画面", "夺门而出", "扭头")
NARRATOR = {"旁白", "narrator", "narration", "画外音", "解说", "旁白君"}
CPS = 4.2


def _log(m):
    print(f"[cinema] {m}", flush=True)


def _load_series(ep_dir: Path):
    sp = ep_dir.parent / "series.json"
    if sp.exists():
        try:
            return json.loads(sp.read_text(encoding="utf-8-sig"))
        except Exception:
            return {}
    return {}


def _sanitize(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]+", "_", str(s or "")).strip("_") or "S"


def _num4(v):
    return isinstance(v, (list, tuple)) and len(v) == 4 and all(isinstance(x, (int, float)) for x in v)


def _norm_crop(crop):
    if crop is None:
        return [0.0, 0.0, 1.0, 1.0]
    return [float(x) for x in crop]


def _cast_names(shot):
    names = []
    for c in (shot.get("compose") or []):
        if isinstance(c, str):
            n = c
        else:
            n = c.get("char")
        if n and n not in names:
            names.append(n)
    for n in (shot.get("cast") or []):
        if isinstance(n, str) and n and n not in names:
            names.append(n)
    return names


def _compose_entries(shot, chars):
    out = []
    src = shot.get("compose")
    if src is None:
        # 旧写法：cast:["女人"] + mask（可选）
        for c in (shot.get("cast") or []):
            if isinstance(c, dict):
                out.append(c)
            elif isinstance(c, str) and c in chars:
                out.append({"char": c})
        return out
    for c in src:
        if isinstance(c, str):
            if c in chars:
                out.append({"char": c})
        elif isinstance(c, dict) and c.get("char") in chars:
            out.append(c)
    return out


def validate(data, series, ep_dir):
    errors, warns = [], []
    chars = series.get("characters") or {}
    locs = series.get("locations") or {}
    scenes = data.get("scenes") or []
    if not scenes:
        errors.append("没有 scenes（cinema-v2 必须以场次组织）")
        return errors, warns, {}

    shots_flat = []
    dialogue = silent = lipn = 0
    for si, scene in enumerate(scenes, 1):
        sid = scene.get("id") or f"S{si}"
        loc_id = scene.get("location") or ""
        if loc_id not in locs and not (scene.get("set") or {}).get("prompt"):
            warns.append(f"{sid}: location={loc_id} 不在 series.locations 且无 set.prompt")
        st = scene.get("set") or {}
        plates = st.get("plates") or {}
        if not plates:
            errors.append(f"{sid}: 缺 set.plates（同场景多机位必须挂在统一场景 plate 上）")
        for pname, p in plates.items():
            if not isinstance(p, dict):
                errors.append(f"{sid}: plate {pname} 定义必须是对象")
                continue
            if not p.get("prompt") and not p.get("from"):
                errors.append(f"{sid}: plate {pname} 缺 prompt/from")
            if p.get("from") and p["from"] not in plates:
                errors.append(f"{sid}: plate {pname} 的 from={p['from']} 不存在")
        shots = scene.get("shots") or []
        if not shots:
            errors.append(f"{sid}: 没有 shots")
            continue
        scene_sizes = set()
        scene_talk = 0
        prev_key = None
        for k, shot in enumerate(shots, 1):
            shid = shot.get("id") or f"{sid}-{k}"
            kind = (shot.get("kind") or "").strip()
            text = str(shot.get("text") or "").strip()
            speaker = str(shot.get("speaker") or "").strip()
            if speaker in NARRATOR:
                errors.append(f"{shid}: 出现旁白解说（speaker={speaker}）——短剧靠场景和对白讲故事，禁止旁白")
            if kind in ("narration", "narrator", "voiceover"):
                errors.append(f"{shid}: kind={kind} 是解说镜，cinema-v2 禁止")
            # 对白/静默
            if text:
                if speaker in ("", "-", "无"):
                    errors.append(f"{shid}: 有台词但缺 speaker")
                elif speaker not in chars:
                    errors.append(f"{shid}: speaker={speaker} 不在 series.characters")
                if speaker in NARRATOR:
                    pass
                nchar = len(re.sub(r"\s", "", text))
                if nchar > 30:
                    errors.append(f"{shid}: 台词 {nchar} 字 >30，电影对白要短（建议 ≤16 字）")
                elif nchar > 22:
                    warns.append(f"{shid}: 台词 {nchar} 字偏长，建议拆成正反打两句")
                scene_talk += 1
                dialogue += 1
            else:
                silent += 1
                if kind and kind not in SILENT_KINDS:
                    warns.append(f"{shid}: 无台词但 kind={kind}（建议 establishing/action/reaction/insert）")
                dur = shot.get("duration_s")
                if dur is None:
                    errors.append(f"{shid}: 无台词镜头必须写 duration_s（1.0~4.0s）")
                elif not (0.8 <= float(dur) <= 5.0):
                    errors.append(f"{shid}: 无台词镜头 duration_s={dur} 超出合理范围 0.8~5.0s")
            # 景别
            ss = shot.get("shot_size") or ""
            if ss not in SHOT_SIZES:
                warns.append(f"{shid}: shot_size={ss!r} 非标准（{sorted(SHOT_SIZES)}）")
            else:
                scene_sizes.add(ss)
            # plate / crop
            plate = shot.get("plate")
            if plates and plate not in plates:
                errors.append(f"{shid}: plate={plate!r} 不在本场 plates {list(plates)}")
            crop = shot.get("crop")
            if crop is not None:
                if not _num4(crop):
                    errors.append(f"{shid}: crop 必须是 [x0,y0,x1,y1]")
                else:
                    x0, y0, x1, y1 = [float(x) for x in crop]
                    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
                        errors.append(f"{shid}: crop={crop} 越界或 x0>=x1/y0>=y1")
            # 人物 compose
            comp = shot.get("compose")
            cast = _cast_names(shot)
            for c in cast:
                if c not in chars:
                    errors.append(f"{shid}: cast/compose 角色 {c} 不在 series.characters")
            for ce in (comp or []):
                if isinstance(ce, dict):
                    m = ce.get("mask")
                    if m is not None:
                        if not _num4(m):
                            errors.append(f"{shid}: compose[{ce.get('char')}].mask 必须是 [x0,y0,x1,y1]")
                        else:
                            mx0, my0, mx1, my1 = [float(x) for x in m]
                            if not (0 <= mx0 < mx1 <= 1 and 0 <= my0 < my1 <= 1):
                                errors.append(f"{shid}: compose[{ce.get('char')}].mask={m} 越界")
                    if ce.get("char") not in chars:
                        errors.append(f"{shid}: compose 角色 {ce.get('char')} 不在 series.characters")
            # 口型约束
            lip = shot.get("lip")
            if lip is None:
                lip = bool(text and speaker in cast)
            if lip:
                if not text:
                    errors.append(f"{shid}: lip=true 但没有台词")
                if speaker not in cast:
                    errors.append(f"{shid}: lip=true 但 speaker={speaker} 不在 cast {cast}（说话人必须出镜）")
                act = " ".join(str(shot.get(k) or "") for k in ("i2v_prompt", "action", "motion", "visual"))
                bad = [w for w in FORBIDDEN_LIP if w in act]
                if bad:
                    errors.append(f"{shid}: 口型镜动作含 {bad}——会把脸转走/背对镜头，LatentSync 无法贴嘴"
                                  f"（改为正对/侧前 3/4 脸、眼神交流，转身动作放到无台词镜）")
                if kind in SILENT_KINDS and text:
                    warns.append(f"{shid}: 有台词的动作镜 lip 默认 false（画外音/群像），请显式写 lip")
                lipn += 1
            # i2v 动作
            act = (shot.get("i2v_prompt") or shot.get("action") or shot.get("motion") or "").strip()
            if not act and not shot.get("still"):
                warns.append(f"{shid}: 缺 i2v_prompt/action：i2v 只会放默片/飘移")
            if len(act) > 80:
                warns.append(f"{shid}: i2v_prompt {len(act)} 字 >80，动作会被稀释（只写一个主要动作）")
            # 连续镜防跳切
            key = (plate, tuple(crop or []), ss)
            if prev_key == key and not shot.get("jump_cut"):
                errors.append(f"{shid}: 与上一镜 plate/crop/景别完全相同 → 跳切；换景别或换 crop/机位")
            prev_key = key
            # 首尾帧
            if shot.get("end_compose") or shot.get("end_crop"):
                if shot.get("end_crop") is not None and not _num4(shot.get("end_crop")):
                    errors.append(f"{shid}: end_crop 必须是 [x0,y0,x1,y1]")
                for ce in (shot.get("end_compose") or []):
                    if isinstance(ce, dict) and ce.get("char") not in chars:
                        errors.append(f"{shid}: end_compose 角色 {ce.get('char')} 不在 series.characters")
            # 输出扁平镜头
            out = dict(shot)
            out["id"] = shid
            out["scene_id"] = sid
            out["scene"] = loc_id or scene.get("scene") or ""
            out["kind"] = kind or ("dialogue" if text else "action")
            out["speaker"] = "" if text == "" else speaker
            out["text"] = text
            out["cast"] = cast
            out["compose_entries"] = _compose_entries(shot, chars)
            out["lip"] = bool(lip)
            out["duration_s"] = shot.get("duration_s")
            out["crop"] = _norm_crop(shot.get("crop"))
            out["plate"] = plate or "A"
            out["plate_file"] = f"plates/{_sanitize(sid)}_{plate or 'A'}.png"
            out["_scene"] = scene
            out["_global_index"] = len(shots_flat) + 1
            shots_flat.append(out)
        if len(shots) >= 3 and len(scene_sizes) < 2:
            errors.append(f"{sid}: 本场景别只有 {scene_sizes}——必须换景别（远/中/近/特写），不能一镜到底")
        if len(scene_sizes) >= 1 and not any(s.get("shot_size") in WIDE for s in shots) and len(shots) >= 3:
            warns.append(f"{sid}: 本场没有全景/中全景交代空间位置，建议开场给一个 establishing/wide")
        if scene_talk == 0 and len(shots) >= 3:
            warns.append(f"{sid}: 本场没有任何对白——检查是不是又写成了哑剧/旁白推文")

    if dialogue == 0:
        errors.append("全片没有一句角色对白——短剧必须靠场景和对话推进")
    if dialogue + silent == 0:
        errors.append("没有任何镜头")
    total_lines = dialogue + silent
    if total_lines and dialogue / total_lines < 0.4:
        warns.append(f"对白镜占比 {dialogue}/{total_lines} 偏低；动作/反应镜不要压过对白")

    # 全局时长估算
    est = 0.0
    for sh in shots_flat:
        if sh.get("text"):
            est += max(0.8, len(re.sub(r"\s", "", sh["text"])) / CPS)
            if sh.get("duration_s"):
                est = 0  # ignore below
        elif sh.get("duration_s"):
            est += float(sh["duration_s"])
    summary = {"scenes": len(scenes), "shots": len(shots_flat), "dialogue": dialogue,
               "silent": silent, "lip": lipn, "shots_flat": shots_flat}
    return errors, warns, summary


def compile_shots(data, series, ep_dir, summary):
    chars = series.get("characters") or {}
    locs = series.get("locations") or {}
    ep_name = ep_dir.name
    flat = []
    for sh in summary["shots_flat"]:
        scene = sh.pop("_scene")
        gi = sh.pop("_global_index")
        st = scene.get("set") or {}
        loc = locs.get(sh.get("scene")) or {}
        # 场景环境英文（供视觉提示/旧工具回退）
        env_bits = [st.get("prompt"), loc.get("env"), loc.get("light"), loc.get("palette")]
        env_en = ", ".join(x for x in env_bits if x)
        # visual：镜头里实际内容（英文优先，便于未来切回 sd_gen）
        vis = sh.get("visual") or sh.get("visual_en") or ""
        if not vis:
            descs = []
            for ce in sh.get("compose_entries") or []:
                ch = chars.get(ce.get("char"), {})
                d = " ".join(x for x in (ce.get("desc"), ce.get("char"), ce.get("en")) if x)
                if ch.get("appearance"):
                    d = f"{d}, {ch['appearance']}"
                if ch.get("wardrobe"):
                    d += f", {ch['wardrobe']}"
                descs.append(d.strip(", "))
            vis = f"{sh.get('shot_size','medium')} shot, " + "; ".join(descs)
            if sh.get("action"):
                vis += f", {sh['action']}"
            if env_en:
                vis += f", {env_en}"
        sh["visual"] = vis
        sh["scene_env_en"] = env_en
        sh["i2v_prompt"] = sh.get("i2v_prompt") or sh.get("action") or ""
        if sh.get("i2v_seed") is None:
            sh["i2v_seed"] = 810000 + gi * 37 + int(loc.get("seed") or 0) % 1000
        sh["src"] = sh.get("src") or f"images/{ep_name}/scene-{gi:02d}.png"
        # 兼容字段
        sh["on_screen"] = sh["cast"][0] if sh.get("cast") else ""
        sh["camera"] = {"push_in": "zoomIn", "pull_out": "zoomOut",
                        "pan_left": "panLeft", "pan_right": "panRight"}.get(sh.get("camera_move"), "static")
        sh["index"] = gi
        # 全部镜头走首尾帧 FLF：没给 end_crop 就是固定机位（末帧=首帧），
        # 有 end_crop 就是推/拉镜；首尾共同约束住背景，i2v 不会中途长出车/人。
        sh["end_src"] = sh.get("end_src") or f"images/{ep_name}/scene-{gi:02d}-end.png"
        sh["end_crop"] = _norm_crop(sh.get("end_crop") or sh.get("crop"))
        sh["end_compose"] = sh.get("end_compose") or sh.get("compose") or []
        # 去掉生成器临时字段
        sh.pop("plate_file", None)
        flat.append(sh)
    out = {
        "series": data.get("series") or series.get("series") or ep_dir.parent.name,
        "episode": data.get("episode", 1),
        "title": data.get("title", ""),
        "format": data.get("format") or "cinema-v2",
        "logline": data.get("logline", ""),
        "scenes": data.get("scenes"),   # 保留原场次定义供 cinema_stills 使用
        "shots": flat,
    }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input", help="ep_dir 或 screenplay.json")
    ap.add_argument("--compile", action="store_true", help="校验并写出 shots.json")
    ap.add_argument("--check", action="store_true", help="只校验")
    ap.add_argument("--strict", action="store_true", help="ERROR 退出码 1")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    inp = Path(args.input).resolve()
    if inp.is_dir():
        ep_dir = inp
        sp = ep_dir / (inp.name if inp.name.endswith(".json") else "screenplay.json")
        if not sp.exists():
            sp = ep_dir / "screenplay.json"
    else:
        ep_dir = inp.parent
        sp = inp
    if not sp.exists():
        raise SystemExit(f"[err] 找不到 screenplay: {sp}")
    data = json.loads(sp.read_text(encoding="utf-8-sig"))
    series = _load_series(ep_dir)
    errors, warns, summary = validate(data, series, ep_dir)
    for w in warns:
        print("  WARN ", w)
    for e in errors:
        print("  FAIL ", e)
    s = {k: v for k, v in summary.items() if k != "shots_flat"}
    if args.json:
        print(json.dumps({"errors": errors, "warnings": warns, "summary": s},
                         ensure_ascii=False, indent=2))
    else:
        print(f"[cinema] 场次 {s.get('scenes',0)} · 镜头 {s.get('shots',0)} · "
              f"对白 {s.get('dialogue',0)} · 无台词动作/反应 {s.get('silent',0)} · "
              f"口型 {s.get('lip',0)} · 旁白 0")
        print(f"[cinema] 结果: {'PASS' if not errors else 'FAIL'} ({len(errors)} FAIL / {len(warns)} WARN)")
    if args.compile and not errors:
        out = compile_shots(data, series, ep_dir, summary)
        p = ep_dir / "shots.json"
        p.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        _log(f"已编译 {len(out['shots'])} 镜 -> {p}")
        # 同步首尾帧/运镜/提示词到已有 video.json（保留 clip/cues 等产物字段）
        vj = ep_dir / "video.json"
        if vj.is_file():
            try:
                v = json.loads(vj.read_text(encoding="utf-8-sig"))
                vsc = v.get("scenes") or []
                if len(vsc) == len(out["shots"]):
                    for vs, sh in zip(vsc, out["shots"]):
                        for k in ("end_src", "end_crop", "end_compose", "camera_move",
                                  "i2v_prompt", "crop", "cast", "speaker", "kind"):
                            if k in sh:
                                vs[k] = sh[k]
                    vj.write_text(json.dumps(v, ensure_ascii=False, indent=2), encoding="utf-8")
                    _log(f"已同步首尾帧/运镜字段 -> {vj.name}")
            except Exception as e:
                _log(f"! 同步 video.json 失败: {e}")
    return 1 if (errors and args.strict) else 0


if __name__ == "__main__":
    sys.exit(main())
