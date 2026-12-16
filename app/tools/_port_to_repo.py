# -*- coding: utf-8 -*-
"""把 E:\AI\engines\autovideo 的流水线改动移植进 github 仓库 video-pipelines/app（便携版，用 paths.py）。

规则：开发版（本机）写死绝对路径，仓库版一律走 `paths.py` 解析，
所以这里只做**文本替换**，不手写第二份逻辑——避免两边代码越改越不像。
替换完还会扫一遍残留的写死路径，有残留就直接报错不落库。

用法:
  python D:\\APP\\python\\python.exe tools\\_port_to_repo.py --check   # 只看哪些文件有差异
  python D:\\APP\\python\\python.exe tools\\_port_to_repo.py          # 落库
（别用 py 启动器，本机 py.exe 跑带 shebang 的脚本会静默 exit 49）
"""
import io
import os
import shutil
import sys
from pathlib import Path

DEV = Path(r"E:\AI\engines\autovideo")
REPO = Path(r"C:\Users\Lenovo\github\video-pipelines")
APPT = REPO / "app" / "tools"
VEND = APPT / "_vendor"
VEND.mkdir(parents=True, exist_ok=True)

# 插件/共享代码在开发机上是兄弟目录，仓库里统一塞进 _vendor/
WHITEBOARD_INS = (
    '_here = __import__("os").path.dirname(__import__("os").path.abspath(__file__))\n'
    'sys.path.insert(0, __import__("os").path.join(_here, "_vendor"))'
)

# make_video.py 的表头整块替换（它比别的工具多 WB / EDGE / NPX 三个常量）
DEV_MV_HEAD = '''ROOT = Path(r"E:\\AI\\engines\\autovideo")
WB = Path(r"E:\\whiteboard")
FFMPEG = Path(r"E:\\ffmpeg-5.1.2-essentials_build\\bin\\ffmpeg.exe")
FFPROBE = Path(r"E:\\ffmpeg-5.1.2-essentials_build\\bin\\ffprobe.exe")
EDGE = Path(r"C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe")
NPX = Path(r"D:\\node-v24.11.1-win-x64\\npx.cmd")'''

REPO_MV_HEAD = '''ROOT = Path(__file__).resolve().parent.parent
import paths as _paths
WB = Path(__file__).resolve().parent / "_vendor"
FFMPEG = _paths.FFMPEG
FFPROBE = _paths.FFPROBE
EDGE = _paths.BROWSER
NPX = _paths.NPX'''

# 通用替换：开发机绝对路径 -> paths.py / _vendor
SUBS = [
    ('ROOT = Path(r"E:\\AI\\engines\\autovideo")', 'ROOT = Path(__file__).resolve().parent.parent'),
    ('sys.path.insert(0, r"E:\\whiteboard")', WHITEBOARD_INS),
    ('sys.path.insert(0, r"E:\\ComfyUI")', WHITEBOARD_INS),
    ('COMFY_ROOT = r"E:\\ComfyUI\\ComfyUI"', 'COMFY_ROOT = str(__import__("paths").COMFY_ROOT)'),
    ('COMFY_ROOT = Path(r"E:\\ComfyUI\\ComfyUI")', 'COMFY_ROOT = Path(__import__("paths").COMFY_ROOT)'),
    ('COMFY_PY = r"D:\\APP\\python312\\python.exe"', 'COMFY_PY = str(__import__("paths").COMFY_PY)'),
    ('FFMPEG = r"E:\\ffmpeg-5.1.2-essentials_build\\bin\\ffmpeg.exe"',
     'FFMPEG = str(__import__("paths").FFMPEG)'),
    ('FFMPEG = Path(r"E:\\ffmpeg-5.1.2-essentials_build\\bin\\ffmpeg.exe")',
     'FFMPEG = __import__("paths").FFMPEG'),
    ('FFPROBE = Path(r"E:\\ffmpeg-5.1.2-essentials_build\\bin\\ffprobe.exe")',
     'FFPROBE = __import__("paths").FFPROBE'),
    ('MUSE = Path(r"D:\\MuseTalk\\app")', 'MUSE = Path(__import__("paths").MUSE_APP)'),
    ('MUSE_PY = Path(r"D:\\MuseTalk\\venv\\Scripts\\python.exe")',
     'MUSE_PY = Path(__import__("paths").MUSE_PY)'),
    # align_srt.py 自己按绝对路径加载 make_video.py 取 split_cue()，仓库里要改成同目录相对
    ('Path(r"E:\\AI\\engines\\autovideo\\tools\\make_video.py")',
     'Path(__file__).resolve().parent / "make_video.py"'),
]

