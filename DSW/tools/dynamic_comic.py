#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T9 动态漫：mode=dynamic_comic 镜头。
first.png + 台词音频 → LatentSync 1.6 驱动嘴型 → 2.5D 轻推拉/呼吸 → shots/sXX/clip_dc.mp4

用法:
  python tools/dynamic_comic.py <storyboard.json> [--only s02,s03] [--force] [--steps 20]
输出:
  shots/<sid>/clip_dc.mp4 + dc_meta.json；更新 storyboard 的 clip / clip_dc
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import drama_comfy as dc  # noqa: E402  (先 load .env)
import asset_bible as ab  # noqa: E402
import drama_metrics as dm  # noqa: E402
import lipsync as ls  # noqa: E402
import pro_canvas as pc  # noqa: E402

FFMPEG = os.environ.get("FFMPEG") or "ffmpeg"
FPS = 25


def _log(m):
    print(f"[dynamic_comic {time.strftime('%H:%M:%S')}] {m}", flush=True)


def _dur(p):
    return ls.probe_dur(p)


def _make_still_video(png, out_mp4, dur, fps=FPS, frames=None, w=1280, h=720):
    if frames:
        n = int(frames)
        cmd = [FFMPEG, "-y", "-loglevel", "error", "-loop", "1", "-i", str(png),
               "-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
                      f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps={fps}",
               "-frames:v", str(n), "-c:v", "libx264", "-preset", "veryfast",
               "-crf", "16", "-pix_fmt", "yuv420p", str(out_mp4)]
    else:
        cmd = [FFMPEG, "-y", "-loglevel", "error", "-loop", "1", "-i", str(png),
               "-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
                      f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps={fps}",
               "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "veryfast",
               "-crf", "16", "-pix_fmt", "yuv420p", str(out_mp4)]
    subprocess.run(cmd, check=True)


def _apply_25d(in_mp4, out_mp4, dur, fps=FPS, push=True, w=1280, h=720):
    """2.5D 轻推拉 + 轻微上下呼吸（zoompan 仅用于动态漫，不用于有脸 i2v 镜）。"""
    n = max(2, int(round(dur * fps)))
    # 缓慢推近 1.00 → 1.045，配合轻微纵向漂移
    z = f"1.0+0.045*on/{max(1, n - 1)}" if push else "1.02"
    y = f"(ih-ih/zoom)/2 + 4*sin(on/12)"
    vf = (f"zoompan=z='{z}':x='(iw-iw/zoom)/2':y='{y}':d=1:s={w}x{h}:fps={fps},"
          f"trim=duration={dur:.3f},setpts=PTS-STARTPTS,format=yuv420p")
    cmd = [FFMPEG, "-y", "-loglevel", "error", "-i", str(in_mp4), "-vf", vf,
           "-an", "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "medium",
           "-crf", "18", "-pix_fmt", "yuv420p", str(out_mp4)]
    subprocess.run(cmd, check=True)


def _fallback_mouth(in_mp4, out_mp4, dur, fps=FPS):
    """LatentSync 不可用时的兜底：原图轻推拉（无口型），保证动态漫镜仍可出片。"""
    _apply_25d(in_mp4, out_mp4, dur, fps=fps, push=True)


