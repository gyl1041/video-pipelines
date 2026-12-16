"""Task-aware LLM routing for video pipelines (2026-12-16).

Priority: MiniMax M Plan (Go) via LiteLLM(:4000) -> DeepSeek official -> local.
Each task maps to a LiteLLM alias; LiteLLM's own fallback chain handles quota/outage.

Usage:
    from llm_router import find_llm
    base, key, model = find_llm("director")   # -> pipe-brain (MiniMax-M4)
    base, key, model = find_llm("extract")    # -> pipe-fast  (MiniMax DeepSeek-Flash)

Env overrides (highest priority):
    LLM_API_BASE + LLM_API_KEY (+ LLM_MODEL)  -> direct provider, bypass router
    LLM_FORCE_OFFICIAL=1                      -> skip LiteLLM, go DeepSeek official
"""
from __future__ import annotations
import os
import re
import socket
from pathlib import Path

LITELLM_BASE = os.environ.get("LITELLM_BASE", "http://127.0.0.1:4000/v1")
LITELLM_KEY = os.environ.get("LITELLM_KEY", "sk-local-4000")

# heavy reasoning tasks -> M4 ; light tasks -> DeepSeek-Flash (weekly-only quota)
TASK_MODELS = {
    "director": "pipe-brain",
    "storyboard": "pipe-brain",
    "script": "pipe-brain",
    "rewrite": "pipe-brain",
    "review": "pipe-brain",
    "plan": "pipe-brain",
    "extract": "pipe-fast",
    "classify": "pipe-fast",
    "summary": "pipe-fast",
    "tag": "pipe-fast",
    "copy": "pipe-fast",
    "qc": "pipe-fast",
    # explicit tier names
    "brain": "pipe-brain",
    "fast": "pipe-fast",
    "m4": "mm-m4",
    "m31flash": "mm-m31flash",
    "deepseek": "mm-deepseek",
}


def _deepseek_key() -> str:
    key = os.environ.get("DEEPSEEK_API_KEY")
    if key:
        return key
    for cand in (Path.home() / ".litellm" / ".env",
                 Path.home() / ".openclaw" / "workspace" / ".credentials" / "deepseek.txt"):
        try:
            if cand.is_file():
                t = cand.read_text(encoding="utf-8", errors="ignore")
                m = re.search(r"DEEPSEEK_API_KEY\s*=\s*(\S+)", t)
                if m:
                    return m.group(1).strip().strip('"').strip("'")
                if cand.suffix == ".txt":
                    return t.strip().splitlines()[0].strip()
        except Exception:
            pass
    return ""


def _port_open(host: str, port: int, timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


def find_llm(task: str = "director", default_model: str = "deepseek-chat"):
    """Return (base, key, model) for the given pipeline task."""
    base = os.environ.get("LLM_API_BASE")
    key = os.environ.get("LLM_API_KEY")
    model = os.environ.get("LLM_MODEL")
    if base and key:
        return base.rstrip("/"), key, model or default_model

    alias = TASK_MODELS.get(task, TASK_MODELS["director"])

    if not os.environ.get("LLM_FORCE_OFFICIAL") and _port_open("127.0.0.1", 4000):
        return LITELLM_BASE, LITELLM_KEY, alias

    dk = _deepseek_key()
    if dk:
        return "https://api.deepseek.com/v1", dk, model or "deepseek-flash"
    return None