# 本轮真正改过 / 新增的工具（其余保持仓库原样，避免把旧逻辑冲回去）
TOOLS = [
    ("sd_gen.py", False),
    ("sd_charref.py", False),
    ("short_split.py", False),
    ("tts_multi.py", False),
    ("i2v_gen.py", False),
    ("short_drama.py", False),
    ("lipsync.py", False),
    ("upscale.py", False),
    ("make_video.py", True),
    ("align_srt.py", False),
]

BAD = ("E:\\AI\\engines\\autovideo", "E:\\whiteboard", "E:\\ComfyUI", "D:\\MuseTalk",
       "ffmpeg-5.1.2", "node-v24.11.1", "python312")


def rd(p):
    return io.open(p, encoding="utf-8").read()


def wr(p, s):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    io.open(p, "w", encoding="utf-8", newline="\n").write(s)


def ported_text(name, has_dev_head):
    s = rd(DEV / "tools" / name)
    if has_dev_head:
        if DEV_MV_HEAD not in s:
            raise SystemExit(f"[err] {name} 表头不是预期形状，替换会静默失效，先看文件")
        s = s.replace(DEV_MV_HEAD, REPO_MV_HEAD)
    for a, b in SUBS:
        s = s.replace(a, b)
    left = [ln for ln in s.splitlines() if any(bad in ln for bad in BAD)]
    if left:
        raise SystemExit(f"[err] {name} 仍有写死路径，未落库：\n" + "\n".join(left[:8]))
    return s


def main():
    check = "--check" in sys.argv
    drift = []
    for name, head in TOOLS:
        s = ported_text(name, head)
        dst = APPT / name
        same = dst.exists() and rd(dst) == s
        if check:
            print(("SAME " if same else "DIFF ") + name)
            if not same:
                drift.append(name)
            continue
        wr(dst, s)
        print("port tool", name)
    if check:
        print("差异文件:", ", ".join(drift) if drift else "无")
        return

    # vendor: comfy_client + wan21_i2v（i2v_gen / wan21 依赖）
    s = rd(r"E:\ComfyUI\wan21_i2v.py").replace('sys.path.insert(0, r"E:\\ComfyUI")', WHITEBOARD_INS)
    wr(VEND / "wan21_i2v.py", s)
    print("vendor wan21_i2v.py")
    shutil.copyfile(r"E:\ComfyUI\comfy_client.py", VEND / "comfy_client.py")
    print("vendor comfy_client.py")

    shutil.copyfile(DEV / "tools" / "models.json", APPT / "models.json")
    print("sync models.json")

    # src（保证 ShotScene/MotionBg 的 clip 播放 + 跨切点/闪白）
    src_dst = REPO / "app" / "src"
    if src_dst.exists():
        shutil.rmtree(src_dst)
    shutil.copytree(DEV / "src", src_dst)
    print("sync app/src")

    docs = REPO / "docs"
    (docs / "skills").mkdir(parents=True, exist_ok=True)
    for sk in ["video-intro", "video-novel", "video-science", "video-shortdrama"]:
        sp = Path(os.path.expanduser("~")) / ".claude" / "skills" / sk / "SKILL.md"
        if sp.exists():
            shutil.copyfile(sp, docs / "skills" / f"{sk}.md")
            print("sync docs/skills", sk)
    shutil.copyfile(DEV / "PIPELINES.md", docs / "pipelines.md")
    shutil.copyfile(DEV / "PIPELINES.md", REPO / "app" / "PIPELINES.md")
    print("sync docs/pipelines.md + app/PIPELINES.md")
    shutil.copyfile(DEV / "INSTALL.md", REPO / "INSTALL.md")
    print("sync INSTALL.md")
    print("PORT_DONE")


if __name__ == "__main__":
    main()
