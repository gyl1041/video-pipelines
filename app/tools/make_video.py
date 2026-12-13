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

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
WB = Path(r"E:\whiteboard")
FFMPEG = Path((os.environ.get("FFMPEG") or "ffmpeg"))
FFPROBE = Path((os.environ.get("FFPROBE") or "ffprobe"))
EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
NPX = Path(os.environ.get("NPX") or shutil.which("npx") or "npx")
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
    # 给了 overlap_ms 就走短剧模式：句间不留静音，音频提前进入下一镜（J/L 切）
    cfg.setdefault("overlap_ms", None)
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


def retime_to_video(cues, gap_ms: int, fps: int = 30, overlap_ms=None):
    """把 TTS 时间轴（幕间 150ms）重算到视频时间轴。

    两种模式：
      · 旧模式（overlap_ms=None）：每幕 = dur + gap_ms，幕间留 gap_ms 静音。
        14 幕能攒出 2.4s 偏差，所以必须换轴。
      · 短剧模式（overlap_ms 给值）：画面不再留 gap，每幕 = dur；音频整体提前
        overlap_ms 进入画面，于是上一句的尾巴会压到下一个镜头上（L-cut），
        句与句之间没有静音，切点也不再有「顿一下」的空档。

    字幕时间 = 音频实际发声时间，所以两种模式都按音频起点算。
    """
    t = 0
    for c in cues:
        if overlap_ms is None:
            c["start"] = t
            c["end"] = t + c["dur"]
            if c.get("frames"):
                t += int(round(int(c["frames"]) / fps * 1000))
            else:
                t += c["dur"] + gap_ms
        else:
            start = max(0, t - int(overlap_ms))
            c["start"] = start
            c["end"] = start + c["dur"]
            if c.get("frames"):
                t += int(round(int(c["frames"]) / fps * 1000))
            else:
                t += c["dur"]
    return cues


def build_props(cfg: dict, cues, out_dir: Path):
    fps = cfg["fps"]
    gap = cfg["gap_ms"]
    overlap = cfg.get("overlap_ms")
    scenes = []
    cursor = 0
    for i, sc in enumerate(cfg["scenes"]):
        if overlap is not None:
            # 短剧模式：镜头长度 = 台词长度，句间不留静音（静音是「生硬」的主因）
            need = math.ceil(cues[i]["dur"] / 1000 * fps)
        else:
            need = math.ceil((cues[i]["dur"] + gap) / 1000 * fps)
        if cues[i].get("frames"):
            # tts_block.py 已经把音频切在帧边界上，帧数必须照抄，不能再按毫秒重算
            frames = int(cues[i]["frames"])
        elif sc.get("clip"):
            # 有 i2v 素材时不能用 min_frames 撑长：素材只有 1.2s，撑到 2.5s 只能慢放 0.5x，
            # 既抖又把 MuseTalk 对好的口型拉长一倍。宁可留一小段末帧停住。
            _cf = sc.get("clipFrames"); _cfps = sc.get("clipFps") or fps
            if _cf:
                # 场景时长 = max(片段真实时长, 台词所需时长)
                # 取较大值：片段短时保住台词不被截（否则尾音丢失）；片段长时照片段播、台词说完即切
                clip_at = int(round(float(_cf) / float(_cfps) * fps))
                frames = max(clip_at, need)
            else:
                frames = need
        else:
            frames = max(int(cfg["min_frames"]), need)
        item = {k: v for k, v in sc.items() if k not in ("narration",)}
        item["durationInFrames"] = frames
        item["audio"] = f"audio/scene-{i+1:02d}.wav"
        # 音频绝对起点（帧）：短剧模式下提前 overlap，实现跨切点
        ofs = int(round(int(overlap) / 1000 * fps)) if overlap is not None else 0
        item["audioStartFrame"] = max(0, cursor - ofs)
        scenes.append(item)
        cursor += frames
    props = {
        "title": cfg.get("title", ""),
        "scenes": scenes,
        # fps 也写进去：align_srt.py 靠 audioStartFrame/fps 还原音频时间轴，
        # 这是字幕和音频唯一可靠的对齐依据（别再自己用 dur+gap 猜）。
        "fps": fps,
        "overlapFrames": int(round(int(overlap) / 1000 * fps)) if overlap is not None else 0,
    }
    p = out_dir / "props.json"
    p.write_text(json.dumps(props, ensure_ascii=False, indent=1), encoding="utf-8")
    total = sum(s["durationInFrames"] for s in scenes) / fps
    mode = f"短剧跨切点 {overlap}ms" if overlap is not None else f"幕间留白 {gap}ms"
    log(f"[props] {len(scenes)} 幕，总长 {total:.1f}s（{mode}）-> {p}")
    return p, total


