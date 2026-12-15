#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""白板视频一键流水线：文本 -> 本地TTS -> 精确SRT -> 白板渲染 -> 合并 -> 烧字幕混音。

两种模式：

1) 一把梭（旧行为，适合文案/音色/图片都已定稿）：
   py make_whiteboard.py --script 文案.txt --out E:\whiteboard\projects\demo \
     --voice lanyangyang --images 项目\images [--plan plan.json]

2) 响应式分阶段（推荐，每步等用户确认）：
   py make_whiteboard.py --interactive --script 文案.txt --out 项目目录
   py make_whiteboard.py --interactive --out 项目目录 --approve script
   py make_whiteboard.py --interactive --out 项目目录 --approve voice --voice yulaoshi
   py make_whiteboard.py --interactive --out 项目目录 --approve images
   py make_whiteboard.py --interactive --out 项目目录 --reset        # 重来

分阶段状态下，脚本每次执行到"需要人确认"的位置就停下，并打印
  STAGE=script|voice|images|done  NEED=confirm|generate|none
供上层 Agent 解析。状态存 <out>/pipeline-state.json；
文案改动自动作废全部确认，图片改动自动作废图片确认。
"""
from __future__ import annotations

import argparse, hashlib, json, math, os, re, shutil, subprocess, sys, time, urllib.request, wave
from pathlib import Path

ROOT = Path(r"E:\whiteboard")
WB_SKILL = Path(os.environ.get("USERPROFILE") or os.environ.get("HOME") or "/root") / ".openclaw/workspace/skills/srt-whiteboard-animation"
ENV_PY = WB_SKILL / ".venv/Scripts/python.exe"
FFMPEG = Path(os.environ.get("FFMPEG") or r"E:\ffmpeg-5.1.2-essentials_build\bin\ffmpeg.exe")
FFPROBE = Path(os.environ.get("FFPROBE") or r"E:\ffmpeg-5.1.2-essentials_build\bin\ffprobe.exe")
TTS_HOME = Path(r"E:\LQD2.2.8\TTS\GPT-SoVITS")
TTS_PY = TTS_HOME / "runtime/python.exe"
TTS_HOST = "http://127.0.0.1:16860"
INDEX_HOME = Path(r"E:\IndexTTS")
INDEX_PY = INDEX_HOME / ".venv/Scripts/python.exe"
INDEX_HOST = "http://127.0.0.1:16861"
VOICE_FILE = ROOT / "tools/voice-presets.json"
DEFAULTS_FILE = ROOT / "tools/pipeline-defaults.json"
STATE_FILE = "pipeline-state.json"


def load_defaults():
    d = {"voice": "jingjing", "speed": 1.0, "font_size": 28}
    try:
        d.update(json.loads(DEFAULTS_FILE.read_text(encoding="utf-8-sig")))
    except Exception:
        pass
    return d


def log(*a):
    print(*a, flush=True)


def http_json(url, obj=None, timeout=600):
    req = urllib.request.Request(url, data=None if obj is None else json.dumps(obj).encode(),
                                 headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=timeout))


def kill_tree(pid):
    """结束进程树（Windows）。"""
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        log(f"[tool] 已关闭 PID {pid}")
    except Exception as e:
        log(f"[tool] 关闭 PID {pid} 失败: {e}")


def ensure_tts(keep=False, needs_gsv=True):
    """确保 GPT-SoVITS 在跑；返回 (pid, started_by_us)。needs_gsv=False 时（纯 edge 音色）直接跳过。"""
    if not needs_gsv:
        return None, False
    try:
        urllib.request.urlopen(TTS_HOST + "/docs", timeout=2)
        log("[tts] 复用已运行的 GPT-SoVITS")
        return None, False
    except Exception:
        pass
    log("[tts] 启动 GPT-SoVITS ...")
    p = subprocess.Popen([str(TTS_PY), "api.py", "-p", "16860", "-d", "cuda"], cwd=str(TTS_HOME),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(120):
        time.sleep(2)
        try:
            urllib.request.urlopen(TTS_HOST + "/docs", timeout=2)
            log("[tts] 就绪")
            return p.pid, True
        except Exception:
            continue
    kill_tree(p.pid)
    raise SystemExit("[err] GPT-SoVITS 启动超时")


def load_voices():
    return json.loads(VOICE_FILE.read_text(encoding="utf-8-sig"))


def ensure_indextts():
    """确保 IndexTTS 服务在跑；返回 (pid, started_by_us)。"""
    try:
        urllib.request.urlopen(INDEX_HOST + "/health", timeout=2)
        log("[tts] 复用已运行的 IndexTTS")
        return None, False
    except Exception:
        pass
    log("[tts] 启动 IndexTTS ...")
    p = subprocess.Popen([str(INDEX_PY), "server.py", "--port", "16861"], cwd=str(INDEX_HOME),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(180):
        time.sleep(2)
        try:
            urllib.request.urlopen(INDEX_HOST + "/health", timeout=2)
            log("[tts] IndexTTS 就绪")
            return p.pid, True
        except Exception:
            continue
    kill_tree(p.pid)
    raise SystemExit("[err] IndexTTS 启动超时")


def load_voice(name):
    if isinstance(name, str) and name.startswith("edge:"):
        return {"engine": "edge", "voice": name[5:], "label": f"EdgeTTS {name[5:]}"}
    data = load_voices()
    if name not in data:
        raise SystemExit(f"[err] 未知音色 {name}，可用: {', '.join(data)}")
    return data[name]


def _edge_tts_wav(voice_name, text, speed=1.0, pitch="+0Hz"):
    """用 edge-tts 合成，返回 wav bytes（24k/16bit/mono）。pitch 如 '-8Hz' 用于同底声区分角色。"""
    import asyncio
    import tempfile
    import edge_tts
    pct = int(round((float(speed) - 1.0) * 100))
    rate = ("+%d%%" % pct) if pct >= 0 else ("%d%%" % pct)
    fd, mp3 = tempfile.mkstemp(suffix=".mp3")
    os.close(fd)
    try:
        async def _go():
            await edge_tts.Communicate(
                text, voice_name, rate=rate, pitch=pitch or "+0Hz",
                connect_timeout=30, receive_timeout=120, max_retries=5,
            ).save(mp3)
        last = None
        for attempt in range(4):
            try:
                asyncio.run(_go())
                break
            except Exception as e:  # 网络抖动时重试，避免整条 TTS 崩掉
                last = e
                time.sleep(2 + attempt * 2)
        else:
            raise last
        wav = mp3[:-4] + ".wav"
        subprocess.run([str(FFMPEG), "-y", "-i", mp3, "-ar", "24000", "-ac", "1",
                        "-c:a", "pcm_s16le", wav],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        data = Path(wav).read_bytes()
        Path(wav).unlink(missing_ok=True)
        return data
    finally:
        Path(mp3).unlink(missing_ok=True)


def tts_line(voice, text, speed):
    if voice.get("engine") == "edge":
        return _edge_tts_wav(voice["voice"], text, speed, voice.get("pitch", "+0Hz"))
    if voice.get("engine") == "indextts":
        obj = {"ref_wav": voice["ref_wav"], "text": text, "lang": voice.get("lang", "zh"),
               "duration_factor": float(voice.get("duration_factor", 1.0)) / max(0.5, float(speed)),
               "emo_alpha": float(voice.get("emo_alpha", 1.0)),
               "emo_vector": voice.get("emo_vector")}
        req = urllib.request.Request(INDEX_HOST + "/tts", data=json.dumps(obj).encode(),
                                     headers={"Content-Type": "application/json"})
        return urllib.request.urlopen(req, timeout=3600).read()
    obj = {"refer_wav_path": voice["ref_wav"], "prompt_text": voice["prompt_text"],
           "prompt_language": "zh", "text": text, "text_language": "zh", "speed": speed}
    req = urllib.request.Request(TTS_HOST + "/", data=json.dumps(obj).encode(),
                                 headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=1200).read()


def ts(ms):
    h, rem = divmod(int(ms), 3600000); m, rem = divmod(rem, 60000); s, msv = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{msv:03d}"


def build_audio(lines, voice, out_dir, speed=1.0, keep_tts=False):
    eng = load_voice(voice).get("engine")
    if eng == "indextts":
        pid, started = ensure_indextts()
        killer = kill_tree
    elif eng == "edge":
        pid, started = None, False
        killer = kill_tree
    else:
        pid, started = ensure_tts(needs_gsv=True)
        killer = kill_tree
    try:
        return _build_audio(lines, voice, out_dir, speed)
    finally:
        if started and not keep_tts and pid:
            killer(pid)


def _build_audio(lines, voice, out_dir, speed=1.0):
    cfg = load_voice(voice)
    if cfg.get("engine") not in ("edge", "indextts"):
        http_json(TTS_HOST + "/set_model", {"gpt_model_path": cfg["gpt"], "sovits_model_path": cfg["sovits"]})
    adir = out_dir / "audio"; adir.mkdir(parents=True, exist_ok=True)
    cues, frames, sr = [], [], None
    t = 0
    for i, line in enumerate(lines, 1):
        data = tts_line(cfg, line, speed)
        p = adir / f"cue-{i:02d}.wav"; p.write_bytes(data)
        w = wave.open(str(p)); n, sr = w.getnframes(), w.getframerate()
        frames.append(w.readframes(n)); w.close()
        dur = int(n / sr * 1000)
        cues.append({"i": i, "text": line, "start": t, "end": t + dur, "dur": dur})
        t += dur + 150
        log(f"[tts] {i:02d} {dur}ms {line[:18]}")
    sil = b"\x00" * int(sr * 0.15) * 2
    with wave.open(str(out_dir / "narration.wav"), "wb") as out:
        out.setnchannels(1); out.setsampwidth(2); out.setframerate(sr)
        for i, fr in enumerate(frames):
            out.writeframes(fr)
            if i < len(frames) - 1:
                out.writeframes(sil)
    srt = "\n\n".join(f"{c['i']}\n{ts(c['start'])} --> {ts(c['end'])}\n{c['text']}" for c in cues) + "\n"
    (out_dir / "narration.srt").write_text(srt, encoding="utf-8-sig")
    (out_dir / "cues.json").write_text(json.dumps(cues, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"[tts] 完成，总长 {cues[-1]['end']/1000:.1f}s")
    return cues


def wrap_srt(cues, path):
    blocks = []
    for c in cues:
        txt = c["text"]
        if len(txt) > 20:
            mid = len(txt) // 2; best = None
            for i, ch in enumerate(txt):
                if ch in "，。：；、,.":
                    if best is None or abs(i - mid) < abs(best - mid):
                        best = i
            cut = best + 1 if best is not None else mid
            txt = txt[:cut] + "\n" + txt[cut:]
        blocks.append(f"{c['i']}\n{ts(c['start'])} --> {ts(c['end'])}\n{txt}")
    path.write_text("\n\n".join(blocks) + "\n", encoding="utf-8-sig")


def full_element():
    return [{"id": "main", "label": "画面", "sequence": 1, "narrativeRole": "画面主体",
             "region": {"x": 40, "y": 40, "width": 1520, "height": 760},
             "reveal": {"direction": "top_to_bottom", "startMs": 0, "durationMs": 0,
                        "maskPaddingPx": 22, "protectedRegions": []},
             "handPath": {"start": [800, 80], "end": [800, 780], "easing": "easeInOut"}}]


def make_annotation(img_path, dur, elem_specs=None):
    if elem_specs:
        els = []
        n = len(elem_specs)
        for j, e in enumerate(elem_specs):
            s = int(dur * j / n); d = int(dur * (j + 1) / n) - s
            x, y, w, h = e["region"]
            hs, he = e.get("hand", [[x + w / 2, y + 20], [x + w / 2, y + h - 20]])
            els.append({"id": e.get("id", f"e{j+1}"), "label": e.get("label", "元素"),
                        "sequence": j + 1, "narrativeRole": e.get("role", "画面元素"),
                        "subtitle": e.get("subtitle", ""), "type": "structure",
                        "region": {"x": x, "y": y, "width": w, "height": h},
                        "reveal": {"direction": "top_to_bottom", "startMs": s, "durationMs": d,
                                   "maskPaddingPx": 22, "protectedRegions": []},
                        "handPath": {"start": hs, "end": he, "easing": "easeInOut"}})
    else:
        els = full_element()
        els[0]["reveal"]["durationMs"] = dur
    return {"sceneId": img_path.stem, "canvas": {"width": 1600, "height": 900},
            "storyBasis": "", "sceneDurationMs": dur, "elements": els}


def render_scene(img, ann, out_mp4):
    cmd = [str(ENV_PY), str(WB_SKILL / "scripts/render_stream_whiteboard.py"),
           str(img), str(ann), str(out_mp4), "--bare-tip"]
    r = subprocess.run(cmd, cwd=str(WB_SKILL), capture_output=True, text=True, encoding="utf-8", errors="ignore")
    if r.returncode != 0:
        raise SystemExit(f"[err] 渲染失败 {img.name}\n{r.stdout[-800:]}\n{r.stderr[-800:]}")


def concat_trimmed(pairs, out_mp4):
    """按目标时长裁切每幕再拼接，消除渲染器 0.5s 尾帧造成的累计偏移。"""
    parts = []
    for i, (mp4, dur) in enumerate(pairs, 1):
        p = mp4.with_name(f"trim-{i:02d}.mp4")
        subprocess.run([str(FFMPEG), "-y", "-i", str(mp4), "-t", f"{dur/1000:.3f}",
                        "-c:v", "libx264", "-crf", "20", "-preset", "veryfast", "-an", str(p),
                        "-loglevel", "error"], check=True)
        parts.append(p)
    lst = parts[0].parent / "concat.txt"
    lst.write_text("\n".join(f"file '{p.name}'" for p in parts), encoding="ascii")
    subprocess.run([str(FFMPEG), "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
                    "-c", "copy", str(out_mp4), "-loglevel", "error"], check=True)


def burn(video, audio, srt, out, font_size, total_s):
    style = (f"FontName=Microsoft YaHei,FontSize={font_size},PrimaryColour=&H00FFFFFF,"
             "OutlineColour=&H00000000,BorderStyle=1,Outline=2,Shadow=0,MarginV=46,"
             "MarginL=60,MarginR=60,Alignment=2")
    tmp = out.with_name(out.stem + ".tmp" + out.suffix)   # 先写临时文件，避开文件占用
    cmd = [str(FFMPEG), "-y", "-i", str(video), "-i", str(audio),
           "-vf", f"subtitles={srt.name}:force_style='{style}'",
           "-c:v", "libx264", "-crf", "19", "-preset", "medium",
           "-c:a", "aac", "-b:a", "192k", "-t", f"{total_s:.2f}", str(tmp), "-loglevel", "error"]
    subprocess.run(cmd, cwd=str(srt.parent), check=True)
    os.replace(tmp, out)


def assign_scene_counts(cues, plan):
    """把 cue 分给场景：plan 可指定每组包含几条 cue，默认每条 cue 一幕。"""
    if plan and plan.get("scenes"):
        mapping = []
        for sc in plan["scenes"]:
            a, b = sc.get("startCue", 1), sc.get("endCue", sc.get("startCue", 1))
            mapping.append((a, b, sc))
        return mapping
    return [(c["i"], c["i"], {}) for c in cues]


# ---------------------------------------------------------------- QC

def _ink_stats(png):
    import numpy as np
    from PIL import Image
    im = Image.open(png).convert("L")
    a = np.array(im)
    mask = a < 205
    if not mask.any():
        return 0.0, (0, 0, 0, 0), im.size
    ys, xs = np.where(mask)
    return float(mask.mean()), (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())), im.size


def _probe_dur(path):
    r = subprocess.run([str(FFPROBE), "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def frames_sheet(video, out_png, fracs=(0.1, 0.5, 0.9)):
    dur = _probe_dur(video)
    tmp = out_png.parent / "_qc_tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, exist_ok=True)
    for i, f in enumerate(fracs, 1):
        subprocess.run([str(FFMPEG), "-y", "-ss", f"{max(0.0, dur*f):.2f}", "-i", str(video),
                        "-frames:v", "1", "-vf", "scale=420:-2", str(tmp / f"{i:03d}.png"),
                        "-loglevel", "error"], check=True)
    subprocess.run([str(FFMPEG), "-y", "-framerate", "1", "-i", str(tmp / "%03d.png"),
                    "-vf", f"tile={len(fracs)}x1:padding=6:color=white",
                    "-frames:v", "1", str(out_png), "-loglevel", "error"], check=True)
    shutil.rmtree(tmp, ignore_errors=True)
    return out_png


def qc_check(img_dir, cues, out_dir, final, n_scenes=None, margin=40, vision=False):
    problems, warns = [], []
    files = sorted(img_dir.glob("scene-*.png"))
    expect = n_scenes if n_scenes is not None else len(cues)

    if len(files) < expect:
        problems.append(f"图片不足：需要 {expect} 张，实际 {len(files)} 张")
    if len(files) > expect:
        warns.append(f"图片多于幕数：{len(files)} 张 > {expect} 幕（多余图不会被使用）")

    # 1) 尺寸 / 墨迹占比 / 贴边
    for p in files[:expect]:
        ratio, (x0, y0, x1, y1), (w, h) = _ink_stats(p)
        fullbleed = (img_dir / "_sdbase" / p.name).exists()   # SD 满幅底图豁免贴边
        if (w, h) != (1600, 900):
            problems.append(f"{p.name} 尺寸 {w}x{h}，应为 1600x900")
        if ratio < 0.005:
            problems.append(f"{p.name} 疑似空白（墨迹 {ratio*100:.2f}%）")
        if not fullbleed and (x0 < margin or y0 < margin or (w - x1) < margin or (h - y1) < margin):
            problems.append(f"{p.name} 内容贴边：左{x0} 上{y0} 右{w-x1} 下{h-y1}（阈值 {margin}px）")

    # 2) 时长对账
    vdur = _probe_dur(final)
    adur = cues[-1]["end"] / 1000
    if abs(vdur - adur) > 0.5:
        problems.append(f"时长不一致：视频 {vdur:.2f}s vs 配音 {adur:.2f}s")
    else:
        log(f"[qc] 时长 {vdur:.2f}s ≈ 配音 {adur:.2f}s")

    # 3) 抽帧拼版
    sheet = frames_sheet(final, out_dir / "qc-sheet.png")
    log(f"[qc] 抽帧拼版: {sheet}")

    for x in warns:
        log(f"[qc][warn] {x}")
    if problems:
        log("QC=FAIL")
        for x in problems:
            log(f"[qc][FAIL] {x}")
    else:
        log(f"QC=PASS（{len(files)} 张图 / {vdur:.2f}s / 贴边与空白检查通过）")
    return not problems


# ---------------------------------------------------------------- 渲染/合成

def run_render(out_dir, img_dir, plan, cues, audio, font_size, limit=0, qc=True, margin=40):
    wrap_srt(cues, out_dir / "narration-2line.srt")
    groups = assign_scene_counts(cues, plan)
    if limit:
        groups = groups[: limit]
    scenes = []
    for idx, (a, b, sc) in enumerate(groups, 1):
        first, last = cues[a - 1], cues[b - 1]
        dur = (cues[b]["start"] if b < len(cues) else cues[-1]["end"] + 150) - first["start"]
        img = img_dir / (sc.get("image") or f"scene-{idx:02d}.png")
        if not img.exists():
            raise SystemExit(f"[err] 缺少图片: {img}")
        ann_path = img.with_suffix(".annotation.json")
        ann = make_annotation(img, dur, sc.get("elements"))
        ann_path.write_text(json.dumps(ann, ensure_ascii=False, indent=2), encoding="utf-8")
        mp4 = out_dir / "v2" / f"scene-{idx:02d}.mp4"
        mp4.parent.mkdir(parents=True, exist_ok=True)
        log(f"[render] {idx:02d} {img.name} {dur/1000:.2f}s")
        render_scene(img, ann_path, mp4)
        scenes.append((mp4, dur))
    silent = out_dir / "v2" / "full-silent.mp4"
    concat_trimmed(scenes, silent)
    final = out_dir / "final.mp4"
    burn(silent, audio, out_dir / "narration-2line.srt", final, font_size, cues[-1]["end"] / 1000 + 0.2)
    log(f"OUTPUT={final}")
    if qc:
        qc_check(img_dir, cues, out_dir, final, n_scenes=len(groups), margin=margin)
    return final


# ---------------------------------------------------------------- 分阶段辅助

def sha1_text(lines):
    return hashlib.sha1("\n".join(lines).encode("utf-8")).hexdigest()


def image_fingerprint(img_dir: Path):
    if not img_dir.exists():
        return ""
    files = sorted(list(img_dir.glob("scene-*.png")) + list(img_dir.glob("*.jpg")))
    h = hashlib.sha1()
    for p in files:
        s = p.stat()
        h.update(p.name.encode("utf-8"))
        h.update(str(s.st_size).encode())
        h.update(str(int(s.st_mtime)).encode())
    return h.hexdigest() if files else ""


def est_sec(lines):
    total = 0.0
    for l in lines:
        zh = sum(1 for c in l if "\u4e00" <= c <= "\u9fff")
        en = len(re.findall(r"[A-Za-z0-9]+", l))
        total += zh / 4.2 + en * 0.38 + 0.15
    return total


def load_state(out_dir: Path):
    p = out_dir / STATE_FILE
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def save_state(out_dir: Path, st):
    (out_dir / STATE_FILE).write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")


def contact_sheet(img_dir: Path, out_png: Path):
    files = sorted(img_dir.glob("scene-*.png")) or sorted(img_dir.glob("*.png"))
    if not files:
        return None
    tmp = out_png.parent / "_sheet_tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True, exist_ok=True)
    for i, p in enumerate(files, 1):
        shutil.copyfile(p, tmp / f"{i:03d}.png")
    cols = min(4, len(files)) or 1
    rows = math.ceil(len(files) / cols)
    subprocess.run([str(FFMPEG), "-y", "-framerate", "1", "-i", str(tmp / "%03d.png"),
                    "-vf", f"scale=400:-2,tile={cols}x{rows}:padding=10:color=white",
                    "-frames:v", "1", str(out_png), "-loglevel", "error"], check=True)
    shutil.rmtree(tmp, ignore_errors=True)
    return out_png


def print_script_stage(out_dir, st):
    lines = st["lines"]
    total_chars = sum(len(l) for l in lines)
    review = out_dir / "script-review.md"
    body = ["# 文案确认", "", f"共 {len(lines)} 句，{total_chars} 字，预计配音约 {est_sec(lines):.0f} 秒。", "",
            "（一行 = 一句 = 一条字幕 = 一个时间单位）", ""]
    for i, l in enumerate(lines, 1):
        body.append(f"{i:02d}. {l}")
    review.write_text("\n".join(body) + "\n", encoding="utf-8-sig")
    log(f"[stage] 文案预览已写入 {review}")
    log(f"[stage] {len(lines)} 句 / {total_chars} 字 / 预计约 {est_sec(lines):.0f}s")
    for i, l in enumerate(lines, 1):
        log(f"  {i:02d}. {l}")
    log("STAGE=script NEED=confirm")
    log("确认无误后运行: --interactive --out <目录> --approve script")
    log("如需改文案，直接改文案文件后重跑（本阶段会自动重置全部确认）")


def print_voice_stage(st):
    defaults = load_defaults()
    titles = {"edge": "Edge-TTS（免费 · 无需显卡 · 秒级）",
              "indextts": "IndexTTS-2.5（本地克隆 · 情绪/时长可控 · GPU 4~6G）",
              "gsv": "GPT-SoVITS（系列既有克隆音色 · GPU ~4G）"}
    log("[stage] 可用音色（按引擎分组）：")
    groups = {}
    for k, v in load_voices().items():
        groups.setdefault(v.get("engine", "gsv"), []).append((k, v))
    for eng in ("edge", "indextts", "gsv"):
        if eng not in groups:
            continue
        log(f"  [{titles.get(eng, eng)}]")
        for k, v in groups[eng]:
            mark = "  ← 默认" if k == defaults.get("voice") else ""
            log(f"    - {k}: {v.get('label', '')}{mark}")
    log("  提示：旁白/快出片选 edge；要真人感或情绪选 indextts；系列既有角色沿用 gsv")
    log(f"STAGE=voice NEED=confirm CURRENT={st.get('approved', {}).get('voice') or '未选'} DEFAULT={defaults.get('voice')}")
    log("选定后运行: --interactive --out <目录> --approve voice [--voice <id>]（省略 --voice 用默认）")


def build_images(out_dir: Path, img_dir: Path, use_sd=True):
    """标准出图步骤：SD 画片（若有 sd-spec.json）-> 项目内 draw_scenes.py 程序化绘图。"""
    spec = out_dir / "sd-spec.json"
    if use_sd and spec.exists():
        log(f"[images] SD 画片: {spec.name}")
        r = subprocess.run([sys.executable, str(ROOT / "sd_lineart.py"),
                            "--spec", str(spec), "--outdir", str(img_dir / "_sdline")],
                           capture_output=True, text=True, encoding="utf-8", errors="ignore")
        if r.returncode != 0:
            log("[images] SD 步骤失败，跳过（不影响程序化绘图）")
            log((r.stderr or r.stdout)[-400:])
    draw = out_dir / "draw_scenes.py"
    if draw.exists():
        log(f"[images] 程序化绘图: {draw.name}")
        r = subprocess.run([sys.executable, str(draw)], cwd=str(out_dir),
                           capture_output=True, text=True, encoding="utf-8", errors="ignore")
        if r.returncode != 0:
            log("[images] 绘图脚本报错：")
            log((r.stderr or r.stdout)[-800:])
            raise SystemExit("[err] 绘图失败")
        log("[images] 绘图完成")
    else:
        log("[images] 未找到项目内 draw_scenes.py，跳过程序化绘图")


def print_images_stage(img_dir: Path, st):
    files = sorted(img_dir.glob("scene-*.png")) or sorted(img_dir.glob("*.png"))
    if not files:
        log(f"[stage] 图片目录为空或不存在: {img_dir}")
        log("STAGE=images NEED=generate")
        return
    sheet = contact_sheet(img_dir, img_dir.parent / "images-contact-sheet.png")
    log(f"[stage] 共 {len(files)} 张图：")
    for p in files:
        log(f"  - {p.name}")
    log(f"[stage] 缩略图拼版: {sheet}")
    log(f"STAGE=images NEED=confirm COUNT={len(files)}")
    log("确认后运行: --interactive --out <目录> --approve images")


# ---------------------------------------------------------------- 主流程

def run_interactive(args):
    out_dir = Path(args.out).resolve(); out_dir.mkdir(parents=True, exist_ok=True)
    img_dir = Path(args.images).resolve() if args.images else out_dir / "images"
    st = load_state(out_dir)

    if args.reset and (out_dir / STATE_FILE).exists():
        (out_dir / STATE_FILE).unlink()
        st = {}
        log("[stage] 状态已重置")

    # 1) 文案：首次/变更时重置全部确认
    if args.script:
        text = Path(args.script).read_text(encoding="utf-8-sig")
        lines = [l.strip() for l in text.splitlines() if l.strip()]
        if not lines:
            raise SystemExit("[err] 文案为空")
        h = sha1_text(lines)
        if st.get("script_sha") != h:
            st = {"script": str(Path(args.script)), "script_sha": h, "lines": lines,
                  "approved": {}, "stage": "script",
                  "created": time.strftime("%Y-%m-%d %H:%M:%S")}
            save_state(out_dir, st)
            log("[stage] 检测到新文案，全部确认已重置")
    elif not st:
        raise SystemExit("[err] 首次运行需要 --script 文案.txt")

    appr = st.setdefault("approved", {})

    # 2) 处理确认指令
    if args.approve:
        a = args.approve
        if a == "script":
            appr["script"] = True
            log("[stage] 文案已确认")
        elif a == "voice":
            voice = args.voice or load_defaults()["voice"]
            appr["voice"] = voice
            # 换了音色 -> 配音需要重做
            st["audio_sha"] = None
            log(f"[stage] 音色已确认: {voice}")
        elif a == "images":
            fp = image_fingerprint(img_dir)
            if not fp:
                raise SystemExit("[err] 图片目录没有可用图片，无法确认")
            appr["images"] = fp
            log("[stage] 图片已确认")
        save_state(out_dir, st)

    # 音色参数与已确认不一致 -> 退回音色确认
    if args.voice and appr.get("voice") and args.voice != appr["voice"]:
        appr["voice"] = None
        st["audio_sha"] = None
        save_state(out_dir, st)

    # 3) 依次推进
    if not appr.get("script"):
        print_script_stage(out_dir, st)
        return

    if not appr.get("voice"):
        print_voice_stage(st)
        return

    # 4) 配音
    audio_sha = sha1_text([st["script_sha"], appr["voice"], f"{args.speed}"])
    need_audio = st.get("audio_sha") != audio_sha or not (out_dir / "cues.json").exists()
    if need_audio:
        cues = build_audio(st["lines"], appr["voice"], out_dir, args.speed, args.keep_tts)
        st["audio_sha"] = audio_sha
        st["stage"] = "images"
        save_state(out_dir, st)
    else:
        cues = json.loads((out_dir / "cues.json").read_text(encoding="utf-8"))
        log(f"[tts] 复用已有配音，总长 {cues[-1]['end']/1000:.1f}s")

    # 5) 出图（SD 画片 + 程序化）再进入确认
    if getattr(args, "build_images", False):
        build_images(out_dir, img_dir, use_sd=not getattr(args, "no_sd", False))
        st["stage"] = "images"
        save_state(out_dir, st)

    fp = image_fingerprint(img_dir)
    if not fp or appr.get("images") != fp:
        print_images_stage(img_dir, st)
        return

    # 6) 渲染出片
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8-sig")) if args.plan else None
    final = run_render(out_dir, img_dir, plan, cues, out_dir / "narration.wav", args.font_size, args.limit,
                       qc=not args.no_qc, margin=args.qc_margin)
    st["stage"] = "done"
    save_state(out_dir, st)
    log("STAGE=done NEED=none")
    log(f"OUTPUT={final}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--script")
    ap.add_argument("--out", required=True)
    ap.add_argument("--voice", default=None)
    ap.add_argument("--speed", type=float, default=None)
    ap.add_argument("--images")
    ap.add_argument("--plan")
    ap.add_argument("--audio")
    ap.add_argument("--font-size", type=int, default=None)
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 幕（调试用）")
    ap.add_argument("--no-qc", action="store_true", help="跳过末尾 QC 自检")
    ap.add_argument("--qc-margin", type=int, default=40, help="贴边阈值 px")
    ap.add_argument("--keep-tts", action="store_true", help="配音完不关闭 GPT-SoVITS")
    ap.add_argument("--build-images", dest="build_images", action="store_true", default=None,
                    help="图片阶段自动执行：SD 画片(sd-spec.json) -> draw_scenes.py（默认开）")
    ap.add_argument("--no-build-images", dest="build_images", action="store_false",
                    help="不自动出图，直接检查现有图片")
    ap.add_argument("--no-sd", action="store_true", help="连 --build-images 时跳过 SD 步骤")
    ap.add_argument("--interactive", action="store_true", help="响应式分阶段：每步等确认")
    ap.add_argument("--approve", choices=["script", "voice", "images"], help="确认某一阶段")
    ap.add_argument("--reset", action="store_true", help="清空该项目的分阶段状态")
    args = ap.parse_args()
    _d = load_defaults()
    if args.speed is None:
        args.speed = _d.get("speed", 1.0)
    if args.font_size is None:
        args.font_size = _d.get("font_size", 28)
    if args.build_images is None:
        args.build_images = _d.get("build_images", True)

    if args.interactive:
        run_interactive(args)
        return

    # ---------- 旧的一把梭模式 ----------
    if not args.script:
        raise SystemExit("[err] 一次性模式需要 --script；响应式请加 --interactive")
    voice = args.voice or load_defaults().get("voice", "jingjing")
    out_dir = Path(args.out).resolve(); out_dir.mkdir(parents=True, exist_ok=True)
    text = Path(args.script).read_text(encoding="utf-8-sig")
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if not lines:
        raise SystemExit("[err] 文案为空")

    if args.audio:
        audio = Path(args.audio)
        cues = json.loads((out_dir / "cues.json").read_text(encoding="utf-8")) if (out_dir / "cues.json").exists() else None
        if not cues:
            raise SystemExit("[err] 使用 --audio 时需同目录已有 cues.json（或先跑一次 TTS）")
    else:
        cues = build_audio(lines, voice, out_dir, args.speed, args.keep_tts)
        audio = out_dir / "narration.wav"

    plan = json.loads(Path(args.plan).read_text(encoding="utf-8-sig")) if args.plan else None
    img_dir = Path(args.images).resolve() if args.images else out_dir / "images"
    run_render(out_dir, img_dir, plan, cues, audio, args.font_size, args.limit,
               qc=not args.no_qc, margin=args.qc_margin)


if __name__ == "__main__":
    main()
