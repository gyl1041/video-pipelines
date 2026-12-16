#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T10 剪辑 + P6 jimeng_pro 电影化剪辑。

旧 P4/P5（横屏 1920x1080/25fps）：trim 首尾 → conform → 硬切 concat → 对白 -12 LUFS
+ 环境床/配乐 ducking → 单行字幕 → out/final.mp4（行为保持不变）。

P6 `format/profile = jimeng_pro` 时额外启用：
  * 画布由 project/storyboard 决定（默认 9:16 1080x1920 @ 25fps，PlayRes 同步）；
  * 调色预设（默认 retro_film_dark：复古胶片暗调 + 暗金高光 + 黛青阴影 + 颗粒/暗角）；
  * 转场：cut/match_action 硬切；dissolve/fade 渐显；black/fade_black 渐黑；
    candle_flash 暖烛闪；flash 白闪；wind 冷风转场（无时间漂移，不破口型同步）；
  * 台词字幕底部居中（白字黑描边无底框），内心独白/画外音左侧小字；
  * 音频直接复用 pro_audio 的完整混音（对白 + 环境床 + BGM + 古风事件音，-14 LUFS）；
  * 分镜档案：out/archive/NN_<档案名>.mp4 + index.json。

用法: python tools/edit.py <storyboard.json> [--draft]
"""
import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import drama_comfy as dc  # noqa: E402  (load .env)
import asset_bible as ab  # noqa: E402
import pro_canvas as pc  # noqa: E402
import sfx_mix  # noqa: E402

FFMPEG = os.environ.get("FFMPEG") or "ffmpeg"
FFPROBE = os.environ.get("FFPROBE") or "ffprobe"
W, H, FPS = 1920, 1080, 25
TRIM_HEAD = int(os.environ.get("EDIT_TRIM_HEAD", "3"))
TRIM_TAIL = int(os.environ.get("EDIT_TRIM_TAIL", "5"))

PRO_FONT_CANDIDATES = (
    "LXGW WenKai", "LXGW WenKai TC", "AR PL UKai CN", "AR PL UMing CN",
    "Noto Serif CJK SC", "Source Han Serif SC", "Noto Sans CJK SC",
)


def _log(m):
    print(f"[edit {time.strftime('%H:%M:%S')}] {m}", flush=True)


def probe_dur(p):
    out = subprocess.run([FFPROBE, "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nk=1:nw=1", str(p)], capture_output=True, text=True).stdout.strip()
    return float(out) if out else 0.0


def probe_fps(p):
    out = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0",
                          "-show_entries", "stream=r_frame_rate", "-of", "default=nk=1:nw=1", str(p)],
                         capture_output=True, text=True).stdout.strip()
    try:
        if "/" in out:
            a, b = out.split("/")
            return float(a) / float(b or 1)
        return float(out)
    except Exception:
        return 25.0


def _run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg failed: " + " ".join(map(str, cmd))[:500] + "\n" + (r.stderr or "")[-800:])


def _transition_filters(tr, dur):
    tr = str(tr or "cut").strip()
    if tr in ("", "cut", "match_action"):
        return []
    if tr == "dissolve":
        return ["fade=t=in:st=0:d=0.35"]
    if tr == "fade":
        return ["fade=t=in:st=0:d=0.60"]
    if tr in ("black", "fade_black"):
        d = min(0.65, max(0.2, dur * 0.25))
        return [f"fade=t=out:st={max(0.0, dur - d):.3f}:d={d:.3f}"]
    if tr == "flash":
        return ["fade=t=in:st=0:d=0.16:color=0xFFFFFF"]
    if tr == "candle_flash":
        return ["fade=t=in:st=0:d=0.24:color=0xFFD9A0"]
    if tr == "wind":
        return ["fade=t=in:st=0:d=0.30:color=0xD6E4EE"]
    return []


def conform_shot(src, dst, target_dur, head_frames=TRIM_HEAD, tail_frames=TRIM_TAIL,
                 transaction=None, grade="", transition_filters=None, draft=False, pro=False):
    """trim 首尾帧，按目标时长 conform 到当前画布（W×H/FPS）。

    transition_filters / grade 只在传入时生效（pro 模式）；旧流程保持原滤镜链。
    """
    fps = probe_fps(src)
    dur = probe_dur(src)
    h = head_frames / max(fps, 1.0)
    t = tail_frames / max(fps, 1.0)
    core = max(0.2, dur - h - t)
    # 片段比目标短：轻微慢放（setpts 拉长），比冻结末帧自然；过长则直接裁切
    vf = []
    slowed = False
    if core < target_dur - 0.02:
        factor = min(1.6, target_dur / core)
        vf.append(f"setpts={factor:.4f}*PTS")
        eff = core * factor
        slowed = True
    else:
        eff = core
    # 帧率归一：24→25（或慢放后）用 minterpolate(blend) 补帧，避免 fps 滤镜每秒重复一帧的顿挫
    if slowed or abs(fps - FPS) > 0.01:
        vf.append(f"minterpolate=fps={FPS}:mi_mode=blend")
    else:
        vf.append(f"fps={FPS}")
    vf.append(f"scale={W}:{H}:force_original_aspect_ratio=decrease,"
              f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1")
    if eff < target_dur - 0.02:
        vf.append(f"tpad=stop_mode=clone:stop_duration={target_dur - eff + 0.1:.3f}")
    if grade:
        vf.append(grade)
    if transition_filters:
        vf.extend(transition_filters)
    cmd = [FFMPEG, "-y", "-loglevel", "error", "-ss", f"{h:.4f}", "-i", str(src),
           "-t", f"{core:.4f}", "-vf", ",".join(vf),
           "-t", f"{target_dur:.4f}", "-an", "-r", str(FPS),
           "-c:v", "libx264", "-preset", "veryfast" if draft else "fast",
           "-crf", "20" if draft else ("18" if pro else "14")]
    if pro and not draft:
        # 胶片颗粒很吃码率：给档案/中间片段设上限，保证 90s 竖屏成片体积可控
        cmd += ["-maxrate", "18M", "-bufsize", "36M"]
    cmd += ["-pix_fmt", "yuv420p", str(dst)]
    _run(cmd)
    return dst


def split_cue(text, max_chars=16):
    pieces = [x for x in re.split(r"(?<=[，。！？；：、,.!?;:])", str(text).strip()) if x]
    chunks, cur = [], ""
    for x in pieces:
        while len(x) > max_chars:
            if cur:
                chunks.append(cur); cur = ""
            chunks.append(x[:max_chars]); x = x[max_chars:]
        if len(cur) + len(x) <= max_chars:
            cur += x
        else:
            if cur:
                chunks.append(cur)
            cur = x
    if cur:
        chunks.append(cur)
    fixed = []
    for c in chunks:
        if fixed and c and c[0] in "，。！？；：、,.!?;:":
            fixed[-1] += c[0]; c = c[1:]
        if c:
            fixed.append(c)
    return fixed or [str(text)]


def _ass_time(t):
    cs = int(round(max(0.0, t) * 100))
    h = cs // 360000; cs %= 360000
    m = cs // 6000; cs %= 6000
    s = cs // 100; cs %= 100
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _fc_zh_families():
    try:
        out = subprocess.run(["fc-list", ":lang=zh", "family"], capture_output=True,
                             text=True, timeout=5).stdout
        fam = set()
        for line in out.splitlines():
            for part in line.split(","):
                p = part.strip()
                if p:
                    fam.add(p)
        return fam
    except Exception:
        return set()


def _pick_font(preferred="auto", pro=False):
    try:
        out = subprocess.run(["fc-match", "-f", "%{family}", ":lang=zh"],
                             capture_output=True, text=True, timeout=5).stdout.strip()
        fallback = out.split(",")[0] if out else "Noto Sans CJK SC"
    except Exception:
        fallback = "Noto Sans CJK SC"
    fams = None
    if preferred and str(preferred).lower() != "auto":
        fams = _fc_zh_families()
        if not fams or str(preferred) in fams:
            return str(preferred)
    if pro:
        if fams is None:
            fams = _fc_zh_families()
        for cand in PRO_FONT_CANDIDATES:
            if cand in fams:
                return cand
    return fallback


def write_drama_ass(timeline, ass_path, max_chars=16, canvas=None, sub_cfg=None, pro=False):
    canvas = canvas or {"width": 1920, "height": 1080}
    sub_cfg = sub_cfg or {}
    PW, PH = int(canvas.get("width", 1920)), int(canvas.get("height", 1080))
    font = _pick_font(sub_cfg.get("font", "auto"), pro=pro)
    events = []
    for e in timeline.get("entries") or []:
        txt = str(e.get("text") or "").strip()
        if not txt:
            continue
        chunks = split_cue(txt, max_chars)
        total = sum(len(x) for x in chunks) or 1
        t0 = float(e.get("start", 0)); t1 = float(e.get("end", t0 + 1))
        span = max(0.3, t1 - t0)
        style = "Inner" if (pro and pc.shot_is_inner(e)) else "Default"
        cur = t0
        for ch in chunks:
            d = span * len(ch) / total
            events.append(f"Dialogue: 0,{_ass_time(cur)},{_ass_time(cur + d)},{style},,0,0,0,,{ch}")
            cur += d

    if pro:
        ds = int(sub_cfg.get("dialogue_size", 42) or 42)
        isz = int(sub_cfg.get("inner_size", 26) or 26)
        dmv = int(sub_cfg.get("dialogue_margin_v", 150 if PH > PW else 108) or 0)
        dml = int(sub_cfg.get("dialogue_margin_l", 60) or 60)
        dmr = int(sub_cfg.get("dialogue_margin_r", 60) or 60)
        iml = int(sub_cfg.get("inner_margin_l", 36) or 36)
        outline = int(sub_cfg.get("outline", 3) or 3)
        bold = -1 if sub_cfg.get("bold", True) else 0
        # 台词：底部居中，白字黑描边无底框（BorderStyle=1）；内心独白：左侧中上小字
        d_style = (f"{font},{ds},&H00FFFFFF,&H000000FF,&H00000000,&H00000000,"
                   f"{bold},0,0,0,100,100,0,0,1,{outline},1,2,{dml},{dmr},{dmv},1")
        i_style = (f"{font},{isz},&H00F2F6FF,&H000000FF,&H00000000,&H00000000,"
                   f"0,0,0,0,100,100,0,0,1,{max(2, outline - 1)},1,4,{iml},{dml},0,1")
        styles = f"Style: Default,{d_style}\nStyle: Inner,{i_style}"
    else:
        style = (f"{font},40,&H00FFFFFF,&H000000FF,&H00000000,&H00000000,"
                 f"-1,0,0,0,100,100,0,0,1,3,1,2,10,10,76,1")
        styles = f"Style: Default,{style}"

    ass = (
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {PW}\nPlayResY: {PH}\n"
        "ScaledBorderAndShadow: yes\nWrapStyle: 2\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, "
        "Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"{styles}\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        + "\n".join(events) + "\n")
    ass_path.write_text(ass, encoding="utf-8")
    return ass_path


def _write_wav(path, samples, sr=16000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes(b"".join(int(max(-1, min(1, v)) * 32767).to_bytes(2, "little", signed=True)
                               for v in samples))


def build_bed(ep_dir, total_dur):
    """环境床（sfx_mix room）+ 简单配乐 pad（柔和和弦）→ out/bed.wav（旧流程）"""
    out = ep_dir / "out"
    out.mkdir(parents=True, exist_ok=True)
    amb = out / "_amb.wav"
    room = sfx_mix.synth("room", total_dur + 0.5)
    _write_wav(amb, room, sr=sfx_mix.SR)
    # 配乐：柔和 Dm - Bb - F - C pad（低音量）
    sr = 16000
    n = int(sr * total_dur)
    chords = [(146.83, 174.61, 220.0), (116.54, 146.83, 174.61),
              (174.61, 220.0, 261.63), (130.81, 164.81, 196.0)]
    seg = max(1, n // 4)
    music = [0.0] * n
    for i in range(n):
        ci = min(3, i // seg)
        t = i / sr
        local = (i % seg) / sr
        env = min(1.0, local / 1.2) * min(1.0, (seg / sr - local) / 1.2)
        v = sum(math.sin(2 * math.pi * f * t) for f in chords[ci]) / 3.0
        music[i] = 0.12 * env * v
    mus = out / "_music.wav"
    _write_wav(mus, music, sr=sr)
    bed = out / "bed.wav"
    _run([FFMPEG, "-y", "-loglevel", "error", "-i", str(amb), "-i", str(mus),
          "-filter_complex",
          f"[0:a]volume=-31dB[a];[1:a]volume=-30dB,aresample={sr}[b];"
          f"[a][b]amix=inputs=2:duration=longest:normalize=0,atrim=0:{total_dur:.3f},afade=t=out:st={total_dur-0.8:.3f}:d=0.8[o]",
          "-map", "[o]", "-ar", "48000", "-ac", "2", str(bed)])
    return bed


def _old_mix(ep_dir, tmp, tl_shots, total_dur):
    """旧流程音频：逐镜对白 -12 LUFS + room/pad 环境床 ducking → -14 LUFS。"""
    wav_list = []
    for ts in tl_shots:
        sid = str(ts.get("id"))
        wav_list.append(ep_dir / str(ts.get("audio") or f"audio/{sid}.wav"))
    ac = tmp / "audio_concat.txt"
    ac.write_text("".join(f"file '{p.as_posix()}'\n" for p in wav_list), encoding="utf-8")
    dialog = tmp / "dialog_raw.wav"
    _run([FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(ac),
          "-ar", "48000", "-ac", "2", "-t", f"{total_dur:.3f}", str(dialog)])
    dialog_n = tmp / "dialog_norm.wav"
    _run([FFMPEG, "-y", "-loglevel", "error", "-i", str(dialog),
          "-af", "loudnorm=I=-12:TP=-1.5:LRA=7", "-ar", "48000", "-ac", "2", str(dialog_n)])
    _log("对白 -12 LUFS 归一化完成")
    bed = build_bed(ep_dir, total_dur)
    mix_wav = tmp / "mix.wav"
    _run([FFMPEG, "-y", "-loglevel", "error", "-i", str(dialog_n), "-i", str(bed),
          "-filter_complex",
          "[0:a]asplit=2[d1][sc];[1:a][sc]sidechaincompress=threshold=0.03:ratio=6:attack=8:release=220[duck];"
          "[d1][duck]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.0:LRA=9[m]",
          "-map", "[m]", "-ar", "48000", "-ac", "2", str(mix_wav)])
    return mix_wav


def _pro_mix(ep_dir, sb, timeline, tmp):
    """P6 音频：复用 pro_audio.mix_audio（对白+环境床+BGM 闪避+古风事件音，-14 LUFS）。"""
    import pro_audio
    mix_wav = tmp / "mix.wav"
    pro_audio.mix_audio(ep_dir, sb, timeline, mix_wav)
    return mix_wav


def _build_archive(ep_dir, out_dir, sb, tl_shots, seq_paths):
    arch = out_dir / "archive"
    arch.mkdir(parents=True, exist_ok=True)
    shot_by_id = {str(s.get("id")): s for s in sb.get("shots") or []}
    index = []
    for i, (ts, src) in enumerate(zip(tl_shots, seq_paths)):
        sid = str(ts.get("id"))
        sh = shot_by_id.get(sid, {})
        raw_name = str(sh.get("archive_name") or pc.default_archive_name(sh, i + 1))
        nm = pc.safe_name(raw_name)
        if not re.match(r"^\d{2}_", nm):
            nm = f"{i+1:02d}_{nm}"
        dst = arch / f"{nm}.mp4"
        if dst.exists():
            dst = arch / f"{nm}_{sid}.mp4"
        shutil.copyfile(src, dst)
        w, h = 0, 0
        try:
            out = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0",
                                  "-show_entries", "stream=width,height", "-of", "csv=p=0",
                                  str(dst)], capture_output=True, text=True).stdout.strip()
            if "," in out:
                w, h = [int(x) for x in out.split(",")[:2]]
        except Exception:
            pass
        index.append({
            "index": i + 1,
            "shot_id": sid,
            "archive_name": nm,
            "file": f"archive/{dst.name}",
            "start": ts.get("start"), "end": ts.get("end"),
            "duration": ts.get("duration"),
            "transition": sh.get("transition", "cut"),
            "mode": sh.get("mode", "i2v"),
            "scene": sh.get("scene"),
            "chars": sh.get("chars") or [],
            "size": [w, h],
            "energy": sh.get("energy"),
            "sfx": sh.get("sfx") or [],
        })
    (arch / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    _log(f"分镜档案 {len(index)} 条 -> out/archive/")
    return index


def run(storyboard_path, draft=False):
    global W, H, FPS
    sb_path = Path(storyboard_path).resolve()
    ep_dir = sb_path.parent
    sb, shots = ab.load_storyboard(sb_path)
    timeline = json.loads((ep_dir / "audio" / "timeline.json").read_text(encoding="utf-8"))
    out_dir = ep_dir / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_dir / "_edit"
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, exist_ok=True)

    is_pro = (str(sb.get("profile") or "") == "jimeng_pro"
              or str(sb.get("format") or "") == "jimeng_pro")
    canvas = pc.resolve_canvas(ep_dir, sb)
    W, H, FPS = int(canvas["width"]), int(canvas["height"]), int(canvas["fps"])
    grade = ""
    sub_cfg = {}
    if is_pro:
        grade = pc.grade_filters(pc.get_grade_cfg(ep_dir, sb))
        sub_cfg = pc.get_subtitle_cfg(ep_dir, sb)
        _log(f"jimeng_pro 画布 {canvas['aspect']} {W}x{H}@{FPS} "
             f"grade={'yes' if grade else 'none'} font={_pick_font(sub_cfg.get('font', 'auto'), pro=True)}")
    else:
        _log(f"画布 {W}x{H}@{FPS}")

    shot_by_id = {str(s.get("id")): s for s in shots}
    tl_shots = timeline.get("shots") or []
    total_dur = float(timeline.get("total_duration") or sum(float(s.get("duration", 0)) for s in tl_shots))
    beats = {}
    if (ep_dir / "audio" / "beats.json").is_file():
        try:
            beats = json.loads((ep_dir / "audio" / "beats.json").read_text(encoding="utf-8"))
        except Exception:
            beats = {}

    # 1) 每镜 conform（pro：调色 + 转场）+ concat
    seq = []
    trans_used = []
    for i, ts in enumerate(tl_shots):
        sid = str(ts.get("id"))
        sh = shot_by_id.get(sid, {})
        dur = float(ts.get("duration") or 0)
        rel = sh.get("clip") or sh.get("clip_lip") or sh.get("clip_dc") or f"shots/{sid}/clip_c1.mp4"
        src = ep_dir / rel
        if not src.is_file():
            for alt in (f"shots/{sid}/clip_c1.mp4", f"shots/{sid}/clip_dc.mp4", f"shots/{sid}/clip_lip.mp4"):
                if (ep_dir / alt).is_file():
                    src = ep_dir / alt; break
        if not src.is_file():
            raise SystemExit(f"[edit] 缺镜头片段 {sid}: {rel}")
        dst = tmp / f"shot_{i:02d}_{sid}.mp4"
        tr = str(sh.get("transition") or "cut")
        tfilters = _transition_filters(tr, dur) if is_pro else []
        if is_pro and tfilters:
            trans_used.append({"shot": sid, "transition": tr, "start": ts.get("start")})
        conform_shot(src, dst, dur, transaction=tr, grade=grade,
                     transition_filters=tfilters, draft=draft, pro=is_pro)
        seq.append(dst)
        _log(f"{sid}: {src.name} -> conform {dur:.2f}s" + (f" [{tr}]" if is_pro and tr != "cut" else ""))
    concat_list = tmp / "concat.txt"
    concat_list.write_text("".join(f"file '{p.as_posix()}'\n" for p in seq), encoding="utf-8")
    video_silent = tmp / "video_silent.mp4"
    _run([FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(concat_list),
          "-c:v", "libx264", "-preset", "veryfast" if draft else "fast",
          "-crf", "14", "-pix_fmt", "yuv420p", "-r", str(FPS), str(video_silent)])

    # 2) 音频
    audio_mode = "legacy"
    mix_wav = None
    if is_pro:
        try:
            mix_wav = _pro_mix(ep_dir, sb, timeline, tmp)
            audio_mode = "pro_audio"
        except Exception as e:
            _log(f"[warn] pro 混音失败，回落旧流程: {e}")
    if mix_wav is None:
        mix_wav = _old_mix(ep_dir, tmp, tl_shots, total_dur)
        audio_mode = "legacy"

    # 3) 字幕 ASS（PlayRes 跟随画布）
    ass = out_dir / "subtitle.ass"
    max_chars = int(sub_cfg.get("max_chars", 16) or 16)
    write_drama_ass(timeline, ass, max_chars=max_chars, canvas=canvas,
                    sub_cfg=sub_cfg, pro=is_pro)

    # 4) 最终渲染（pro 已在单镜阶段调色/转场，此处只烧字幕；旧流程保留 eq/noise）
    final = out_dir / "final.mp4"
    if is_pro:
        vf = f"subtitles={ass.name},fps={FPS},format=yuv420p"
    else:
        vf = (f"subtitles={ass.name},eq=contrast=1.04:saturation=0.97:brightness=0.005,"
              f"noise=alls=4:allf=t+u,fps={FPS},format=yuv420p")
    cmd = [FFMPEG, "-y", "-loglevel", "error", "-i", str(video_silent), "-i", str(mix_wav),
           "-vf", vf, "-c:v", "libx264", "-preset", "veryfast" if draft else "medium",
           "-crf", "20" if draft else ("18" if is_pro else "16")]
    if is_pro and not draft:
        cmd += ["-maxrate", "20M", "-bufsize", "40M"]
    cmd += ["-pix_fmt", "yuv420p", "-r", str(FPS),
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", "-shortest", str(final)]
    subprocess.run(cmd, check=True, cwd=str(out_dir))
    dur = probe_dur(final)
    _log(f"OUT {final} dur={dur:.2f}s size={final.stat().st_size/1e6:.1f}MB "
         f"audio={audio_mode}")

    # 5) pro 分镜档案 + 剪辑报告
    archive_index = []
    if is_pro:
        archive_index = _build_archive(ep_dir, out_dir, sb, tl_shots, seq)

    for ts in tl_shots:
        shot_by_id[str(ts.get("id"))]["duration"] = float(ts.get("duration") or 0)
    sb["total_duration"] = total_dur
    sb_path.write_text(json.dumps(sb, ensure_ascii=False, indent=2), encoding="utf-8")

    if is_pro:
        report = {
            "format": "jimeng_pro",
            "canvas": {"width": W, "height": H, "fps": FPS, "aspect": canvas["aspect"]},
            "color_grade": pc.get_grade_cfg(ep_dir, sb),
            "grade_applied": bool(grade),
            "transitions": trans_used,
            "beat_cut": {
                "beat_s": beats.get("beat_s"),
                "cut_points": len(beats.get("cut_points") or []),
                "on_beat": all(bool(c.get("on_beat", True)) for c in beats.get("cut_points") or []),
            },
            "audio_mode": audio_mode,
            "subtitle": sub_cfg,
            "font_used": _pick_font(sub_cfg.get("font", "auto"), pro=True),
            "archive": archive_index,
            "final": "out/final.mp4",
            "final_duration": round(dur, 3),
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        (out_dir / "edit_report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return final


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("storyboard")
    ap.add_argument("--draft", action="store_true")
    a = ap.parse_args()
    run(a.storyboard, draft=a.draft)


if __name__ == "__main__":
    main()
