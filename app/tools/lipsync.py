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

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "public"
MUSE = Path(__import__("paths").MUSE_APP)
MUSE_PY = Path(__import__("paths").MUSE_PY)
FFMPEG = str(__import__("paths").FFMPEG)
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
    """用 ffprobe 拿时长（秒）。"""
    fp = str(Path(ffmpeg()).with_name("ffprobe.exe"))
    if not Path(fp).exists():
        fp = "ffprobe"
    out = subprocess.check_output(
        [fp, "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nk=1:nw=1", str(path)], text=True)
    return float(out.strip())


def wav_dur(path):
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()


def kill_comfy():
    """MuseTalk 要独占显存，先杀 ComfyUI（复用 short_drama 的做法）。"""
    try:
        ps = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_Process | Where-Object {$_.CommandLine -match 'main.py --listen'} | "
             "ForEach-Object { $_.ProcessId }"], text=True)
        pids = [x.strip() for x in ps.splitlines() if x.strip().isdigit()]
        for pid in pids:
            subprocess.run(["taskkill", "/PID", pid, "/T", "/F"], stdout=DEVNULL, stderr=DEVNULL)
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
    work = Path(tempfile.mkdtemp(prefix="mt_")) / f"{tag}_{time.strftime('%H%M%S')}"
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
    work = Path(tempfile.mkdtemp(prefix="mt_"))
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config", help="projects/xxx/video.json")
    ap.add_argument("--only", default="", help="逗号分隔场号，只同步这些")
    ap.add_argument("--force", action="store_true", help="已同步过也重做")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--tail", type=float, default=TAIL, help="台词后多留秒数")
    args = ap.parse_args()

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

    check_models()
    kill_comfy()

    work = WORK / ep_dir.name
    ok = 0
    for i, sc, clip, audio in jobs:
        adur = wav_dur(audio)
        dur = adur + args.tail
        d = work / f"{i:02d}"
        d.mkdir(parents=True, exist_ok=True)
        try:
            trim = d / "trim.mp4"
            trim_clip(clip, trim, dur, 30)
            # 音频也拷到 ASCII 目录：MuseTalk 用 shell 拼 ffmpeg 命令，中文路径容易出问题
            wav = d / "audio.wav"
            shutil.copy2(audio, wav)
            log(f"{i:02d} 裁剪完成 {probe_dur(trim):.2f}s，开始同步 ...")
            synced = run_musetalk(trim, wav, d, "sync.mp4")
            # MuseTalk 输出自带音轨；成片里音频由 make_video 统一铺，这里剥掉
            final = d / "final.mp4"
            subprocess.run([ffmpeg(), "-y", "-v", "error", "-i", str(synced),
                            "-an", "-c:v", "libx264", "-preset", "veryfast",
                            "-crf", "16", "-pix_fmt", "yuv420p", str(final)], check=True)
            shutil.copy2(final, clip)
            n = int(round(probe_dur(clip) * 30))
            sc["clipFrames"] = n
            sc["clipFps"] = 30
            sc["lipSynced"] = True
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            log(f"{i:02d} OK → {clip.name} ({n} 帧 @30fps)")
            ok += 1
            shutil.rmtree(d, ignore_errors=True)
        except Exception as e:
            log(f"{i:02d} 失败: {e}")

    log(f"完成 {ok}/{len(jobs)} 镜")
    if ok < len(jobs):
        sys.exit(1)


if __name__ == "__main__":
    main()
