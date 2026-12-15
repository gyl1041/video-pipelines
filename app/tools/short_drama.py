#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
短视频流水线入口（P6 · jimeng_pro，唯一短视频/短剧流程）。

旧的 P4 short_drama（shots.json 横屏）与 P5 drama_anime 独立入口已移除，
不再保留旧流程分支；短视频一律走 P6：
  script.json + bible -> storyboard.json -> 音频先行 -> 竖屏 plates/关键帧/i2v/口型
  -> edit（卡点/调色/字幕/混音/归档）-> pro_qc 专项 QC。

用法:
  python app/tools/short_drama.py <ep_dir|script.json|storyboard.json> [--stage ...]
  python app/tools/short_drama.py <ep_dir>/storyboard.json --stage all
  python app/tools/short_drama.py <ep_dir>/storyboard.json --from edit
  python app/tools/short_drama.py <ep_dir>/storyboard.json --stage stills --only 1,3 --force
  # 兼容显式写法 --mode jimeng_pro（默认即为 jimeng_pro）
"""
import argparse
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
TOOLS = ROOT / "tools"


def log(m):
    print(f"[shortdrama {time.strftime('%H:%M:%S')}] {m}", flush=True)


def run(script, *args, **kw):
    cmd = [sys.executable, str(TOOLS / script), *[str(a) for a in args]]
    log("RUN " + " ".join(cmd))
    return subprocess.run(cmd, check=kw.pop("check", True), **kw)


JIMENG_PRO_STAGES = ["script", "audio", "plates", "stills", "i2v", "dc", "lipsync", "edit", "qc"]
PRO_EXTRA_STAGE_ALIASES = {
    "tts": "audio", "render": "edit", "sfx": "audio",
}


def _resolve_pro_target(target):
    p = Path(target).resolve()
    if p.is_file():
        if p.name in ("shots.json", "video.json") or not p.name.endswith(".json"):
            raise SystemExit(
                "[err] 旧 P4/P5 短剧流程已移除；短视频请使用 P6 的 "
                "storyboard.json / script.json / ep 目录（先 pro_template init 或准备 script.json）"
            )
        if p.name not in ("script.json", "storyboard.json"):
            raise SystemExit(
                f"[err] P6 只接受 ep 目录、script.json 或 storyboard.json，收到: {p.name}"
            )
        ep_dir = p.parent
        custom_script = str(p) if p.name == "script.json" else ""
    else:
        ep_dir = p
        custom_script = ""
    if not ep_dir.is_dir():
        raise SystemExit(f"[err] 找不到目录: {ep_dir}")
    return ep_dir, custom_script


def run_jimeng_pro(target, stage="all", only="", force=False, start_from="", script_arg=""):
    """P6 jimeng_pro 专业竖屏短视频流程（音频先行 → 反向分镜 → 出图/动态 → 剪辑 → 专项 QC）。"""
    ep_dir, custom_script = _resolve_pro_target(target)
    script_arg = script_arg or custom_script
    st = PRO_EXTRA_STAGE_ALIASES.get(stage, stage)
    if st == "all":
        stages = list(JIMENG_PRO_STAGES)
    elif st in JIMENG_PRO_STAGES:
        stages = [st]
    else:
        raise SystemExit(f"[err] 短视频只支持 P6 阶段，可选: all, {', '.join(JIMENG_PRO_STAGES)}")
    if start_from:
        sf = PRO_EXTRA_STAGE_ALIASES.get(start_from, start_from)
        if sf not in JIMENG_PRO_STAGES:
            raise SystemExit(f"[err] --from 未知阶段 {start_from}，可选: {', '.join(JIMENG_PRO_STAGES)}")
        stages = stages[stages.index(sf):]
    sb_path = ep_dir / "storyboard.json"
    log(f"[jimeng_pro] EP目录: {ep_dir}")
    log(f"[jimeng_pro] 阶段: {' -> '.join(stages)}")

    for s in stages:
        log(f"===== jimeng_pro 阶段 {s} =====")
        if s == "script":
            args = ["pro_script.py", str(ep_dir), "--compile", "--strict"]
            if script_arg:
                args += ["--script", script_arg]
            run(*args)
        elif s == "audio":
            if not sb_path.is_file():
                raise SystemExit(f"[jimeng_pro] 缺少 {sb_path}（先跑 script 阶段）")
            run("pro_audio.py", str(sb_path))
        elif s == "plates":
            if not sb_path.is_file():
                raise SystemExit(f"[jimeng_pro] 缺少 {sb_path}（先跑 script 阶段）")
            args = ["scene_plates.py", str(sb_path)]
            if force:
                args.append("--force")
            run(*args)
        elif s == "stills":
            if not sb_path.is_file():
                raise SystemExit(f"[jimeng_pro] 缺少 {sb_path}（先跑 script 阶段）")
            args = ["make_keyframes.py", str(sb_path)]
            if only:
                args += ["--only", only]
            if force:
                args.append("--force")
            run(*args)
        elif s == "i2v":
            if not sb_path.is_file():
                raise SystemExit(f"[jimeng_pro] 缺少 {sb_path}（先跑 script 阶段）")
            args = ["drama_i2v.py", str(sb_path)]
            if only:
                args += ["--only", only]
            if force:
                args.append("--force")
            run(*args)
        elif s == "dc":
            if not sb_path.is_file():
                raise SystemExit(f"[jimeng_pro] 缺少 {sb_path}（先跑 script 阶段）")
            args = ["dynamic_comic.py", str(sb_path)]
            if only:
                args += ["--only", only]
            if force:
                args.append("--force")
            run(*args)
        elif s == "lipsync":
            if not sb_path.is_file():
                raise SystemExit(f"[jimeng_pro] 缺少 {sb_path}（先跑 script 阶段）")
            args = ["lipsync.py", str(sb_path), "--mode", "drama_anime"]
            if only:
                args += ["--only", only]
            if force:
                args.append("--force")
            run(*args)
        elif s == "edit":
            if not sb_path.is_file():
                raise SystemExit(f"[jimeng_pro] 缺少 {sb_path}（先跑 script 阶段）")
            run("edit.py", str(sb_path))
        elif s == "qc":
            if not sb_path.is_file():
                raise SystemExit(f"[jimeng_pro] 缺少 {sb_path}（先跑 script 阶段）")
            args = ["pro_qc.py", str(sb_path)]
            run(*args)
    log(f"[jimeng_pro] 完成。成片: {ep_dir / 'out' / 'final.mp4'} · 报告: {ep_dir / 'out' / 'pro_qc_report.md'}")


def main():
    ap = argparse.ArgumentParser(description="P6 jimeng_pro 专业竖屏短视频流水线（唯一短视频入口）")
    ap.add_argument("target", help="ep 目录 / script.json / storyboard.json（P6 不再接受旧 shots.json）")
    ap.add_argument("--mode", choices=["jimeng_pro"], default="jimeng_pro",
                    help="短视频固定为 jimeng_pro（保留参数兼容显式 --mode jimeng_pro）")
    ap.add_argument("--script", default="", help="jimeng_pro：显式指定 script.json（默认 <ep>/script.json）")
    ap.add_argument("--from", dest="start_from", default="",
                    help="从指定阶段开始：script|audio|plates|stills|i2v|dc|lipsync|edit|qc")
    ap.add_argument("--stage", choices=["all", "script", "audio", "tts", "plates", "stills",
                                        "i2v", "dc", "lipsync", "edit", "render", "sfx", "qc"],
                    default="all", help="阶段；tts=audio，render=edit，sfx=audio")
    ap.add_argument("--only", default="", help="逗号分隔镜号，传 stills/i2v/dc/lipsync 局部重跑")
    ap.add_argument("--force", action="store_true", help="已有产物也重出")
    args = ap.parse_args()

    env_mode = os.environ.get("PIPELINE_MODE", "")
    if env_mode and env_mode != "jimeng_pro":
        log(f"忽略旧 PIPELINE_MODE={env_mode!r}：短视频固定使用 P6 jimeng_pro")
    run_jimeng_pro(args.target, stage=args.stage, only=args.only, force=args.force,
                   start_from=args.start_from, script_arg=args.script)


if __name__ == "__main__":
    main()
