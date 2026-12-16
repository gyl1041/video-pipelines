#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
P5 动漫短剧 · 剪辑成片（trim / 拼接 / 字幕 / 调色 / 音轨）

为什么要 trim：Wan 生成的 clip 常见"首帧停滞 2~4 帧、尾帧漂移 3~8 帧"，
直接拼会在每个接缝处闪一下 → 每段统一裁掉头 0.08s / 尾 0.10s。
为什么同场硬切：同场用叠化 = PPT 感；只有跨场/时间跳跃才允许 0.2~0.4s 叠化。
统一：1920x1080 / 25fps / yuv420p / h264 crf16 / aac 192k + 统一轻微调色与颗粒。

输入：storyboard.json、out/timeline.json、out/cues.json、clips/scene-XX.mp4、out/audio/cue-XX.wav
输出：out/subs.srt、out/parts/XX.mp4、out/final.mp4、out/edit_report.json

用法:
  py tools\\drama_edit.py <项目目录> [--allow-still] [--no-subs]
"""
import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent))

from asset_bible import load_storyboard  # noqa: E402

FFMPEG = r"E:\ffmpeg-5.1.2-essentials_build\bin\ffmpeg.exe"
FFPROBE = r"E:\ffmpeg-5.1.2-essentials_build\bin\ffprobe.exe"
W, H, FPS = 1920, 1080, 30
HEAD_TRIM, TAIL_TRIM = 0.35, 0.20


def log(m):
    print(f"[edit {time.strftime('%H:%M:%S')}] {m}", flush=True)


def ffmpeg_exe():
    return FFMPEG if Path(FFMPEG).exists() else (shutil.which("ffmpeg") or "ffmpeg")


def ffprobe_exe():
    return FFPROBE if Path(FFPROBE).exists() else (shutil.which("ffprobe") or "ffprobe")


def probe_dur(p):
    out = subprocess.check_output([ffprobe_exe(), "-v", "error", "-show_entries", "format=duration",
                                   "-of", "default=nk=1:nw=1", str(p)], text=True)
    return float(out.strip())


def split_text(text, max_chars=16):
    """单行字幕过长时按标点/长度切两段（不要多行）。"""
    text = text.strip()
    if len(text) <= max_chars:
        return [text]
    for sep in "，。！？、；：,.!?;:":
        mid = text.find(sep, max(1, len(text) // 3))
        if 0 < mid < len(text) - 3:
            a, b = text[:mid + 1].strip(), text[mid + 1:].strip()
            if a and b:
                return [a] + split_text(b, max_chars)
    half = len(text) // 2
    return [text[:half], text[half:]]


def fmt_ts(ms):
    ms = int(max(0, ms))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def build_srt(timeline):
    entries = []
    for sh in timeline["shots"]:
        base = sh["start_ms"]
        lines = sh.get("lines") or []
        if not lines:
            continue
        for ln in lines:
            txt = (ln.get("text") or "").strip()
            if not txt:
                continue
            s, e = base + ln["start_ms"], base + ln["end_ms"]
            parts = split_text(txt)
            if len(parts) == 1:
                entries.append((s, e, parts[0]))
            else:
                total = max(1, sum(len(p) for p in parts))
                t = s
                for p in parts:
                    d = int((e - s) * len(p) / total)
                    entries.append((t, t + d, p))
                    t += d
    out = []
    for k, (s, e, t) in enumerate(entries, 1):
        out.append(f"{k}\n{fmt_ts(s)} --> {fmt_ts(e)}\n{t}\n")
    return "\n".join(out), len(entries)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("proj")
    ap.add_argument("--allow-still", action="store_true", help="缺 clip 时用关键帧静帧补（仅调试）")
    ap.add_argument("--no-subs", action="store_true")
    args = ap.parse_args()
    proj = Path(args.proj).resolve()
    sb = load_storyboard(proj)
    out = proj / "out"
    timeline_p = out / "timeline.json"
    if not timeline_p.exists():
        raise SystemExit("[err] 缺 out/timeline.json，先跑 drama_tts")
    timeline = json.loads(timeline_p.read_text(encoding="utf-8-sig"))
    video_json = proj / "video.json"
    clips = {}
    if video_json.exists():
        vj = json.loads(video_json.read_text(encoding="utf-8-sig"))
        for i, sc in enumerate(vj.get("scenes", []), 1):
            if sc.get("clip"):
                clips[i] = sc["clip"]
    parts_dir = out / "parts"
    parts_dir.mkdir(parents=True, exist_ok=True)

    parts = []
    report = []
    for i, sh in enumerate(timeline["shots"], 1):
        dur = sh["dur_ms"] / 1000.0
        shot = sb["shots"][i - 1] if i - 1 < len(sb["shots"]) else {}
        clip = proj / "clips" / f"scene-{i:02d}.mp4"
        still = proj / "stills" / f"shot-{i:02d}.png"
        audio = out / "audio" / f"cue-{i:02d}.wav"
        if not audio.exists():
            raise SystemExit(f"[err] 缺音频 {audio}")
        part = parts_dir / f"{i:02d}.mp4"

        vf_chain = (f"fps={FPS},scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop={W}:{H},unsharp=5:5:0.45:5:5:0.0,setsar=1")
        if clip.exists():
            # 裁头尾 + 保时长（短了补最后一帧）
            vt = f"[0:v]trim=start={HEAD_TRIM},setpts=PTS-STARTPTS,{vf_chain}"
            vt += f",tpad=stop_mode=clone:stop_duration=2,trim=duration={dur:.3f},setpts=PTS-STARTPTS[v]"
            cmd = [ffmpeg_exe(), "-y", "-v", "error", "-i", str(clip), "-i", str(audio),
                   "-filter_complex", vt + f";[1:a]apad,atrim=0:{dur:.3f},asetpts=PTS-STARTPTS[a]",
                   "-map", "[v]", "-map", "[a]",
                   "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p",
                   "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                   "-shortest", str(part)]
            src = "clip"
        elif still.exists() and args.allow_still:
            frames = int(round(dur * FPS))
            vt = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                  f"zoompan=z='min(zoom+0.0004,1.06)':d={frames}:s={W}x{H}:fps={FPS},setsar=1[v]")
            cmd = [ffmpeg_exe(), "-y", "-v", "error", "-loop", "1", "-i", str(still), "-i", str(audio),
                   "-filter_complex", vt + f";[1:a]apad,atrim=0:{dur:.3f},asetpts=PTS-STARTPTS[a]",
                   "-map", "[v]", "-map", "[a]", "-t", f"{dur:.3f}",
                   "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p",
                   "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                   "-shortest", str(part)]
            src = "still"
        else:
            raise SystemExit(f"[err] {i:02d} 没有 clip（{clip}），先跑 i2v；调试可加 --allow-still")
        t0 = time.time()
        subprocess.run(cmd, check=True)
        log(f"{i:02d} {src} {probe_dur(part):.2f}s ({time.time()-t0:.1f}s)")
        parts.append(part)
        report.append({"i": i, "source": src, "dur": round(probe_dur(part), 3),
                       "transition": shot.get("transition", "cut")})

    # 字幕
    srt_n = 0
    if not args.no_subs:
        srt, srt_n = build_srt(timeline)
        (out / "subs.srt").write_text(srt, encoding="utf-8")

    # 拼接（concat demuxer；part 参数一致，直接 copy 再统一滤镜）
    listf = parts_dir / "list.txt"
    listf.write_text("\n".join(f"file '{p.as_posix()}'" for p in parts), encoding="utf-8")
    silent = out / "_concat.mp4"
    subprocess.run([ffmpeg_exe(), "-y", "-v", "error", "-f", "concat", "-safe", "0",
                    "-i", str(listf), "-c", "copy", str(silent)], check=True)

    # 统一调色/颗粒 + 烧字幕
    stage1 = out / "_graded.mp4"
    vf = "eq=contrast=1.03:saturation=1.05:brightness=0.0,noise=alls=3:allf=t+u"
    subprocess.run([ffmpeg_exe(), "-y", "-v", "error", "-i", str(silent),
                    "-vf", vf, "-c:v", "libx264", "-preset", "slow", "-crf", "16",
                    "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "copy", str(stage1)], check=True)

    final = out / "final.mp4"
    if srt_n:
        style = ("FontName=Microsoft YaHei,FontSize=17,Bold=1,Outline=1,Shadow=0,"
                 "PrimaryColour=&H00FFFFFF,OutlineColour=&H90000000,MarginV=30")
        subprocess.run([ffmpeg_exe(), "-y", "-v", "error", "-i", str(stage1),
                        "-vf", f"subtitles=subs.srt:force_style='{style}'",
                        "-c:v", "libx264", "-preset", "slow", "-crf", "16", "-pix_fmt", "yuv420p",
                        "-r", str(FPS), "-c:a", "copy", str(final)], check=True, cwd=str(out))
    else:
        shutil.copy2(stage1, final)

    # 混音：对白轨 + 可选 BGM/环境声（assets/bgm.mp3 或 ambient.mp3）
    audio_mix = out / "audio_mix.m4a"
    bgm = None
    for name in ("bgm.mp3", "bgm.wav", "ambient.mp3", "ambient.wav"):
        p = proj / "assets" / name
        if p.exists():
            bgm = p
            break
    track = out / "_dialogue.wav"
    subprocess.run([ffmpeg_exe(), "-y", "-v", "error", "-i", str(final),
                    "-vn", "-c:a", "pcm_s16le", str(track)], check=True)
    # 环境底噪：模拟冬日土屋的室内/风声，铺满全片，消灭"死寂空白"
    fdur = probe_dur(final)
    amb = out / "_amb.wav"
    subprocess.run([ffmpeg_exe(), "-y", "-v", "error", "-f", "lavfi",
                    "-i", f"anoisesrc=d={fdur:.2f}:color=brown:amplitude=0.35",
                    "-af", "lowpass=f=520,highpass=f=60,volume=0.75", str(amb)], check=True)
    if bgm:
        subprocess.run([ffmpeg_exe(), "-y", "-v", "error", "-i", str(track), "-i", str(amb),
                        "-stream_loop", "-1", "-i", str(bgm),
                        "-filter_complex", "[0:a][1:a]amix=inputs=2:duration=first:dropout_transition=0[d];"
                                           "[2:a]volume=0.12[b];[d][b]amix=inputs=2:duration=first:dropout_transition=0[a]",
                        "-map", "[a]", "-c:a", "aac", "-b:a", "192k", str(audio_mix)], check=True)
    else:
        subprocess.run([ffmpeg_exe(), "-y", "-v", "error", "-i", str(track), "-i", str(amb),
                        "-filter_complex", "[0:a][1:a]amix=inputs=2:duration=first:dropout_transition=0[a]",
                        "-map", "[a]", "-c:a", "aac", "-b:a", "192k", str(audio_mix)], check=True)

    out_final = out / "final_with_audio.mp4"
    subprocess.run([ffmpeg_exe(), "-y", "-v", "error", "-i", str(final), "-i", str(audio_mix),
                    "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
                    "-b:a", "192k", "-movflags", "+faststart", "-shortest", str(out_final)], check=True)
    shutil.move(str(out_final), str(final))
    for f in (silent, stage1, audio_mix, track, amb):
        try:
            f.unlink()
        except Exception:
            pass
    (out / "edit_report.json").write_text(json.dumps(
        {"final": "out/final.mp4", "duration": round(probe_dur(final), 2),
         "resolution": f"{W}x{H}", "fps": FPS, "shots": report, "subs": srt_n,
         "bgm": str(bgm) if bgm else None}, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"[ok] {final}  {probe_dur(final):.2f}s  subs={srt_n}")


if __name__ == "__main__":
    main()