def srt_last_ms(srt: Path) -> int:
    """取 SRT 里最后一个结束时间码（毫秒）。用来判断字幕是否和成片时长对得上。"""
    import re
    last = 0
    for line in srt.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        m = re.search(r"-->\s*(\d+):(\d+):(\d+),(\d+)", line)
        if m:
            h, mi, s, ms = (int(x) for x in m.groups())
            last = ((h * 60 + mi) * 60 + s) * 1000 + ms
    return last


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


def apply_sfx(cfg_path: Path, cfg: dict, out_dir: Path):
    """成片后混环境音/拟音/BGM（sfx.json 或 video.json 内 sfx 字段）"""
    plan = cfg.get("sfx")
    default_plan = cfg_path.parent / "sfx.json"
    if isinstance(plan, str):
        p = Path(plan)
        if not p.is_absolute():
            p = cfg_path.parent / p
        plan = p if p.exists() else None
    if plan is None and default_plan.exists():
        plan = default_plan
    if not plan:
        return
    try:
        import sfx_mix
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import sfx_mix
    log("[sfx] 混入环境音/拟音/BGM …")
    sfx_mix.mix_file(out_dir / "final.mp4", plan, in_place=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config", help="projects/xxx/video.json")
    ap.add_argument("--no-tts", action="store_true")
    ap.add_argument("--no-render", action="store_true")
    ap.add_argument("--no-sub", action="store_true")
    ap.add_argument("--no-sfx", action="store_true", help="不混环境音/拟音/BGM")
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

    cues = retime_to_video(cues, cfg["gap_ms"], cfg["fps"], cfg.get("overlap_ms"))
    props, total_sec = build_props(cfg, cues, out_dir)
    raw = out_dir / "raw.mp4"
    if not args.no_render:
        render(props, raw, Path(args.browser))

    if not args.no_sub and raw.exists():
        if args.use_srt and (out_dir / "subtitle.srt").exists():
            # 复用前必须校验时长：subtitle.srt 可能是上一次跑全片留下的，
            # 烧到这一版（镜头数/长度都变了）就是「字幕和语音对不上」的元凶。
            last = srt_last_ms(out_dir / "subtitle.srt")
            if abs(last / 1000 - total_sec) > max(1.5, total_sec * 0.05):
                log(f"[sub] subtitle.srt 已过期（末条 {last/1000:.1f}s vs 成片 {total_sec:.1f}s），按当前台词重新生成")
                srt = write_srt(cues, out_dir, max_chars)
            else:
                log("[sub] 复用已有 subtitle.srt（时长一致，时间轴精确）")
                srt = out_dir / "subtitle.srt"
        elif args.align:
            AWSPY = Path(os.environ["USERPROFILE"]) / ".openclaw/workspace/skills/skill-video-subtitles/.venv/Scripts/python.exe"
            if AWSPY.exists():
                log("[align] 强制对齐中 ...")
                # gap_ms 只是兜底：align_srt.py 会优先读 out/props.json 的 audioStartFrame
                # （那是上面 build_props 刚写出的、Remotion 真正用的音频起点），
                # 短剧 J-cut 模式也能对上轴。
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
        log(f"[done] {out_dir / 'final.mp4'} (无字幕)")

    if not args.no_sfx and (out_dir / "final.mp4").exists():
        apply_sfx(cfg_path, cfg, out_dir)


if __name__ == "__main__":
    main()
