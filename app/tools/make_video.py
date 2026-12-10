#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
AutoVideo 编排器：video.json -> 本地 TTS -> 时长对齐 -> Remotion 渲染 -> 烧字幕 -> final.mp4

用法:
  py tools\make_video.py projects\demo\video.json
  可选: --no-tts(复用已有音频) --no-render --no-sub --keep-tts --browser <edge路径>
"""
import argparse
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parent.parent
import paths as _paths
WB = Path(__file__).resolve().parent / "_vendor"
FFMPEG = _paths.FFMPEG
FFPROBE = _paths.FFPROBE
EDGE = _paths.BROWSER
NPX = _paths.NPX

sys.path.insert(0, str(WB))
import make_whiteboard as wb  # noqa: E402  复用 TTS / SRT 工具


def log(*a):
    print(*a, flush=True)


def load_cfg(path: Path) -> dict:
    cfg = json.loads(path.read_text(encoding="utf-8-sig"))
    cfg.setdefault("voice", "jingjing")
    cfg.setdefault("speed", 1.0)
    cfg.setdefault("fps", 30)
    cfg.setdefault("gap_ms", 250)
    cfg.setdefault("min_frames", 75)
    sub = cfg.setdefault("subtitle", {})
    sub.setdefault("font_size", 18)
    sub.setdefault("margin_v", 40)
    sub.setdefault("max_chars", 16)
    return cfg


def build_tts(cfg: dict, out_dir: Path, keep_tts: bool):
    lines = []
    for i, sc in enumerate(cfg["scenes"], 1):
        text = (sc.get("narration") or sc.get("title") or "").strip()
        if not text:
            raise SystemExit(f"[err] 第 {i} 幕缺 narration/title")
        lines.append(text)
    log(f"[tts] {len(lines)} 幕，音色 {cfg['voice']}，语速 {cfg['speed']}")
    cues = wb.build_audio(lines, cfg["voice"], out_dir, cfg["speed"], keep_tts=keep_tts)
    # 拷贝为 Remotion 可访问的 public/audio/scene-XX.wav
    pub = ROOT / "public" / "audio"
    pub.mkdir(parents=True, exist_ok=True)
    for i in range(1, len(lines) + 1):
        src = out_dir / "audio" / f"cue-{i:02d}.wav"
        shutil.copyfile(src, pub / f"scene-{i:02d}.wav")
    return cues


def load_cues(out_dir: Path):
    return json.loads((out_dir / "cues.json").read_text(encoding="utf-8"))


def retime_to_video(cues, gap_ms: int, fps: int = 30):
    """把 TTS 时间轴（幕间 150ms）重算到视频时间轴（幕间 gap_ms）。

    渲染时每幕时长 = dur + gap_ms，若字幕仍用 cues.json 的 start，会每幕累积
    gap_ms-150 的偏差（14 幕 ≈ 2.4s）。这里统一换轴，供 SRT 使用。

    cues 里带 frames 的（tts_block.py 产出，切点已吸附到帧边界）直接照帧推进：
    毫秒取整后再乘 fps 会丢精度，短幕多的时候又能攒出可见漂移。
    """
    t = 0
    for c in cues:
        c["start"] = t
        c["end"] = t + c["dur"]
        if c.get("frames"):
            t += int(round(int(c["frames"]) / fps * 1000))
        else:
            t += c["dur"] + gap_ms
    return cues


def build_props(cfg: dict, cues, out_dir: Path) -> Path:
    fps = cfg["fps"]
    gap = cfg["gap_ms"]
    scenes = []
    for i, sc in enumerate(cfg["scenes"]):
        dur_ms = cues[i]["dur"] + gap
        if cues[i].get("frames"):
            # tts_block.py 已经把音频切在帧边界上，帧数必须照抄，不能再按毫秒重算
            frames = int(cues[i]["frames"])
        else:
            frames = max(int(cfg["min_frames"]), math.ceil(dur_ms / 1000 * fps))
        item = {k: v for k, v in sc.items() if k not in ("narration",)}
        item["durationInFrames"] = frames
        item["audio"] = f"audio/scene-{i+1:02d}.wav"
        scenes.append(item)
    props = {
        "title": cfg.get("title", ""),
        "scenes": scenes,
    }
    p = out_dir / "props.json"
    p.write_text(json.dumps(props, ensure_ascii=False, indent=1), encoding="utf-8")
    total = sum(s["durationInFrames"] for s in scenes) / fps
    log(f"[props] {len(scenes)} 幕，总长 {total:.1f}s -> {p}")
    return p


def render(props: Path, out_mp4: Path, browser: Path):
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(NPX), "remotion", "render", "src/index.ts", "Main", str(out_mp4),
        f"--props={props}",
        "--log=error",
    ]
    if browser and browser.exists():
        cmd.append(f"--browser-executable={browser}")
    log("[render] " + " ".join(cmd[:6]) + " ...")
    r = subprocess.run(cmd, cwd=str(ROOT))
    if r.returncode != 0:
        raise SystemExit("[err] Remotion 渲染失败")


def split_cue(text: str, max_chars: int):
    """把一句话切成多条单行字幕（标点优先，兜底硬切）。"""
    import re
    pieces = [x for x in re.split(r"(?<=[，。！？；：、,.!?;:])", text.strip()) if x]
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
    return fixed or [text]


def write_srt(cues, out_dir: Path, max_chars: int = 16) -> Path:
    """每幕按标点切成单行字幕；时间按字数比例分配。"""
    rows, idx = [], 1
    for c in cues:
        chunks = split_cue(c["text"], max_chars)
        total = sum(len(x) for x in chunks) or 1
        t0 = c["start"]
        span = max(400, c["end"] - c["start"])
        for ch in chunks:
            dur = max(500, int(span * len(ch) / total))
            end = min(c["end"], t0 + dur)
            rows.append(f"{idx}\n{wb.ts(t0)} --> {wb.ts(end)}\n{ch}")
            idx += 1
            t0 = end
    p = out_dir / "subtitle.srt"
    p.write_text("\n\n".join(rows) + "\n", encoding="utf-8-sig")
    return p


def burn(video: Path, srt: Path, out: Path, cfg: dict):
    fs = cfg["subtitle"]["font_size"]
    mv = cfg["subtitle"]["margin_v"]
    box = cfg["subtitle"].get("box", False)
    if box:
        style = (
            f"FontName=Microsoft YaHei,FontSize={fs},PrimaryColour=&H00FFFFFF,"
            f"BorderStyle=4,BackColour=&H73000000,Outline=0,Shadow=0,"
            f"Alignment=2,MarginV={mv}"
        )
    else:
        style = (
            f"FontName=Microsoft YaHei,FontSize={fs},PrimaryColour=&H00FFFFFF,"
            f"OutlineColour=&H00000000,BorderStyle=1,Outline=2,Shadow=0,"
            f"Alignment=2,MarginV={mv}"
        )
    tmp = out.with_suffix(".tmp.mp4")
    cmd = [
        str(FFMPEG), "-y", "-i", str(video),
        "-vf",
        f"subtitles={srt.name}:force_style='{style}'",
        "-c:a", "copy", "-c:v", "libx264", "-crf", "20", "-preset", "medium",
        str(tmp),
    ]
    log("[burn] 烧字幕 ...")
    r = subprocess.run(cmd, cwd=str(srt.parent))
    if r.returncode != 0:
        raise SystemExit("[err] 字幕烧录失败")
    import time as _t
    for k in range(8):
        try:
            os.replace(tmp, out)
            break
        except PermissionError:
            _t.sleep(1.5)
    else:
        alt = out.with_name(out.stem + "-new" + out.suffix)
        os.replace(tmp, alt)
        print(f"[burn] 目标被占用，输出到 {alt}")
        return


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config", help="projects/xxx/video.json")
    ap.add_argument("--no-tts", action="store_true")
    ap.add_argument("--no-render", action="store_true")
    ap.add_argument("--no-sub", action="store_true")
    ap.add_argument("--keep-tts", action="store_true")
    ap.add_argument("--browser", default=str(EDGE))
    ap.add_argument("--align", action="store_true", help="用本地 ASR 做字幕强制对齐")
    ap.add_argument("--use-srt", action="store_true",
                    help="直接烧 out/subtitle.srt（tts_block.py 已生成精确时间轴时用）")
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 幕（试渲染样片用）")
    args = ap.parse_args()

    cfg_path = Path(args.config).resolve()
    cfg = load_cfg(cfg_path)
    if args.limit and args.limit > 0:
        total_scenes = len(cfg["scenes"])
        cfg["scenes"] = cfg["scenes"][:args.limit]
        log(f"[limit] 试渲染：只跑前 {len(cfg['scenes'])} 幕（共 {total_scenes} 幕）")
    max_chars = max(4, int(cfg["subtitle"]["max_chars"]))
    out_dir = cfg_path.parent / "out"
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.no_tts and (out_dir / "cues.json").exists():
        cues = load_cues(out_dir)[:len(cfg["scenes"])]
        log("[tts] 复用已有 cues.json")
        pub = ROOT / "public" / "audio"
        pub.mkdir(parents=True, exist_ok=True)
        for i in range(1, len(cues) + 1):
            shutil.copyfile(out_dir / "audio" / f"cue-{i:02d}.wav", pub / f"scene-{i:02d}.wav")
    else:
        cues = build_tts(cfg, out_dir, args.keep_tts)

    cues = retime_to_video(cues, cfg["gap_ms"], cfg["fps"])
    props = build_props(cfg, cues, out_dir)
    raw = out_dir / "raw.mp4"
    if not args.no_render:
        render(props, raw, Path(args.browser))

    if not args.no_sub and raw.exists():
        if args.use_srt and (out_dir / "subtitle.srt").exists():
            log("[sub] 复用已有 subtitle.srt（tts_block 产出，时间轴精确）")
            srt = out_dir / "subtitle.srt"
        elif args.align:
            AWSPY = Path(os.environ["USERPROFILE"]) / ".openclaw/workspace/skills/skill-video-subtitles/.venv/Scripts/python.exe"
            if AWSPY.exists():
                log("[align] 强制对齐中 ...")
                subprocess.run([str(AWSPY), str(ROOT / "tools" / "align_srt.py"), str(out_dir.parent),
                                str(max_chars), str(cfg["gap_ms"]), str(len(cfg["scenes"]))], check=False)
                srt = out_dir / "subtitle.srt"
            else:
                srt = write_srt(cues, out_dir, max_chars)
        else:
            srt = write_srt(cues, out_dir, max_chars)
        burn(raw, srt, out_dir / "final.mp4", cfg)
        log(f"[done] {out_dir / 'final.mp4'}")
    elif raw.exists():
        shutil.copyfile(raw, out_dir / "final.mp4")
        log(f"[done] {out_dir / 'final.mp4'} (未烧字幕)")


if __name__ == "__main__":
    main()
