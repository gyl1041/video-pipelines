#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
口型同步：把 i2v 片段 + 该镜台词送去 MuseTalk 重绘嘴型，再覆盖回 clip。

为什么不整段丢给 MuseTalk：
  i2v 片段固定 81 帧 / 16fps ≈ 5.06s，而每镜台词只有 2.4~4.9s。
  片段比台词长 → MuseTalk 的音视频对不齐（帧数和音频特征数不匹配）。
  所以先按「台词长度 + 尾巴」把片段裁齐，再同步，最后回写 clipFrames/clipFps。

用法:
  py tools\\lipsync.py projects\\shortdrama\\<名>\\ep\\video.json
  py tools\\lipsync.py <video.json> --only 2,3,4 --force
  py tools\\lipsync.py <video.json> --dry-run          # 只打印计划

依赖：D:\\MuseTalk（models/ 下要有 musetalkV15/ sd-vae/ whisper/ dwpose/ face-parse-bisent/）
MuseTalk 与 ComfyUI 抢 8G 显存，本脚本跑前会杀掉 ComfyUI。
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
PUBLIC = ROOT / "public"
MUSE = Path(os.environ.get("MUSE_ROOT", "/opt/MuseTalk/app"))
ASCII_WORK = Path(os.environ.get("AV_SCRATCH", "/tmp/mtwork")) / "mtwork"
MUSE_PY = Path(os.environ.get("MUSE_PY", "/opt/MuseTalk/venv/bin/python"))
# LatentSync 1.5（扩散口型，2026-12-13 接入）—— 256 人脸，8G 可跑
LAT_ROOT = Path(os.environ.get("LAT_ROOT", "/opt/LatentSync"))
LAT_PY = Path(os.environ.get("LAT_PY") or (LAT_ROOT / ".venv/bin/python"))
LAT_WORK = Path(os.environ.get("LAT_WORK", "/tmp/ls_work"))
LAT_FPS = 25   # LatentSync 内部 read_video 固定重采样到 25fps
FFMPEG = os.environ.get("FFMPEG") or "ffmpeg"
DEVNULL = subprocess.DEVNULL
# MuseTalk 内部用 cv2.imread 读帧，中文路径会直接返回 None。
# 所以中间文件一律放到纯 ASCII 的临时目录，最后再拷回项目目录。
WORK = Path(tempfile.gettempdir()) / "autovideo_lipsync"

TAIL = 0.25        # 台词结束后多留一点画面，避免嘴一停就切
BATCH = 4          # 8G 显存：MuseTalk 默认 8 会 OOM


def log(m):
    print(f"[lipsync {time.strftime('%H:%M:%S')}] {m}", flush=True)


def ffmpeg():
    if Path(FFMPEG).exists():
        return FFMPEG
    exe = shutil.which("ffmpeg")
    if not exe:
        raise SystemExit("[err] 找不到 ffmpeg，请检查 E:\\ComfyUI\\ComfyUI\\ffmpeg-win\\bin")
    return exe


def probe_dur(path):
    """用 ffprobe 拿时长（秒）；文件不存在/为空时返回 0，避免重试分支炸掉。"""
    p = Path(path) if path else None
    if p is None or not p.exists() or p.stat().st_size <= 0:
        return 0.0
    fp = str(Path(ffmpeg()).with_name("ffprobe.exe"))
    if not Path(fp).exists():
        fp = "ffprobe"
    out = subprocess.check_output(
        [fp, "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nk=1:nw=1", str(p)], text=True)
    return float(out.strip())


# LatentSync 以 16 帧为一个推理窗口（25fps → 0.64s），
# 输出帧数 = floor(min(视频帧, whisper 特征帧) / 16) * 16，
# 所以尾段最多会被吃掉一个窗口。这是引擎的固有量化，不是抖动，重试也没用；
# 只有丢超过一个窗口才当成异常。
LS_WINDOW = 16


def is_short(path, adur, engine):
    if not path or probe_dur(path) <= 0:
        return True
    d = probe_dur(path)
    if engine == "latentsync":
        return d + LS_WINDOW / float(LAT_FPS) < adur
    return d < adur * 0.88


def wav_dur(path):
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()


