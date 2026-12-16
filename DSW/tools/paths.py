# -*- coding: utf-8 -*-
"""Central path/config resolver for all tools.

Resolution order for each value:  env var  >  <repo>/config.json  >  auto-detect  >  default.
Edit config.json (see config.example.json) or set env vars to point at your installs.
"""
import json
import os
import shutil
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent      # .../app
REPO = APP.parent                                  # repo root (has config.json)

_cfg = {}
_cfg_path = REPO / "config.json"
if _cfg_path.exists():
    try:
        _cfg = json.loads(_cfg_path.read_text(encoding="utf-8"))
    except Exception:
        _cfg = {}


def _pick(env, key, names, win_default, home_default=None):
    """env var > config.json > PATH lookup (names) > win_default(if exists) > home_default > names[0]."""
    v = os.environ.get(env) or _cfg.get(key)
    if v:
        return v
    for n in names:
        w = shutil.which(n)
        if w:
            return w
    if win_default and Path(win_default).exists():
        return win_default
    if home_default:
        return str(Path.home() / home_default)
    return names[0] if names else ""


def _path(env, key, names, win_default, home_default=None):
    return Path(_pick(env, key, names, win_default, home_default))


ROOT = APP
PYTHON = Path(sys.executable)

FFMPEG = _path("FFMPEG_BIN", "ffmpeg", ["ffmpeg", "ffmpeg.exe"],
               (os.environ.get("FFMPEG") or "ffmpeg"))
FFPROBE = _path("FFPROBE_BIN", "ffprobe", ["ffprobe", "ffprobe.exe"],
                (os.environ.get("FFPROBE") or "ffprobe"))
NPX = _path("NPX_BIN", "npx", ["npx.cmd", "npx"], r"D:\node-v24.11.1-win-x64\npx.cmd")

# Browser for Remotion (optional). Missing -> Remotion downloads its own headless Chrome.
_br = _pick("BROWSER_BIN", "browser", [], "")
if not _br:
    for c in [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files\Google\Chrome\Application\chrome.exe"]:
        if Path(c).exists():
            _br = c
            break
BROWSER = Path(_br) if _br else Path("/__no_browser__")

# SD WebUI (A1111) ------------------------------------------------------
SD_HOME = _path("SD_HOME", "sd_home", [], r"E:\sd-webui-aki-v4.10", "sd-webui")
SD_PY = SD_HOME / "python" / "python.exe"
SD_HOST = _cfg.get("sd_host") or os.environ.get("SD_HOST") or "http://127.0.0.1:7860"

# ComfyUI --------------------------------------------------------------
COMFY_ROOT = _path("COMFY_ROOT", "comfy_root", [], os.environ.get("COMFY_DIR", "/opt/ComfyUI/ComfyUI"), "ComfyUI")
COMFY_PY = _path("COMFY_PY", "comfy_py", [],
                 (os.environ.get("COMFY_PY") or sys.executable))
if not COMFY_PY.exists():
    COMFY_PY = PYTHON
COMFY_URL = _cfg.get("comfy_url") or os.environ.get("COMFY_URL") or "http://127.0.0.1:8188"

# GPT-SoVITS -----------------------------------------------------------
TTS_HOME = _path("TTS_HOME", "tts_home", [], r"E:\LQD2.2.8\TTS\GPT-SoVITS", "GPT-SoVITS")
TTS_PY = TTS_HOME / "runtime" / "python.exe"
if not TTS_PY.exists():
    TTS_PY = PYTHON
TTS_HOST = _cfg.get("tts_host") or os.environ.get("TTS_HOST") or "http://127.0.0.1:16860"

# IndexTTS -------------------------------------------------------------
INDEX_HOME = _path("INDEX_HOME", "index_home", [], r"E:\IndexTTS", "IndexTTS")
INDEX_PY = INDEX_HOME / ".venv" / "Scripts" / "python.exe"
if not INDEX_PY.exists():
    INDEX_PY = PYTHON
INDEX_HOST = _cfg.get("index_host") or os.environ.get("INDEX_HOST") or "http://127.0.0.1:16861"

# MuseTalk (口型同步, optional) -----------------------------------------
# lipsync.py 用：MuseTalk 自带 venv 和 app/ 目录，和主 Python 是两套环境。
MUSE_HOME = _path("MUSETALK_HOME", "musetalk_home", [], r"D:\MuseTalk", "MuseTalk")
MUSE_APP = MUSE_HOME / "app"
MUSE_PY = MUSE_HOME / "venv" / "Scripts" / "python.exe"
if not MUSE_PY.exists():
    MUSE_PY = MUSE_HOME / "venv" / "bin" / "python"
if not MUSE_PY.exists():
    MUSE_PY = PYTHON

# skill dir for whiteboard animation (optional)
WB_SKILL = Path(os.environ.get("WB_SKILL", str(Path.home() / ".openclaw/workspace/skills/srt-whiteboard-animation")))


def dump():
    for k in ["FFMPEG", "FFPROBE", "NPX", "BROWSER", "SD_HOME", "SD_HOST",
              "COMFY_ROOT", "COMFY_PY", "COMFY_URL", "TTS_HOME", "TTS_PY", "TTS_HOST",
              "INDEX_HOME", "INDEX_PY", "INDEX_HOST",
              "MUSE_HOME", "MUSE_APP", "MUSE_PY", "PYTHON"]:
        print(f"{k:12} = {globals()[k]}")


if __name__ == "__main__":
    dump()
