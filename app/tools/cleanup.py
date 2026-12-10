#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""资源清理：关闭残留的 GPT-SoVITS / IndexTTS / SD WebUI / Remotion(node) 进程，并报告显存。
用法: py tools\\cleanup.py
"""
import subprocess
import sys
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")
TTS = "http://127.0.0.1:16860/docs"
INDEX = "http://127.0.0.1:16861/health"
SD = "http://127.0.0.1:7860/sdapi/v1/options"


def alive(url):
    try:
        urllib.request.urlopen(url, timeout=2)
        return True
    except Exception:
        return False


def kill_matching(pattern):
    ps = (
        "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match '"
        + pattern
        + "' } | ForEach-Object { taskkill /PID $_.ProcessId /T /F | Out-Null; $_.ProcessId }"
    )
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       capture_output=True, text=True)
    ids = [x.strip() for x in r.stdout.splitlines() if x.strip().isdigit()]
    return ids


def main():
    print("[cleanup] TTS 在线:", alive(TTS), "| IndexTTS 在线:", alive(INDEX), "| SD 在线:", alive(SD))
    # 顺序：先停 TTS/IndexTTS，再停 SD，最后 Remotion
    for name, pat in (("GPT-SoVITS", "api\\.py"),
                      ("IndexTTS", "IndexTTS.*server\\.py"),
                      ("SD WebUI", "launch\\.py"),
                      ("ComfyUI", "ComfyUI.*main\\.py|main\\.py.*--port 8188"),
                      ("Remotion", "remotion render")):
        ids = kill_matching(pat)
        print(f"[cleanup] {name}: 结束 {len(ids)} 个进程 {ids}")
    try:
        smi = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total",
                              "--format=csv,noheader"], capture_output=True, text=True)
        print("[cleanup] GPU:", smi.stdout.strip() or "N/A", (smi.stderr or "").strip()[:80])
    except Exception as e:
        print("[cleanup] GPU 查询失败:", e)
    print("[cleanup] 完成（TTS 与 SD/IndexTTS 都必须错峰，勿并行）")


if __name__ == "__main__":
    main()