def kill_comfy():
    """MuseTalk/LatentSync 要独占显存，先杀 ComfyUI（复用 short_drama 的做法）。"""
    try:
        if sys.platform == "win32":
            ps = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command",
                 "Get-CimInstance Win32_Process | Where-Object {$_.CommandLine -match 'main.py --listen'} | "
                 "ForEach-Object { $_.ProcessId }"], text=True)
            pids = [x.strip() for x in ps.splitlines() if x.strip().isdigit()]
            for pid in pids:
                subprocess.run(["taskkill", "/PID", pid, "/T", "/F"], stdout=DEVNULL, stderr=DEVNULL)
        else:
            out = subprocess.run(["pgrep", "-f", r"ComfyUI/main\.py|main\.py --listen"],
                                 capture_output=True, text=True).stdout
            pids = [x for x in out.split() if x.strip().isdigit()]
            for pid in pids:
                try:
                    os.kill(int(pid), 9)
                except Exception:
                    pass
        if pids:
            log(f"已关闭 ComfyUI PID: {', '.join(pids)}")
        time.sleep(2)
    except Exception as e:
        log(f"kill_comfy 异常(忽略): {e}")


def check_models():
    need = {
        "musetalkV15/unet.pth": "MuseTalk v1.5 unet",
        "musetalkV15/musetalk.json": "MuseTalk v1.5 config",
        "sd-vae/diffusion_pytorch_model.bin": "sd-vae-ft-mse",
        "whisper/pytorch_model.bin": "whisper-tiny",
        "dwpose/dw-ll_ucoco_384.pth": "DWPose",
    }
    miss = [f"{k} ({v})" for k, v in need.items() if not (MUSE / "models" / k).exists()]
    if miss:
        raise SystemExit("[err] MuseTalk 权重不全:\n  " + "\n  ".join(miss)
                         + "\n  先跑 D:\\MuseTalk\\dl_weights.bat")


def trim_clip(src, dst, dur, fps):
    """把片段裁/补到 dur 秒：短了用末帧停住补，长了直接截。"""
    src_dur = probe_dur(src)
    args = [ffmpeg(), "-y", "-v", "error", "-i", str(src)]
    if src_dur < dur:
        # 末帧停住补足（不能让 MuseTalk 拿短片段配长音频）
        args += ["-vf", f"tpad=stop_mode=clone:stop_duration={dur - src_dur + 0.1:.3f},fps={fps}"]
    else:
        args += ["-vf", f"fps={fps}", "-t", f"{dur:.3f}"]
    args += ["-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
             "-pix_fmt", "yuv420p", str(dst)]
    subprocess.run(args, check=True)