def run(storyboard_path, only="", force=False, steps=20, guidance=1.5):
    global FPS
    sb_path = Path(storyboard_path).resolve()
    ep_dir = sb_path.parent
    sb, shots = ab.load_storyboard(sb_path)
    canvas = pc.resolve_canvas(ep_dir, sb)
    FPS = int(canvas["fps"])
    CW, CH = int(canvas["keyframe_width"]), int(canvas["keyframe_height"])
    _log(f"画布 {canvas['aspect']} → 动态漫 {CW}x{CH} @ {FPS}fps")
    tl = {}
    tlp = ep_dir / "audio" / "timeline.json"
    if tlp.is_file():
        tl = json.loads(tlp.read_text(encoding="utf-8"))
    durations = {str(s.get("id")): float(s.get("duration") or 0) for s in (tl.get("shots") or [])}

    only_set = {x.strip() for x in (only or "").split(",") if x.strip()}
    work = Path(os.environ.get("AV_SCRATCH", "/tmp/_scratch")) / "dc_work"
    work.mkdir(parents=True, exist_ok=True)
    jobs = []
    skipped = {}
    for idx, shot in enumerate(shots):
        sid = str(shot.get("id") or f"s{idx+1:02d}")
        if only_set and sid not in only_set:
            continue
        if str(shot.get("mode") or "") != "dynamic_comic":
            continue
        shot_dir = ep_dir / "shots" / sid
        shot_dir.mkdir(parents=True, exist_ok=True)
        out_mp4 = shot_dir / "clip_dc.mp4"
        if not force and out_mp4.is_file() and out_mp4.stat().st_size > 10000 and (shot_dir / "dc_meta.json").is_file():
            _log(f"{sid}: 已存在，跳过")
            shot["clip"] = f"shots/{sid}/clip_dc.mp4"
            continue
        first_png = shot_dir / "first.png"
        if not first_png.is_file():
            _log(f"[warn] {sid}: 缺 first.png，跳过")
            skipped[sid] = "missing_first_png"
            continue
        audio = ep_dir / "audio" / f"{sid}.wav"
        if not audio.is_file():
            _log(f"[warn] {sid}: 缺 audio/{sid}.wav，跳过")
            skipped[sid] = "missing_audio"
            continue
        adur = ls.wav_dur(audio)
        dur = max(adur + 0.25, durations.get(sid, 0) or 0)
        target = shot.get("duration")
        if target:
            dur = max(dur, float(target))
        jobs.append((sid, shot, shot_dir, first_png, audio, adur, dur, out_mp4))

    if not jobs:
        _log("没有需要生成的 dynamic_comic 镜头")
        return {}

    # 没脸/非正面：记录跳过原因
    stage_items = []
    for sid, shot, shot_dir, png, audio, adur, dur, out_mp4 in jobs:
        faces = dm.face_embeds(str(png))
        fr = next((f for f in faces if f.get("frontal")), None)
        if not fr:
            _log(f"[warn] {sid}: 关键帧未检出正面人脸（faces={len(faces)}），将用 2.5D 兜底")
            skipped[sid] = "no_frontal_face"
        # 静态视频源（LatentSync 需要音节对齐的连续画面）
        src_mp4 = shot_dir / "_dc_src.mp4"
        _make_still_video(png, src_mp4, dur, fps=FPS, w=CW, h=CH)
        trim_mp4 = shot_dir / "_dc_trim.mp4"
        ls.trim_clip(src_mp4, trim_mp4, dur, FPS)
        wav = shot_dir / "_dc_audio.wav"
        shutil.copy2(audio, wav)
        stage_items.append((sid, shot, shot_dir, src_mp4, trim_mp4, wav, adur, dur, out_mp4, fr))

    # 先杀 ComfyUI 释放显存（LatentSync 与 ComfyUI 串行）
    dc.kill_server()
    ls.kill_comfy()
    ls.check_latentsync()
    got, mwork = ls.run_latentsync_batch(
        [(i, it[4], it[5]) for i, it in enumerate(stage_items)],
        tag="dc", steps=steps, guidance=guidance)
    (ep_dir / "_tmp").mkdir(parents=True, exist_ok=True)
    try:
        for lname in ("latentsync.log",):
            lp = mwork / lname
            if lp.is_file():
                shutil.copy2(lp, ep_dir / "_tmp" / "lipsync" / lname if (ep_dir / "_tmp" / "lipsync").is_dir()
                             else ep_dir / "_tmp" / lname)
    except Exception:
        pass

    meta_all = {}
    for i, (sid, shot, shot_dir, src_mp4, trim_mp4, wav, adur, dur, out_mp4, fr) in enumerate(stage_items):
        t0 = time.time()
        synced = got.get(i)
        lip_used = bool(synced and _dur(synced) > 0.1)
        lip_mp4 = shot_dir / "_dc_lip.mp4"
        if lip_used:
            # 补足/裁切到目标时长
            sd = _dur(synced)
            cmd = [FFMPEG, "-y", "-loglevel", "error", "-i", str(synced)]
            if sd < dur - 0.02:
                cmd += ["-vf", f"tpad=stop_mode=clone:stop_duration={dur - sd + 0.1:.3f},"
                               f"scale={CW}:{CH}:force_original_aspect_ratio=decrease,"
                               f"pad={CW}:{CH}:(ow-iw)/2:(oh-ih)/2,fps={FPS}"]
            else:
                cmd += ["-vf", f"scale={CW}:{CH}:force_original_aspect_ratio=decrease,"
                               f"pad={CW}:{CH}:(ow-iw)/2:(oh-ih)/2,fps={FPS}"]
            cmd += ["-t", f"{dur:.3f}", "-an", "-c:v", "libx264", "-preset", "veryfast",
                    "-crf", "16", "-pix_fmt", "yuv420p", str(lip_mp4)]
            subprocess.run(cmd, check=True)
            src_for_25d = lip_mp4
        else:
            _log(f"[warn] {sid}: LatentSync 未产出（多人/侧脸/模型失败），2.5D 兜底")
            skipped[sid] = "latentsync_failed"
            src_for_25d = trim_mp4

        _apply_25d(src_for_25d, out_mp4, dur, fps=FPS, push=(sid not in ("s04",)), w=CW, h=CH)
        n_frames = int(round(_dur(out_mp4) * FPS))
        shot["clip"] = f"shots/{sid}/clip_dc.mp4"
        shot["clip_dc"] = f"shots/{sid}/clip_dc.mp4"
        shot["clip_frames"] = n_frames
        shot["clip_fps"] = FPS
        shot["clip_engine"] = "dynamic_comic" + ("+latentsync" if lip_used else "+2.5d")
        shot["lip_used"] = lip_used
        meta = {
            "shot_id": sid, "mode": "dynamic_comic",
            "first": f"shots/{sid}/first.png",
            "audio": f"audio/{sid}.wav", "audio_dur": round(adur, 3),
            "duration": round(dur, 3), "frames": n_frames, "fps": FPS,
            "resolution": [CW, CH],
            "latentsync": {"used": lip_used, "steps": steps, "guidance": guidance,
                           "front_face": bool(fr), "offset_ms": 0 if lip_used else None},
            "motion": {"type": "2.5d_push_pull", "zoom": [1.0, 1.045], "sway_px": 4},
            "skipped": skipped.get(sid),
            "elapsed_s": round(time.time() - t0, 1),
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        (shot_dir / "dc_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        meta_all[sid] = meta
        _log(f"{sid}: clip_dc.mp4 ok {meta['elapsed_s']}s frames={n_frames} lip={lip_used}")
        for tmpf in (src_mp4, trim_mp4, wav, lip_mp4):
            try:
                tmpf.unlink()
            except Exception:
                pass

    shutil.rmtree(mwork, ignore_errors=True)
    (ep_dir / "dc_meta.json").write_text(json.dumps(meta_all, ensure_ascii=False, indent=2), encoding="utf-8")
    sb_path.write_text(json.dumps(sb, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta_all


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("storyboard", help="<ep>/storyboard.json")
    ap.add_argument("--only", default="")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--steps", type=int, default=20)
    ap.add_argument("--guidance", type=float, default=1.5)
    a = ap.parse_args()
    run(a.storyboard, only=a.only, force=a.force, steps=a.steps, guidance=a.guidance)


if __name__ == "__main__":
    main()
