#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 Windows 版流水线工具改成 Linux 可运行（幂等）。

默认只检查（--check），确认无误再 --apply。
    python deploy/port_to_linux.py --check
    python deploy/port_to_linux.py --apply

做的事：
  1. ROOT = Path(r"E:\\AI\\engines\\autovideo")  -> 环境变量 AUTOVIDEO_ROOT / 脚本所在目录
  2. ffmpeg/ffprobe 绝对路径                    -> PATH 里的 ffmpeg/ffprobe（或 FFMPEG 环境变量）
  3. D:\\APP\\python312\\python.exe (ComfyUI)     -> COMFY_PY 环境变量 / 当前解释器
  4. D:\\node-...\\npx.cmd                        -> PATH 里的 npx（或 NPX 环境变量）
  5. MuseTalk / LatentSync 绝对路径              -> MUSE_ROOT / LAT_ROOT 环境变量
  6. 补 import os / sys（如缺）
剩下未匹配的 E:\\ / D:\\ 会列出来，人工处理。

每个被改动的文件会先备份成 <file>.bak.<时间戳>。
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent / "tools"

TS = time.strftime("%Y%m%d-%H%M%S")

# (名称, 正则, 替换, 需要的 import)
RULES = [
    (
        "ROOT",
        re.compile(r'^(\s*)ROOT\s*=\s*Path\(r"E:\\AI\\engines\\autovideo"\)\s*$', re.M),
        r'\1ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)',
        {"os"},
    ),
    (
        "FFMPEG",
        re.compile(r'^(\s*)FFMPEG\s*=\s*r"E:\\ffmpeg-5\.1\.2-essentials_build\\bin\\ffmpeg\.exe"\s*$', re.M),
        r'\1FFMPEG = os.environ.get("FFMPEG") or "ffmpeg"',
        {"os"},
    ),
    (
        "FFPROBE",
        re.compile(r'^(\s*)FFPROBE\s*=\s*r"E:\\ffmpeg-5\.1\.2-essentials_build\\bin\\ffprobe\.exe"\s*$', re.M),
        r'\1FFPROBE = os.environ.get("FFPROBE") or "ffprobe"',
        {"os"},
    ),
    (
        "FP",
        re.compile(r'^(\s*)FP\s*=\s*r"E:\\ffmpeg-5\.1\.2-essentials_build\\bin\\ffprobe\.exe"\s*$', re.M),
        r'\1FP = os.environ.get("FFPROBE") or "ffprobe"',
        {"os"},
    ),
    (
        "FF",
        re.compile(r'^(\s*)FF\s*=\s*r"E:\\ffmpeg-5\.1\.2-essentials_build\\bin\\ffmpeg\.exe"\s*$', re.M),
        r'\1FF = os.environ.get("FFMPEG") or "ffmpeg"',
        {"os"},
    ),
    (
        "COMFY_PY",
        re.compile(r'^(\s*)COMFY_PY\s*=\s*r"D:\\APP\\python312\\python\.exe"\s*$', re.M),
        r'\1COMFY_PY = os.environ.get("COMFY_PY") or sys.executable',
        {"os", "sys"},
    ),
    (
        "PY312",
        re.compile(r'^(\s*)PY312\s*=\s*r"D:\\APP\\python312\\python\.exe"\s*$', re.M),
        r'\1PY312 = os.environ.get("COMFY_PY") or sys.executable',
        {"os", "sys"},
    ),
    (
        "NPX",
        re.compile(r'^(\s*)NPX\s*=\s*Path\(r"D:\\node-v24\.11\.1-win-x64\\npx\.cmd"\)\s*$', re.M),
        r'\1NPX = Path(os.environ.get("NPX") or shutil.which("npx") or "npx")',
        {"os", "shutil"},
    ),
    (
        "COMFY_ROOT_STR",
        re.compile(r'r"E:\\ComfyUI\\ComfyUI"'),
        'os.environ.get("COMFY_DIR", "/opt/ComfyUI/ComfyUI")',
        {"os"},
    ),
    (
        "COMFY_ROOT_STR2",
        re.compile(r'r"E:\\ComfyUI"'),
        'os.environ.get("COMFY_ROOT", "/opt/ComfyUI")',
        {"os"},
    ),
    (
        "PY312_INLINE",
        re.compile(r'r"D:\\APP\\python312\\python\.exe"'),
        '(os.environ.get("COMFY_PY") or sys.executable)',
        {"os", "sys"},
    ),
    (
        "FFMPEG_INLINE",
        re.compile(r'r"E:\\ffmpeg-5\.1\.2-essentials_build\\bin\\ffmpeg\.exe"'),
        '(os.environ.get("FFMPEG") or "ffmpeg")',
        {"os"},
    ),
    (
        "FFPROBE_INLINE",
        re.compile(r'r"E:\\ffmpeg-5\.1\.2-essentials_build\\bin\\ffprobe\.exe"'),
        '(os.environ.get("FFPROBE") or "ffprobe")',
        {"os"},
    ),
    (
        "MUSE",
        re.compile(r'^(\s*)MUSE\s*=\s*Path\(r"D:\\MuseTalk\\app"\)\s*$', re.M),
        r'\1MUSE = Path(os.environ.get("MUSE_ROOT", "/opt/MuseTalk/app"))',
        {"os"},
    ),
    (
        "MUSE_PY",
        re.compile(r'^(\s*)MUSE_PY\s*=\s*Path\(r"D:\\MuseTalk\\venv\\Scripts\\python\.exe"\)\s*$', re.M),
        r'\1MUSE_PY = Path(os.environ.get("MUSE_PY", "/opt/MuseTalk/venv/bin/python"))',
        {"os"},
    ),
    (
        "LAT_ROOT",
        re.compile(r'^(\s*)LAT_ROOT\s*=\s*Path\(r"E:\\AI\\engines\\LatentSync"\)\s*$', re.M),
        r'\1LAT_ROOT = Path(os.environ.get("LAT_ROOT", "/opt/LatentSync"))',
        {"os"},
    ),
    (
        "LAT_PY",
        re.compile(r'^(\s*)LAT_PY\s*=\s*LAT_ROOT\s*/\s*"\.venv"\s*/\s*"Scripts"\s*/\s*"python\.exe"\s*$', re.M),
        r'\1LAT_PY = Path(os.environ.get("LAT_PY") or (LAT_ROOT / ".venv/bin/python"))',
        {"os"},
    ),
    (
        "LAT_WORK",
        re.compile(r'^(\s*)LAT_WORK\s*=\s*Path\(r"E:\\AI\\scratch\\ls_work"\)\s*$', re.M),
        r'\1LAT_WORK = Path(os.environ.get("LAT_WORK", "/tmp/ls_work"))',
        {"os"},
    ),
    (
        "ASCII_WORK",
        re.compile(r'^(\s*)ASCII_WORK\s*=\s*Path\(r"E:\\AI\\scratch\\mtwork"\)\s*$', re.M),
        r'\1ASCII_WORK = Path(os.environ.get("AV_SCRATCH", "/tmp/mtwork")) / "mtwork"',
        {"os"},
    ),
    (
        "PUBLIC",
        re.compile(r'^(\s*)PUBLIC\s*=\s*Path\(r"E:\\AI\\engines\\autovideo\\public"\)\s*$', re.M),
        r'\1PUBLIC = (Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)) / "public"',
        {"os"},
    ),
    (
        "FFMPEG_PATH",
        re.compile(r'^(\s*)FFMPEG\s*=\s*Path\(r"E:\\ffmpeg-5\.1\.2-essentials_build\\bin\\ffmpeg\.exe"\)\s*$', re.M),
        r'\1FFMPEG = Path(os.environ.get("FFMPEG") or "ffmpeg")',
        {"os"},
    ),
    (
        "MAKE_VIDEO_SPEC",
        re.compile(r'Path\(r"E:\\AI\\engines\\autovideo\\tools\\make_video\.py"\)'),
        '(Path(__file__).resolve().parent / "make_video.py")',
        set(),
    ),
    (
        "COMFY_IN",
        re.compile(r'Path\(r"E:\\ComfyUI\\ComfyUI\\input"\)'),
        '(Path(os.environ.get("COMFY_DIR", "/opt/ComfyUI/ComfyUI")) / "input")',
        {"os"},
    ),
    (
        "TOOLS_PATH",
        re.compile(r'sys\.path\.insert\(0,\s*r"E:\\AI\\pipelines\\autovideo\\tools"\)'),
        'sys.path.insert(0, str(Path(__file__).resolve().parent))',
        {"os", "sys"},
    ),
    (
        "AI_TOOLS_PATH",
        re.compile(r'sys\.path\.insert\(0,\s*r"E:\\AI\\tools"\)'),
        'sys.path.insert(0, os.environ.get("AI_TOOLS", str(Path(__file__).resolve().parent)))',
        {"os", "sys"},
    ),
    (
        "WHITEBOARD_PATH",
        re.compile(r'sys\.path\.insert\(0,\s*r"E:\\whiteboard"\)'),
        'sys.path.insert(0, os.environ.get("WHITEBOARD_ROOT", "/opt/whiteboard"))',
        {"os", "sys"},
    ),
    (
        "DECODE",
        re.compile(r'^(\s*)DECODE\s*=\s*r"E:\\ComfyUI\\decode_latent\.py"\s*$', re.M),
        r'\1DECODE = os.path.join(os.environ.get("COMFY_ROOT", "/opt/ComfyUI"), "decode_latent.py")',
        {"os"},
    ),
    (
        "SD_PY",
        re.compile(r'^(\s*)SD_PY\s*=\s*r"E:\\sd-webui-aki-v4\.10\\python\\python\.exe"', re.M),
        r'\1SD_PY = os.environ.get("SD_PY") or sys.executable',
        {"os", "sys"},
    ),
    (
        "GFPGAN_MODEL",
        re.compile(r'r"E:\\sd-webui-aki-v4\.10\\models\\GFPGAN\\GFPGANv1\.4\.pth"'),
        'os.environ.get("GFPGAN_PATH", "/opt/models/GFPGAN/GFPGANv1.4.pth")',
        {"os"},
    ),
    (
        "SFX_ASSETS",
        re.compile(r'r"E:\\AI\\assets\\sfx"'),
        '"/opt/assets/sfx"',
        set(),
    ),
    (
        "AV_ROOT_FALLBACK",
        re.compile(r'r"E:\\AI\\engines\\autovideo"'),
        '"/opt/autovideo"',
        set(),
    ),
    (
        "VOICE_OUT",
        re.compile(r'r"E:\\AI\\engines\\autovideo\\out\\voice-samples"'),
        '"/opt/autovideo/out/voice-samples"',
        set(),
    ),
]