def run_musetalk_batch(items, tag="batch"):
    """一次进程处理多镜头：MuseTalk 模型只加载一次（省 ~20s/镜）。
    items = [(idx, trim_video, audio)]（路径可以是中文，内部会拷到英文目录）
    返回 {idx: 同步后的 mp4 路径}（在英文临时目录里，调用方用完自行拷走/清理）。
    """
    work = ASCII_WORK / f"{tag}_{time.strftime('%H%M%S')}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    lines, mapping = [], {}
    for idx, video, audio in items:
        v = work / f"in_{idx:02d}.mp4"
        a = work / f"in_{idx:02d}.wav"
        shutil.copy2(video, v)
        shutil.copy2(audio, a)
        lines.append(
            f"task_{idx:02d}:\n"
            f" video_path: \"{v.as_posix()}\"\n"
            f" audio_path: \"{a.as_posix()}\"\n"
            f" result_name: \"s{idx:02d}.mp4\"\n")
        mapping[idx] = work / "res" / "v15" / f"s{idx:02d}.mp4"
    cfg = work / "task.yaml"
    cfg.write_text("".join(lines), encoding="utf-8")
    cmd = [
        str(MUSE_PY), "-m", "scripts.inference",
        "--inference_config", str(cfg),
        "--result_dir", str(work / "res"),
        "--version", "v15",
        "--unet_model_path", "./models/musetalkV15/unet.pth",
        "--unet_config", "./models/musetalkV15/musetalk.json",
        "--whisper_dir", "./models/whisper",
        "--vae_type", "sd-vae",
        "--fps", "30",
        "--batch_size", str(BATCH),
        "--use_float16",
    ]
    log(f"  MuseTalk 批量 {len(items)} 镜（一次加载）: {', '.join(f'{i:02d}' for i, *_ in items)}")
    r = subprocess.run(cmd, cwd=str(MUSE), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    (work / "musetalk.log").write_text(
        f"rc={r.returncode}\n--- stdout ---\n{r.stdout}\n--- stderr ---\n{r.stderr}",
        encoding="utf-8")
    got = {i: p for i, p in mapping.items() if p.exists()}
    missing = [i for i in mapping if i not in got]
    if missing:
        log(f"  批量未产出: {', '.join(f'{i:02d}' for i in missing)}（详见 musetalk.log）")
    return got, work


def run_musetalk(video, audio, outdir, name):
    """调 MuseTalk 官方 CLI，输出 outdir/v15/<name>。

    ⚠️ 坑（2026-12-11 定位）：MuseTalk 内部用 os.system 拼 ffmpeg 命令，
    输入/输出路径含中文或空格时 ffmpeg 静默失败 → 脚本打印 "Results saved" 并 rc=0，
    但没有任何文件。因此这里一律在**纯英文临时目录**里跑，结束后拷回。
    """
    outdir.mkdir(parents=True, exist_ok=True)
    work = ASCII_WORK / f"{outdir.parent.name}_{outdir.name}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    v = work / "in.mp4"
    a = work / "in.wav"
    shutil.copy2(video, v)
    shutil.copy2(audio, a)
    cfg = work / "task.yaml"
    cfg.write_text(
        "task_0:\n"
        f" video_path: \"{v.as_posix()}\"\n"
        f" audio_path: \"{a.as_posix()}\"\n",
        encoding="utf-8")
    res = work / "res"
    cmd = [
        str(MUSE_PY), "-m", "scripts.inference",
        "--inference_config", str(cfg),
        "--result_dir", str(res),
        "--version", "v15",
        "--unet_model_path", "./models/musetalkV15/unet.pth",
        "--unet_config", "./models/musetalkV15/musetalk.json",
        "--whisper_dir", "./models/whisper",
        "--vae_type", "sd-vae",
        "--fps", "30",
        "--batch_size", str(BATCH),
        "--use_float16",
        "--output_vid_name", name,
    ]
    log("  MuseTalk: " + " ".join(cmd[-8:]))
    r = subprocess.run(cmd, cwd=str(MUSE), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    outp = res / "v15" / name
    if not outp.exists():
        tail = "\n".join((r.stdout or "").splitlines()[-20:]
                         + (r.stderr or "").splitlines()[-20:])
        try:
            (outdir / "musetalk.log").write_text(
                f"rc={r.returncode}\n--- stdout ---\n{r.stdout}\n--- stderr ---\n{r.stderr}",
                encoding="utf-8")
        except Exception:
            pass
        shutil.rmtree(work, ignore_errors=True)
        raise RuntimeError(f"MuseTalk 没产出 {outp} rc={r.returncode}\n{tail}")
    dst = outdir / "v15" / name
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(outp, dst)
    shutil.rmtree(work, ignore_errors=True)
    return dst


def check_latentsync():
    need = {
        "checkpoints/latentsync_unet.pt": "LatentSync 1.5 unet",
        "checkpoints/whisper/tiny.pt": "whisper-tiny",
        "configs/unet/stage2.yaml": "1.5 config",
    }
    miss = [f"{k} ({v})" for k, v in need.items() if not (LAT_ROOT / k).exists()]
    if not LAT_PY.exists():
        miss.append(f"{LAT_PY} (venv)")
    if miss:
        raise SystemExit("[err] LatentSync 不完整:\n  " + "\n  ".join(miss))


def run_latentsync_batch(items, tag="ls", steps=20, guidance=1.5, no_deepcache=False):
    """一次进程处理多镜头（模型只加载一次）。
    items = [(idx, trim_video, audio)]，返回 ({idx: out.mp4 路径}, work_dir)。
    与 MuseTalk 同样走纯 ASCII 工作目录（LatentSync 内部 shell=True 拼 ffmpeg，中文路径会炸）。
    """
    work = LAT_WORK / f"{tag}_{time.strftime('%H%M%S')}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    manifest, mapping = [], {}
    for idx, video, audio in items:
        v = work / f"in_{idx:02d}.mp4"
        a = work / f"in_{idx:02d}.wav"
        shutil.copy2(video, v)
        shutil.copy2(audio, a)
        out = work / f"res_{idx:02d}.mp4"
        manifest.append({
            "video": v.as_posix(),
            "audio": a.as_posix(),
            "out": out.as_posix(),
            "temp_dir": (work / f"t{idx:02d}").as_posix(),
        })
        mapping[idx] = out
    mf = work / "manifest.json"
    mf.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    env = os.environ.copy()
    env["PATH"] = r"E:\ffmpeg-5.1.2-essentials_build\bin;" + env.get("PATH", "")
    env["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
    cmd = [str(LAT_PY), str(LAT_ROOT / "batch_infer.py"), str(mf),
           "--steps", str(steps), "--guidance", str(guidance), "--fps", str(LAT_FPS)]
    if no_deepcache:
        cmd.append("--no-deepcache")
    log(f"  LatentSync 批量 {len(items)} 镜（一次加载）: {', '.join(f'{i:02d}' for i, *_ in items)}")
    r = subprocess.run(cmd, cwd=str(LAT_ROOT), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env)
    (work / "latentsync.log").write_text(
        f"rc={r.returncode}\n--- stdout ---\n{r.stdout}\n--- stderr ---\n{r.stderr}",
        encoding="utf-8")
    got = {i: p for i, p in mapping.items() if p.exists() and p.stat().st_size > 10000}
    missing = [i for i in mapping if i not in got]
    if missing:
        log(f"  批量未产出: {', '.join(f'{i:02d}' for i in missing)}（详见 latentsync.log）")
    return got, work



DRAMA_LIPSYNC_SIZES = {"中近", "近", "特"}


def run_drama(storyboard_path, only="", force=False, steps=20, guidance=1.5):
    """T9 drama_anime：只处理 shot_size ∈ [中近,近,特] 且正面脸的台词镜；记录跳过原因。"""
    import asset_bible as ab
    import drama_metrics as dm
    sb_path = Path(storyboard_path).resolve()
    ep_dir = sb_path.parent
    sb, shots = ab.load_storyboard(sb_path)
    tl = {}
    tlp = ep_dir / "audio" / "timeline.json"
    if tlp.is_file():
        tl = json.loads(tlp.read_text(encoding="utf-8"))
    entries_by_shot = {}
    for e in tl.get("entries") or []:
        entries_by_shot.setdefault(str(e.get("shot")), []).append(e)
    only_set = {x.strip() for x in (only or "").split(",") if x.strip()}
    work = ep_dir / "_tmp" / "lipsync_drama"
    work.mkdir(parents=True, exist_ok=True)
    qc = {"shots": {}, "engine": "latentsync_1.6_512", "config": str(os.environ.get("LAT_CONFIG", ""))}
    jobs = []
    for idx, shot in enumerate(shots):
        sid = str(shot.get("id") or f"s{idx+1:02d}")
        if only_set and sid not in only_set:
            continue
        mode = str(shot.get("mode") or "i2v")
        size = str(shot.get("shot_size") or "")
        ents = entries_by_shot.get(sid) or shot.get("dialogue") or []
        speakers = [str((e.get("speaker") or "")) for e in ents]
        has_spoken = any(t.strip() for t in [str(e.get("text") or "") for e in ents])
        rec = {"shot_size": size, "mode": mode, "processed": False}
        if mode == "dynamic_comic":
            rec["skip_reason"] = "dynamic_comic (由 dynamic_comic.py 处理)"
            qc["shots"][sid] = rec
            continue
        if not has_spoken:
            rec["skip_reason"] = "无台词"
            qc["shots"][sid] = rec
            continue
        if any(sp in ("旁白", "narrator", "narrator", "画外音", "内心", "内心独白", "narration") for sp in speakers):
            rec["skip_reason"] = "旁白"
            qc["shots"][sid] = rec
            continue
        if size not in DRAMA_LIPSYNC_SIZES:
            rec["skip_reason"] = f"shot_size={size} 不在[中近,近,特]"
            qc["shots"][sid] = rec
            continue
        shot_dir = ep_dir / "shots" / sid
        clip_rel = shot.get("clip") or f"shots/{sid}/clip_c1.mp4"
        clip_p = ep_dir / clip_rel
        if not clip_p.is_file():
            for alt in (f"shots/{sid}/clip_c1.mp4", f"shots/{sid}/clip_dc.mp4"):
                if (ep_dir / alt).is_file():
                    clip_p = ep_dir / alt; break
        if not clip_p.is_file():
            rec["skip_reason"] = "缺片段"
            qc["shots"][sid] = rec
            continue
        first_png = shot_dir / "first.png"
        faces = dm.face_embeds(str(first_png)) if first_png.is_file() else []
        fr = next((f for f in faces if f.get("frontal")), None)
        if not fr:
            rec["skip_reason"] = "未检出正面人脸"
            rec["faces"] = len(faces)
            qc["shots"][sid] = rec
            continue
        out_p = shot_dir / "clip_lip.mp4"
        if out_p.is_file() and not force:
            rec.update({"processed": True, "skip_reason": None, "output": str(out_p.relative_to(ep_dir)),
                        "offset_ms": 0})
            qc["shots"][sid] = rec
            shot["clip_lip"] = f"shots/{sid}/clip_lip.mp4"
            continue
        audio = ep_dir / "audio" / f"{sid}.wav"
        if not audio.is_file():
            rec["skip_reason"] = "缺音频"
            qc["shots"][sid] = rec
            continue
        adur = wav_dur(audio)
        trim = shot_dir / "_lip_trim.mp4"
        trim_clip(clip_p, trim, adur + TAIL, LAT_FPS)
        wav = shot_dir / "_lip_audio.wav"
        shutil.copy2(audio, wav)
        jobs.append((sid, shot, shot_dir, trim, wav, adur, out_p, rec))

    if jobs:
        check_latentsync()
        kill_comfy()
        got, mwork = run_latentsync_batch(
            [(i, it[3], it[4]) for i, it in enumerate(jobs)],
            tag="drama", steps=steps, guidance=guidance)
        for i, (sid, shot, shot_dir, trim, wav, adur, out_p, rec) in enumerate(jobs):
            synced = got.get(i)
            if not synced:
                rec["skip_reason"] = "latentsync 未产出（多为侧脸/遮挡）"
                qc["shots"][sid] = rec
                _log(f"{sid}: 跳过（LatentSync 未产出）")
                continue
            target = adur + TAIL
            cmd = [ffmpeg(), "-y", "-v", "error", "-i", str(synced)]
            sd = probe_dur(synced)
            if sd < target - 0.02:
                cmd += ["-vf", (f"tpad=stop_mode=clone:stop_duration={target - sd + 0.1:.3f},"
                                f"trim=duration={target:.3f},setpts=PTS-STARTPTS")]
            cmd += ["-t", f"{target:.3f}", "-an", "-c:v", "libx264", "-preset", "veryfast",
                    "-crf", "16", "-pix_fmt", "yuv420p", str(out_p)]
            subprocess.run(cmd, check=True)
            shot["clip_lip"] = f"shots/{sid}/clip_lip.mp4"
            shot["lip_offset_ms"] = 0
            rec.update({"processed": True, "skip_reason": None,
                        "output": str(out_p.relative_to(ep_dir)),
                        "duration": round(probe_dur(out_p), 3),
                        "offset_ms": 0, "engine": "latentsync_1.6_512"})
            qc["shots"][sid] = rec
            _log(f"{sid}: OK -> clip_lip.mp4 ({probe_dur(out_p):.2f}s)")
            for f in (trim, wav):
                try:
                    f.unlink()
                except Exception:
                    pass
        try:
            mlog = mwork / "latentsync.log"
            if mlog.is_file():
                shutil.copy2(mlog, work / "latentsync.log")
        except Exception:
            pass
        shutil.rmtree(mwork, ignore_errors=True)
    # 未进入 jobs 的已记录镜头保留
    for sid, rec in list(qc["shots"].items()):
        if rec.get("processed") is None:
            rec["processed"] = False
    (ep_dir / "lipsync_qc.json").write_text(json.dumps(qc, ensure_ascii=False, indent=2), encoding="utf-8")
    sb_path.write_text(json.dumps(sb, ensure_ascii=False, indent=2), encoding="utf-8")
    _log(f"drama_anime 完成，记录 {len(qc['shots'])} 镜")
    return qc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["legacy", "drama_anime"], default="legacy")
    ap.add_argument("config", help="projects/xxx/video.json")
    ap.add_argument("--only", default="", help="逗号分隔场号，只同步这些")
    ap.add_argument("--force", action="store_true", help="已同步过也重做")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--tail", type=float, default=TAIL, help="台词后多留秒数")
    ap.add_argument("--engine", choices=["musetalk", "latentsync"], default="musetalk",
                    help="口型引擎：musetalk（默认，30fps 贴图）/ latentsync（扩散 25fps，8G 可用）")
    ap.add_argument("--steps", type=int, default=20, help="LatentSync 推理步数")
    ap.add_argument("--guidance", type=float, default=1.5, help="LatentSync guidance_scale")
    ap.add_argument("--no-deepcache", action="store_true", help="LatentSync 关 DeepCache（更慢更稳）")
    args = ap.parse_args()
    fps = LAT_FPS if args.engine == "latentsync" else 30
    if args.mode == "drama_anime":
        run_drama(args.config, only=args.only, force=args.force, steps=args.steps, guidance=args.guidance)
        return

    cfg_path = Path(args.config).resolve()
    ep_dir = cfg_path.parent
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    only = {int(x) for x in args.only.split(",") if x.strip().isdigit()}

    jobs = []
    for i, sc in enumerate(cfg.get("scenes", []), 1):
        if only and i not in only:
            continue
        if sc.get("lip") is False:
            log(f"{i:02d} lip=false 空镜，跳过")
            continue
        if not sc.get("clip"):
            log(f"{i:02d} 没有 clip，跳过（先跑 i2v）")
            continue
        if sc.get("lipSynced") and not args.force:
            log(f"{i:02d} 已同步过，跳过（--force 重做）")
            continue
        if sc.get("lipFailed") and not args.force:
            log(f"{i:02d} 上次未检测到人脸，跳过（--force 重试）")
            continue
        audio = ep_dir / "out" / "audio" / f"cue-{i:02d}.wav"
        if not audio.exists():
            log(f"{i:02d} 缺音频 {audio.name}，跳过")
            continue
        jobs.append((i, sc, PUBLIC / sc["clip"], audio))

    if not jobs:
        log("没有需要同步的镜头")
        return
    log(f"待同步 {len(jobs)} 镜: {', '.join(f'{i:02d}' for i, *_ in jobs)}")

    for i, sc, clip, audio in jobs:
        adur = wav_dur(audio)
        plan = f"{i:02d} {audio.name} {adur:.2f}s → {clip.name} ({probe_dur(clip):.2f}s)"
        log(plan)
    if args.dry_run:
        return

    if args.engine == "latentsync":
        check_latentsync()
    else:
        check_models()
    kill_comfy()

    work = ep_dir / "_tmp" / "lipsync"
    ok = 0

    # ---- 阶段一：所有镜头先裁片、备音频（批量跑前先把素材准备好）----
    staged = []
    for i, sc, clip, audio in jobs:
        adur = wav_dur(audio)
        d = work / f"{i:02d}"
        d.mkdir(parents=True, exist_ok=True)
        try:
            trim = d / "trim.mp4"
            trim_clip(clip, trim, adur + args.tail, fps)
            wav = d / "audio.wav"
            shutil.copy2(audio, wav)
            staged.append((i, sc, clip, d, trim, wav))
            log(f"{i:02d} 裁剪完成 {probe_dur(trim):.2f}s")
        except Exception as e:
            log(f"{i:02d} 裁剪失败: {e}")

    if not staged:
        log("没有可同步的镜头")
        sys.exit(1)

    # ---- 阶段二：一次进程处理全部镜头（模型只加载一次）----
    if args.engine == "latentsync":
        got, mwork = run_latentsync_batch(
            [(i, trim, wav) for i, _sc, _c, _d, trim, wav in staged],
            tag="ls", steps=args.steps, guidance=args.guidance,
            no_deepcache=args.no_deepcache)
    else:
        got, mwork = run_musetalk_batch([(i, trim, wav) for i, _sc, _c, _d, trim, wav in staged])

    # ---- 阶段三：合并音频、回写 clip ----
    for i, sc, clip, d, trim, wav in staged:
        synced = got.get(i)
        adur = wav_dur(wav)

        # 完全没产出：最常见是这一镜没检测到人脸（LatentSync 直接抛错）。
        # 不再无脑重试 3 次（同样的输入只会同样失败，白烧 GPU），记下来跳过。
        if not synced:
            log(f"{i:02d} 跳过: {args.engine} 未产出（多为未检测到人脸），保留原片段")
            sc["lipFailed"] = args.engine
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            continue

        # MuseTalk 输出帧数偶发抖动（实测 60/79/81/110），偏离台词长度才重试。
        # LatentSync 的尾部 ≤16 帧量化损失已在 is_short 里豁免。
        tries = 0
        while is_short(synced, adur, args.engine) and tries < 3:
            tries += 1
            log(f"{i:02d} 帧数不足(当前 {probe_dur(synced):.2f}s < 台词 {adur:.2f}s)，"
                f"重试 {args.engine} {tries}/3")
            if args.engine == "latentsync":
                g2, w2 = run_latentsync_batch([(i, trim, wav)], tag=f"lsretry{i}_{tries}",
                                              steps=args.steps, guidance=args.guidance,
                                              no_deepcache=args.no_deepcache)
            else:
                g2, w2 = run_musetalk_batch([(i, trim, wav)], tag=f"retry{i}_{tries}")
            # 先把重试产物拷到稳定路径，再删工作目录（否则 probe_dur 读到已删除文件）
            cand = g2.get(i)
            stable = None
            if cand and probe_dur(cand) > 0:
                stable = d / f"retry{tries}.mp4"
                shutil.copy2(cand, stable)
            shutil.rmtree(w2, ignore_errors=True)
            if stable:
                synced = stable

        if is_short(synced, adur, args.engine):
            log(f"{i:02d} 失败: {args.engine} 产出仍不足（{probe_dur(synced):.2f}s / 台词 {adur:.2f}s）")
            continue
        try:
            # LatentSync 会吃掉尾段不足一个窗口的部分：补最后一帧到「台词+尾巴」，
            # 保证 Remotion 拿到完整时长，不会在台词中途卡住。
            target = adur + args.tail
            sd = probe_dur(synced)
            final = d / "final.mp4"
            cmd = [ffmpeg(), "-y", "-v", "error", "-i", str(synced)]
            if sd < target - 0.02:
                cmd += ["-vf", (f"tpad=stop_mode=clone:stop_duration={target - sd + 0.1:.3f},"
                                f"trim=duration={target:.3f},setpts=PTS-STARTPTS")]
            cmd += ["-t", f"{target:.3f}", "-an", "-c:v", "libx264",
                    "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p", str(final)]
            subprocess.run(cmd, check=True)
            shutil.copy2(final, clip)
            n = int(round(probe_dur(clip) * fps))
            sc["clipFrames"] = n
            sc["clipFps"] = fps
            sc["lipSynced"] = True
            sc.pop("lipFailed", None)
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            got_note = f"（重试{tries}次）" if tries else ""
            log(f"{i:02d} OK -> {clip.name} ({n} 帧 @{fps}fps){got_note}")
            ok += 1
            shutil.rmtree(d, ignore_errors=True)
        except Exception as e:
            log(f"{i:02d} 合并失败: {e}")

    # 保留日志用于诊断（rmtree 前先拷出来）
    try:
        for lname in ("musetalk.log", "latentsync.log"):
            mlog = mwork / lname
            if mlog.exists():
                dst_dir = ep_dir / "_tmp" / "lipsync"
                dst_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(mlog, dst_dir / lname)
    except Exception:
        pass
    shutil.rmtree(mwork, ignore_errors=True)
    log(f"完成 {ok}/{len(jobs)} 镜")
    # 个别镜头检测不到人脸属正常：只要不是全军覆没，就让后面的
    # face/upscale/render 继续跑（原片段仍在，只是没有口型重绘）。
    if ok == 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
