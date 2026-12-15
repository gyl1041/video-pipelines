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
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
WB = Path(os.environ.get("WHITEBOARD_ROOT") or (ROOT / "tools" / "_vendor"))
FFMPEG = Path((os.environ.get("FFMPEG") or "ffmpeg"))
FFPROBE = Path((os.environ.get("FFPROBE") or "ffprobe"))
EDGE = Path(os.environ.get("BROWSER_BIN") or r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
NPX = Path(os.environ.get("NPX") or shutil.which("npx") or "npx")
sys.path.insert(0, str(WB))
try:
    import make_whiteboard as wb  # noqa: E402  复用 TTS / SRT 工具
except ImportError:
    sys.path.insert(0, str(ROOT / "tools" / "_vendor"))
    import make_whiteboard as wb  # noqa: E402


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
    # 短剧成片默认用「白字黑描边」而不是半透明底框（红果/抖音短剧样式）
    sub.setdefault("box", False)
    sub.setdefault("outline", 3)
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
    if overlap is not None:
        # 短剧模式：画面切点 = 台词说完的时刻（不是片段文件长度）。
        # 旧实现取 max(片段长度, 台词长度)，片段一般比台词多 0.2~0.5s，逐镜累积后
        # 画面/音频时间轴被拉长，而字幕按台词轴排，末镜能差 2s 以上。
        # 这里统一以 cues.start（已含 overlap 提前量）为唯一时间源：
        #   · 音频绝对起点 = cues[i].start
        #   · 画面切点 = cues[i].start + overlap（第一幕为 0）
        # 片段比台词长 → 自然裁掉多余尾巴；片段比台词短 → Remotion 停末帧补齐。
        dur_ms = [int(c.get("frames") or 0) / fps * 1000 if c.get("frames") else float(c["dur"])
                  for c in cues]
        cuts = [0]
        for i in range(1, len(cues)):
            cut_ms = float(cues[i]["start"]) + float(overlap)
            cuts.append(int(round(cut_ms / 1000 * fps)))
        total_end = int(round(sum(dur_ms) / 1000 * fps))
        cuts.append(total_end)
        for i, sc in enumerate(cfg["scenes"]):
            frames = max(1, cuts[i + 1] - cuts[i])
            item = {k: v for k, v in sc.items() if k not in ("narration",)}
            item["durationInFrames"] = frames
            item["audio"] = f"audio/scene-{i+1:02d}.wav"
            item["audioStartFrame"] = max(0, int(round(float(cues[i]["start"]) / 1000 * fps)))
            scenes.append(item)
        cursor = total_end
    else:
        cursor = 0
        for i, sc in enumerate(cfg["scenes"]):
            need = math.ceil((cues[i]["dur"] + gap) / 1000 * fps)
            if cues[i].get("frames"):
                # tts_block.py 已经把音频切在帧边界上，帧数必须照抄，不能再按毫秒重算
                frames = int(cues[i]["frames"])
            elif sc.get("clip"):
                # 有 i2v 素材时不能用 min_frames 撑长：素材只有 1.2s，撑到 2.5s 只能慢放 0.5x，
                # 既抖又把 MuseTalk 对好的口型拉长一倍。宁可留一小段末帧停住。
                _cf = sc.get("clipFrames"); _cfps = sc.get("clipFps") or fps
                if _cf:
                    clip_at = int(round(float(_cf) / float(_cfps) * fps))
                    frames = max(clip_at, need)
                else:
                    frames = need
            else:
                frames = max(int(cfg["min_frames"]), need)
            item = {k: v for k, v in sc.items() if k not in ("narration",)}
            item["durationInFrames"] = frames
            item["audio"] = f"audio/scene-{i+1:02d}.wav"
            item["audioStartFrame"] = max(0, cursor)
            scenes.append(item)
            cursor += frames
    props = {
        "title": cfg.get("title", ""),
        "scenes": scenes,
        # fps 也写进去：align_srt.py 靠 audioStartFrame/fps 还原音频时间轴，
        # 这是字幕和音频唯一可靠的对齐依据（别再自己用 dur+gap 猜）。
        "fps": fps,
        "overlapFrames": int(round(int(overlap) / 1000 * fps)) if overlap is not None else 0,
        # 画面叠层开关：短剧成片不应有镜号/进度条/说话人角标/换景白闪（红果漫剧全部硬切）
        "hud": bool(cfg.get("hud", True)),
        "flash": bool(cfg.get("flash", True)),
        "showSpeaker": bool(cfg.get("show_speaker", True)),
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


def render(props: Path, out_mp4: Path, browser: Path, scale: float = 1.0):
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(NPX), "remotion", "render", "src/index.ts", "Main", str(out_mp4),
        f"--props={props}",
        "--log=error",
    ]
    # 预览模式：Remotion 输出按比例缩小（0.666667 -> 1920x1080 变 1280x720）
    if scale and abs(scale - 1.0) > 1e-6:
        # 不能用 :g（会把 0.6666666666666666 截成 0.666667，1080*=720.00036 非整数报错）
        cmd.append(f"--scale={scale!r}")
    if browser and browser.exists():
        cmd.append(f"--browser-executable={browser}")
    log("[render] " + " ".join(cmd[:6]) + " ...")
    # 云上容器缺 libnspr4.so 等系统库，但 DSW 动态库目录里自带；Remotion 自带的
    # chrome-headless-shell 不会自动找它，渲染会报 "error while loading shared libraries"。
    # 这里统一把存在该目录的话补进 LD_LIBRARY_PATH（不依赖外部 shell 环境）。
    env = os.environ.copy()
    _dsw_lib = os.environ.get("AV_BROWSER_LIB_DIR") or "/etc/dsw/runtime/dynamic_libs/lib"
    if os.path.isdir(_dsw_lib):
        _cur = [x for x in env.get("LD_LIBRARY_PATH", "").split(":") if x]
        if _dsw_lib not in _cur:
            env["LD_LIBRARY_PATH"] = ":".join([_dsw_lib] + _cur)
    r = subprocess.run(cmd, cwd=str(ROOT), env=env)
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
        if not str(c.get("text") or "").strip():
            continue  # 无台词的动作/反应/空镜不产生空字幕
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


def default_sub_font() -> str:
    """Linux 容器通常没有微软雅黑，libass 会回退到难看的字体；用系统实装的中文字体。"""
    if sys.platform == "win32":
        return "Microsoft YaHei"
    try:
        out = subprocess.run(["fc-match", "-f", "%{family}", ":lang=zh"],
                             capture_output=True, text=True, timeout=5).stdout.strip()
        if out:
            return out.split(",")[0]
    except Exception:
        pass
    return "WenQuanYi Zen Hei"


def _srt_to_ass(srt: Path, ass: Path, style_line: str):
    """把 SRT 转成带固定 PlayRes(1920x1080) 的 ASS。
    直接让 libass 吃 SRT 时默认 PlayRes 是 384x288，FontSize=40 / MarginV=76
    会被放大约 3.75 倍（720p 预览里字幕巨大且上浮盖住脸）。"""
    def _t(x):
        h, m, rest = x.strip().split(":")
        sec, ms = rest.replace(".", ",").split(",")
        cs = int(round(int(ms) / 10.0))
        if cs >= 100:
            cs = 99
        return f"{int(h)}:{int(m):02d}:{int(sec):02d}.{cs:02d}"

    raw = srt.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    events = []
    for blk in re.split(r"\n\s*\n", raw.strip()):
        lines = [l for l in blk.split("\n") if l.strip()]
        ti = next((i for i, l in enumerate(lines) if "-->" in l), -1)
        if ti < 0 or ti + 1 >= len(lines):
            continue
        a, b = lines[ti].split("-->", 1)
        text = "\\N".join(l.strip() for l in lines[ti + 1:])
        text = text.replace("{", "（").replace("}", "）")
        events.append(f"Dialogue: 0,{_t(a)},{_t(b)},Default,,0,0,0,,{text}")
    ass.write_text(
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\n"
        "ScaledBorderAndShadow: yes\nWrapStyle: 2\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, "
        "Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: Default," + style_line + "\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        + "\n".join(events) + "\n",
        encoding="utf-8",
    )


def burn(video: Path, srt: Path, out: Path, cfg: dict):
    sub = cfg["subtitle"]
    fs = sub["font_size"]
    mv = sub["margin_v"]
    box = sub.get("box", False)
    font = sub.get("font") or default_sub_font()
    outline = int(sub.get("outline", 3))
    if box:
        style = (
            f"{font},{fs},&H00FFFFFF,&H000000FF,&H00000000,&H73000000,"
            f"-1,0,0,0,100,100,0,0,4,0,0,2,10,10,{mv},1"
        )
    else:
        # 短剧成片字幕：粗体白字 + 黑描边，无底框（参考红果漫剧）
        # 样式数值按 1080p 设计（40 号 / MarginV 76），靠 PlayRes 自动缩放到预览 720p
        style = (
            f"{font},{fs},&H00FFFFFF,&H000000FF,&H00000000,&H00000000,"
            f"-1,0,0,0,100,100,0,0,1,{outline},1,2,10,10,{mv},1"
        )
    ass = srt.with_suffix(".ass")
    _srt_to_ass(srt, ass, style)
    tmp = out.with_suffix(".tmp.mp4")
    cmd = [
        str(FFMPEG), "-y", "-i", str(video),
        "-vf",
        f"subtitles={ass.name}",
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
    ap.add_argument("--scale", type=float, default=1.0,
                    help="Remotion 输出缩放，预览用 0.666667（1920x1080 -> 1280x720）")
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
        render(props, raw, Path(args.browser), args.scale)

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
            # Windows 上可选的外部强制对齐环境；Linux 没有就退回按 cues 写 SRT
            _up = os.environ.get("USERPROFILE")
            AWSPY = (Path(_up) / ".openclaw/workspace/skills/skill-video-subtitles"
                     "/.venv/Scripts/python.exe") if _up else None
            if AWSPY and AWSPY.exists():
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