LEFTOVER = re.compile(r'[rR]?["\']([A-Za-z]:\\\\)')


def has_import(text: str, mod: str) -> bool:
    return re.search(rf'^\s*import\s+{mod}\b', text, re.M) is not None


def add_import(text: str, mod: str) -> str:
    if has_import(text, mod):
        return text
    # 插到第一个 import 之前；没有 import 就插到 docstring/编码行之后
    m = re.search(r'^(import |from )', text, re.M)
    if m:
        return text[: m.start()] + f"import {mod}\n" + text[m.start():]
    lines = text.splitlines(True)
    idx = 0
    for i, ln in enumerate(lines[:6]):
        if ln.startswith("#!") or "coding" in ln or ln.startswith('"""') or ln.strip() == "":
            idx = i + 1
        else:
            break
    return "".join(lines[:idx]) + f"import {mod}\n" + "".join(lines[idx:])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真正写入（默认只检查）")
    ap.add_argument("--check", action="store_true", help="只检查（默认行为，可显式写）")
    ap.add_argument("--force", action="store_true", help="跳过单仓布局护栏（谨慎）")
    ap.add_argument("--tools", default=str(TOOLS), help="工具目录")
    args = ap.parse_args()

    tools = Path(args.tools)
    if not tools.exists():
        raise SystemExit(f"[err] 找不到工具目录: {tools}")

    # 安全护栏：Linux 单仓布局下 tools/ 的上级目录应含 package.json（Remotion 引擎根）。
    # Windows 上当前是分仓（tools 在 pipelines，引擎在 engines），直接打补丁会改坏路径。
    repo_root = tools.parent
    if not (repo_root / "package.json").exists() and not args.force:
        raise SystemExit(
            f"[err] 检测到 {repo_root} 下没有 package.json，说明这不是单仓布局。\n"
            f"      Windows 分仓环境请勿打补丁（会改坏路径）；请在 Linux 单仓里执行，\n"
            f"      或确认后加 --force。"
        )

    files = sorted(tools.glob("*.py"))
    changed, leftovers = [], []

    for f in files:
        if f.name.startswith("_"):
            continue
        src = f.read_text(encoding="utf-8")
        out = src
        hits = []
        need = set()
        for name, rx, rep, imps in RULES:
            out, n = rx.subn(rep, out)
            if n:
                hits.append(f"{name}×{n}")
                need |= imps
        if self_check := [m for m in LEFTOVER.finditer(out)]:
            leftovers.append((f, self_check))

        if hits:
            for mod in sorted(need):
                out = add_import(out, mod)
            changed.append((f, hits))

        if args.apply and out != src:
            bak = f.with_suffix(f".py.bak.{TS}")
            if not bak.exists():
                shutil.copy2(f, bak)
            f.write_text(out, encoding="utf-8", newline="\n")

    print(f"{'[APPLY]' if args.apply else '[CHECK]'} 扫描 {len(files)} 个脚本")
    for f, hits in changed:
        print(f"  ✎ {f.name:<24} {', '.join(hits)}")

    if leftovers:
        print("\n⚠ 仍有硬编码路径，需人工确认：")
        for f, ms in leftovers:
            for m in ms[:6]:
                line_no = f.read_text(encoding="utf-8")[: m.start()].count("\n") + 1
                print(f"  {f.name}:{line_no}: {m.group(0).strip()}")
    else:
        print("\n✅ 无残留硬编码路径")

    if not args.apply and changed:
        print("\n加上 --apply 写入（会生成 .bak 备份）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
