#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T7 drama_anime I2V：Wan2.2 A14B I2V（high/low 双专家 + lightx2v 4step，720p 81 帧，--lowvram）

- 每镜 WAN_CANDIDATES 条候选 → shots/sXX/clip_c1.mp4 / clip_c2.mp4 + candidates.json
- mode=dynamic_comic 跳过（留给 T9 动态漫）
- chain:true 抽上一镜尾帧当本镜首帧（仅同场同机位连续动作）
- 失败/显存不足自动降级 5B，日志写 [warn] fallback wan22_5b
- 有脸镜头禁用 zoompan（本模块不生成任何 zoompan 静帧）
"""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "_vendor"))
import asset_bible as ab  # noqa: E402
import drama_comfy as dc  # noqa: E402
import pro_canvas as pc  # noqa: E402
import wan22_a14b_i2v as wa  # noqa: E402

try:
    import wan22_5b_i2v as w22  # noqa: E402
except Exception:
    w22 = None

from comfy_client import ComfyClient  # noqa: E402

FFMPEG = os.environ.get("FFMPEG") or "ffmpeg"
A14B_NEG = "deformed hands, extra fingers, extra limbs, text, watermark, face distortion, flicker"
MOVE_EN = {
    "固定": "static camera, steady frame",
    "static": "static camera, steady frame",
    "推": "slow push in",
    "push_in": "slow push in",
    "拉": "slow pull out",
    "pull_out_slow": "slow pull out",
    "拉远": "slow pull out",
    "摇": "slow pan",
    "pan": "slow pan",
    "left": "slow pan left",
    "right": "slow pan right",
    "移": "slow tracking shot",
    "跟": "follow shot",
}


def _log(m):
    print(f"[drama_i2v {time.strftime('%H:%M:%S')}] {m}", flush=True)


def _sha(s):
    return hashlib.sha1(str(s).encode()).hexdigest()[:8]


def _prompt_of(shot):
    if str(shot.get("i2v_prompt") or "").strip():
        act = str(shot["i2v_prompt"]).strip()
    else:
        act = str(shot.get("action") or "").strip()
    emo = ""
    dlg = shot.get("dialogue") or []
    if dlg:
        emo = str(dlg[0].get("emotion") or "").strip()
    mv = str(shot.get("camera_move") or "固定").strip()
    mv_en = MOVE_EN.get(mv, mv if mv in ("static", "push_in", "pull_out") else "static camera")
    parts = [act, mv_en]
    if emo:
        parts.append(f"表情：{emo}")
    parts.append("人物动作自然克制，表情细微变化，保持首帧构图、光线和场景完全一致，不闪烁")
    return "，".join(p for p in parts if p)


def _snap(n, max_frames=121):
    n = max(17, min(max_frames, int(n)))
    up = ((n - 1 + 3) // 4) * 4 + 1
    if up <= max_frames:
        return up
    return ((max_frames - 1) // 4) * 4 + 1


def _frames_for(shots, shot, timeline, fps=25, default=81, max_frames=121):
    if shot.get("frames"):
        return _snap(int(shot["frames"]), max_frames)
    # 任务书默认 720p 81 帧；若镜头很短(<=3.5s) 可用更少帧
    dur = float(shot.get("duration") or 0)
    if timeline:
        for s in timeline.get("shots", []):
            if s.get("id") == shot.get("id"):
                dur = float(s.get("duration") or dur)
    if dur and dur > 0:
        want = dur * fps
        # 不超过 81 帧（任务书固定 81 帧）；短镜用 4n+1
        if want < default:
            return _snap(want, default)
    return _snap(default, max_frames)


def _extract_last_frame(clip, out_png):
    out_png.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-sseof", "-0.2", "-i", str(clip),
                    "-update", "1", "-q:v", "1", str(out_png)], check=True)
    if not out_png.is_file():
        subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", str(clip),
                        "-vf", "select=eq(n\\,99999)", "-vframes", "1", str(out_png)], check=True)
    return out_png


def _download_video(item, dest):
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".raw.mp4")
    dc.fetch_output(item, tmp)
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", str(tmp),
                    "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
                    "-pix_fmt", "yuv420p", "-r", "25", str(dest)], check=True)
    try:
        tmp.unlink()
    except Exception:
        pass
    return dest


def _run_a14b(c, start_img, prompt, neg, w, h, frames, steps, cfg, seed, sampler="euler"):
    name = wa.upload_image(c, str(start_img))
    wf = wa.build_workflow(name, prompt, neg, w, h, frames, steps, seed,
                           cfg=cfg, shift=8.0, sampler=sampler, scheduler="simple",
                           lora_high=wa.LORA_HIGH, lora_low=wa.LORA_LOW,
                           lora_strength=1.0)
    return wa.run(c, wf, timeout=7200)


def _run_5b(c, start_img, prompt, neg, w, h, frames, steps, cfg, seed):
    if w22 is None:
        raise RuntimeError("wan22_5b module unavailable")
    name = w22.upload_image(c, str(start_img))
    lora = os.environ.get("WAN22_5B_LORA", "Wan22-Turbo/Wan22_TI2V_5B_Turbo_lora_rank_64_fp16.safetensors")
    wf = w22.build_workflow(name, prompt, neg, w, h, frames, steps, seed,
                            cfg=cfg, shift=8.0, lora=lora, lora_strength=1.0,
                            sampler="uni_pc", decode_mode="separate")
    return w22.run(c, wf, timeout=7200)


def run(storyboard_path, only="", force=False, candidates=None, frames_override=0,
        keep_comfy=False, lowvram=True):
    sb_path = Path(storyboard_path).resolve()
    ep_dir = sb_path.parent
    sb, shots = ab.load_storyboard(sb_path)
    bible = ab.load_bible(ep_dir)
    errs = ab.validate_bible(bible) + ab.validate_storyboard(sb, bible)
    if errs:
        raise SystemExit("[i2v] bible/storyboard 校验失败:\n  - " + "\n  - ".join(errs))
    timeline = None
    tl_p = ep_dir / "audio" / "timeline.json"
    if tl_p.is_file():
        timeline = json.loads(tl_p.read_text(encoding="utf-8"))
    canvas = pc.resolve_canvas(ep_dir, sb)
    w, h = int(canvas["keyframe_width"]), int(canvas["keyframe_height"])
    _log(f"画布 {canvas['aspect']} → i2v {w}x{h}")
    n_cand = int(candidates if candidates is not None else os.environ.get("WAN_CANDIDATES", "2"))
    n_cand = max(1, n_cand)
    only_set = {x.strip() for x in (only or "").split(",") if x.strip()}

    # A14B 需要 --lowvram 串行跑
    dc.kill_server()
    dc.ensure_server(lowvram=lowvram, wait=240)
    c = ComfyClient()
    meta_all = {}
    for idx, shot in enumerate(shots):
        sid = str(shot.get("id") or f"s{idx+1:02d}")
        if only_set and sid not in only_set:
            continue
        mode = str(shot.get("mode") or "i2v")
        if mode == "dynamic_comic":
            _log(f"{sid}: mode=dynamic_comic，跳过 i2v")
            meta_all[sid] = {"mode": "dynamic_comic", "skipped": True,
                             "reason": "dynamic_comic handled by T9"}
            continue
        shot_dir = ep_dir / "shots" / sid
        shot_dir.mkdir(parents=True, exist_ok=True)
        first_png = shot_dir / "first.png"
        if not first_png.is_file():
            raise SystemExit(f"[i2v] {sid} 缺关键帧 {first_png}（先跑 stills）")
        cand_paths = [shot_dir / f"clip_c{k}.mp4" for k in range(1, n_cand + 1)]
        if not force and all(p.is_file() and p.stat().st_size > 1000 for p in cand_paths):
            _log(f"{sid}: 已有候选，跳过（--force 重出）")
            shot["clip"] = f"shots/{sid}/clip_c1.mp4"
            shot["clips"] = [f"shots/{sid}/clip_c{k}.mp4" for k in range(1, n_cand + 1)]
            continue

        # chain:true → 抽上一镜尾帧；仅允许同场连续动作
        start_img = first_png
        chained_from = None
        if shot.get("chain"):
            prev = shots[idx - 1] if idx > 0 else None
            if prev and str(prev.get("scene")) == str(shot.get("scene")):
                prev_clip_rel = prev.get("clip") or f"shots/{prev.get('id')}/clip_c1.mp4"
                prev_clip = ep_dir / str(prev_clip_rel)
                if prev_clip.is_file():
                    orig = shot_dir / "first_keyframe.png"
                    if not orig.is_file():
                        shutil.copyfile(first_png, orig)
                    chained = _extract_last_frame(prev_clip, shot_dir / "first_chained.png")
                    shutil.copyfile(chained, first_png)
                    start_img = first_png
                    chained_from = str(prev_clip_rel)
                    _log(f"{sid}: chain 尾帧来自 {prev_clip_rel}")
                else:
                    _log(f"[warn] {sid}: chain=true 但上一镜片段不存在，改用关键帧首帧")
            else:
                _log(f"[warn] {sid}: chain=true 仅限同场同机位连续动作，已忽略")

        prompt = _prompt_of(shot)
        neg = ", ".join(x for x in (A14B_NEG, str((bible.get("style") or {}).get("negative") or "")) if x)
        frames = frames_override if frames_override else _frames_for(shots, shot, timeline)
        frames = _snap(frames)
        steps = int(os.environ.get("WAN_STEPS", "4"))
        cfg = float(os.environ.get("WAN_CFG", "1.0"))
        base_seed = int(shot.get("i2v_seed") if shot.get("i2v_seed") is not None
                        else (int(hashlib.sha1(f"{sb_path.parent.name}:{sid}".encode()).hexdigest()[:8], 16) & 0x7FFFFFFF))
        cand_meta = []
        for k in range(1, n_cand + 1):
            seed = base_seed + (k - 1) * 1009
            t0 = time.time()
            engine_used = "wan22_a14b"
            fallback = False
            err = None
            try:
                outs = _run_a14b(c, start_img, prompt, neg, w, h, frames, steps, cfg, seed)
                dest = _download_video(outs[0], cand_paths[k - 1])
            except Exception as e:
                err = str(e)[:500]
                _log(f"[warn] fallback wan22_5b: {sid} c{k}: {err}")
                engine_used = "wan22_5b"
                fallback = True
                outs = _run_5b(c, start_img, prompt, neg, w, h, min(frames, 121), 4, 1.0, seed)
                dest = _download_video(outs[0], cand_paths[k - 1])
            el = time.time() - t0
            _log(f"{sid} c{k}: {engine_used} {el/60:.1f}min seed={seed} frames={frames} -> {dest.name}")
            cand_meta.append({
                "candidate": k, "file": f"shots/{sid}/{dest.name}", "seed": seed,
                "engine": engine_used, "fallback": fallback, "error": err,
                "elapsed_s": round(el, 1), "frames": frames, "fps": 25,
                "size": [w, h], "steps": steps, "cfg": cfg,
            })
        cm = {
            "shot_id": sid, "scene": shot.get("scene"), "mode": mode,
            "prompt": prompt, "negative": neg, "frames": frames, "fps": 25,
            "size": [w, h], "steps": steps, "cfg": cfg,
            "start_image": str(start_img.relative_to(ep_dir)),
            "chained_from": chained_from, "candidates": cand_meta,
            "chosen": 1, "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        (shot_dir / "candidates.json").write_text(json.dumps(cm, ensure_ascii=False, indent=2), encoding="utf-8")
        meta_all[sid] = cm
        shot["clip"] = f"shots/{sid}/clip_c1.mp4"
        shot["clips"] = [x["file"] for x in cand_meta]
        shot["clip_frames"] = frames
        shot["clip_fps"] = 25
        shot["clip_engine"] = cand_meta[0]["engine"]
        shot["i2v_elapsed_s"] = cand_meta[0]["elapsed_s"]
        sb_path.write_text(json.dumps(sb, ensure_ascii=False, indent=2), encoding="utf-8")
    (ep_dir / "i2v_meta.json").write_text(json.dumps(meta_all, ensure_ascii=False, indent=2), encoding="utf-8")
    if not keep_comfy:
        dc.kill_server()
    return meta_all


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("storyboard", help="<ep>/storyboard.json")
    ap.add_argument("--only", default="")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--candidates", type=int, default=None)
    ap.add_argument("--frames", type=int, default=0)
    ap.add_argument("--keep-comfy", action="store_true")
    ap.add_argument("--no-lowvram", action="store_true")
    a = ap.parse_args()
    run(a.storyboard, only=a.only, force=a.force, candidates=a.candidates,
        frames_override=a.frames, keep_comfy=a.keep_comfy, lowvram=not a.no_lowvram)


if __name__ == "__main__":
    main()
