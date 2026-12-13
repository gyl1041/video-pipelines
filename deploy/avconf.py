"""统一运行时配置（Linux / Windows 通用）。

原则：所有工具从这里取路径，禁止再硬编码 E:\ 或 D:\。
环境变量优先，缺省值按 Linux 容器布局给。

用法（工具内部）：
    import sys, os
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "deploy"))
    from avconf import ROOT, DATA, MODELS, ffmpeg, ffprobe, comfy_url
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path


def _p(key: str, default: str) -> Path:
    return Path(os.environ.get(key, default)).expanduser().resolve()


# ---------- 目录 ----------
# 代码根：Remotion 引擎目录（含 src/ public/ projects/ package.json）
ROOT = _p("AUTOVIDEO_ROOT", str(Path(__file__).resolve().parent.parent))
# 产物根：项目、成片、临时（建议挂独立数据盘）
DATA = _p("AV_DATA", str(ROOT / "projects"))
MODELS = _p("AV_MODELS", "/models")
SCRATCH = _p("AV_SCRATCH", str(DATA / "_scratch"))

# ---------- ComfyUI ----------
COMFY_DIR = _p("COMFY_DIR", "/opt/ComfyUI/ComfyUI")
COMFY_URL = os.environ.get("COMFY_URL", "http://127.0.0.1:8188")
COMFY_PY = os.environ.get("COMFY_PY", "")  # 空 = 当前解释器

# ---------- LatentSync ----------
LAT_ROOT = _p("LAT_ROOT", "/opt/LatentSync")
LAT_PY = os.environ.get("LAT_PY", "")
LAT_WORK = _p("LAT_WORK", str(SCRATCH / "ls_work"))
# 1.5 = 256 人脸（8G 可跑）；1.6 = 512 人脸（需 18-20G，云上推荐）
LAT_CONFIG = os.environ.get("LAT_CONFIG", "configs/unet/stage2_512.yaml")
LAT_CKPT = os.environ.get("LAT_CKPT", "checkpoints/latentsync_unet_1.6.pt")
LAT_RESOLUTION = int(os.environ.get("LAT_RESOLUTION", "512"))

# ---------- LLM（vLLM OpenAI 兼容） ----------
LLM_BASE = os.environ.get("LLM_BASE", "http://127.0.0.1:8000/v1")
LLM_MODEL = os.environ.get("LLM_MODEL", "Qwen3-30B-A3B-Instruct-AWQ")
LLM_KEY = os.environ.get("LLM_KEY", "sk-local-0000")

# ---------- 可执行文件 ----------
def ffmpeg() -> str:
    return os.environ.get("FFMPEG") or shutil.which("ffmpeg") or "ffmpeg"


def ffprobe() -> str:
    return os.environ.get("FFPROBE") or shutil.which("ffprobe") or "ffprobe"


def comfy_python() -> str:
    import sys
    return COMFY_PY or sys.executable


def lat_python() -> str:
    import sys
    if LAT_PY:
        return LAT_PY
    cand = LAT_ROOT / ".venv" / "bin" / "python"
    return str(cand) if cand.exists() else sys.executable


def ensure_dirs() -> None:
    for d in (DATA, SCRATCH, LAT_WORK):
        d.mkdir(parents=True, exist_ok=True)


def summary() -> str:
    rows = [
        ("AUTOVIDEO_ROOT", ROOT),
        ("AV_DATA", DATA),
        ("AV_MODELS", MODELS),
        ("AV_SCRATCH", SCRATCH),
        ("COMFY_DIR", COMFY_DIR),
        ("COMFY_URL", COMFY_URL),
        ("LAT_ROOT", LAT_ROOT),
        ("LAT_CONFIG", LAT_CONFIG),
        ("LAT_CKPT", LAT_CKPT),
        ("LAT_RESOLUTION", LAT_RESOLUTION),
        ("LLM_BASE", LLM_BASE),
        ("LLM_MODEL", LLM_MODEL),
        ("ffmpeg", ffmpeg()),
        ("ffprobe", ffprobe()),
        ("comfy_python", comfy_python()),
        ("lat_python", lat_python()),
    ]
    w = max(len(k) for k, _ in rows)
    return "\n".join(f"  {k:<{w}} = {v}" for k, v in rows)


if __name__ == "__main__":
    print("[avconf] 运行时配置")
    print(summary())
