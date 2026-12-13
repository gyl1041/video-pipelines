#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""环境自检：部署后先跑这个，确认缺什么。

    python deploy/check_env.py
退出码 0 = 全部通过；1 = 有阻塞项（标 ✗）。
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

OK, WARN, BAD = "[OK] ", "[WARN] ", "[FAIL] "
fails = 0


def row(flag: str, name: str, detail: str = "") -> None:
    global fails
    if flag == BAD:
        fails += 1
    print(f"  {flag}{name:<34} {detail}")


def run(cmd: list[str]) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
        return p.returncode, (p.stdout or p.stderr).strip()
    except Exception as e:  # noqa: BLE001
        return 1, str(e)


def main() -> int:
    print("=== 1. Python 与依赖 ===")
    row(OK, f"python {sys.version.split()[0]}", sys.executable)
    for mod in ["torch", "requests", "PIL", "numpy", "cv2"]:
        row(OK if importlib.util.find_spec(mod) else BAD, f"python 包 {mod}")

    print("\n=== 2. CUDA / GPU ===")
    rc, out = run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version",
                   "--format=csv,noheader"])
    if rc == 0 and out:
        for line in out.splitlines():
            row(OK, "GPU", line.strip())
        vram = 0
        try:
            vram = int(out.split(",")[1].strip().split()[0])
        except Exception:  # noqa: BLE001
            pass
        row(OK if vram >= 20000 else WARN, "显存", f"{vram} MiB（LatentSync 1.6 需 ≥18000）")
    else:
        row(BAD, "nvidia-smi", out[:80])

    rc, out = run([sys.executable, "-c",
                   "import torch;print(torch.__version__, torch.cuda.is_available(), torch.version.cuda)"])
    if rc == 0:
        tver, avail, cuda = out.split()
        row(OK if avail == "True" else BAD, "torch", f"{tver} cuda={cuda} available={avail}")
    else:
        row(BAD, "torch 导入失败", out[:80])

    print("\n=== 3. 外部程序 ===")
    for exe in ["ffmpeg", "ffprobe", "node", "npx", "git"]:
        p = os.environ.get("FFMPEG" if exe == "ffmpeg" else exe.upper() if exe == "ffprobe" else "")
        real = p or shutil.which(exe)
        row(OK if real else BAD, exe, str(real or "未找到"))

    print("\n=== 4. 目录与模型 ===")
    try:
        import avconf as c  # noqa: E402
        for label, p in [("AUTOVIDEO_ROOT", c.ROOT), ("AV_DATA", c.DATA),
                         ("AV_MODELS", c.MODELS), ("LAT_ROOT", c.LAT_ROOT)]:
            row(OK if Path(p).exists() else BAD, label, str(p))
        for label, p in [("package.json", c.ROOT / "package.json"),
                         ("src/index.ts", c.ROOT / "src" / "index.ts"),
                         ("LatentSync 配置", c.LAT_ROOT / c.LAT_CONFIG),
                         ("LatentSync 权重", c.LAT_ROOT / c.LAT_CKPT)]:
            row(OK if Path(p).exists() else BAD, label, str(p))
        if (c.LAT_ROOT / c.LAT_CKPT).exists():
            gb = (c.LAT_ROOT / c.LAT_CKPT).stat().st_size / 2**30
            row(OK if gb > 3 else WARN, "LatentSync 权重大小", f"{gb:.1f} GB")
    except Exception as e:  # noqa: BLE001
        row(BAD, "avconf 读取失败", str(e))

    print("\n=== 5. 服务连通 ===")
    try:
        import avconf as c  # noqa: E402
        import urllib.request
        for label, url in [("ComfyUI", c.COMFY_URL + "/system_stats"),
                           ("vLLM", c.LLM_BASE.rstrip("/") + "/models")]:
            try:
                with urllib.request.urlopen(url, timeout=5) as r:
                    row(OK if r.status == 200 else WARN, label, f"{url} -> {r.status}")
            except Exception as e:  # noqa: BLE001
                row(WARN, label, f"{url} 未就绪（按需启动可忽略）: {type(e).__name__}")
    except Exception:  # noqa: BLE001
        pass

    print("\n=== 6. 磁盘 ===")
    for p in ["/", "/data", "/models"]:
        if Path(p).exists():
            u = shutil.disk_usage(p)
            free = u.free / 2**30
            row(OK if free > 30 else WARN, f"{p} 剩余", f"{free:.0f} GB")

    print()
    if fails:
        print(f"❌ 有 {fails} 项阻塞，按上面 ✗ 逐项修。")
        return 1
    print("✅ 环境检查通过（! 为非阻塞提醒）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
