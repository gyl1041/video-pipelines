#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按清单下载模型（ModelScope 优先，国内快）。

    python deploy/fetch_models.py --list                 # 查看分组
    python deploy/fetch_models.py --group core           # 必需（约 40G）
    python deploy/fetch_models.py --group latentsync16   # 512 口型（约 5G）
    python deploy/fetch_models.py --group llm            # Qwen3-30B-A3B-AWQ（约 17G）
    python deploy/fetch_models.py --group all            # 全量（约 60G）
    python deploy/fetch_models.py --group core --dry-run

依赖：pip install modelscope
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

MODELS = Path("/models")

# group -> [(modelscope repo_id, 目标子目录, 说明)]
GROUPS: dict[str, list[tuple[str, str, str]]] = {
    "core": [
        ("AI-ModelScope/Juggernaut-XL", "comfyui/checkpoints", "SDXL 写实底模 7G"),
        ("h94/IP-Adapter-FaceID", "comfyui/ipadapter", "FaceID PlusV2"),
        # Wan2.2 的精确文件清单见 deploy/models.manifest（推荐 fetch_models_ms.sh）
        ("Comfy-Org/Wan_2.2_ComfyUI_repackaged", "comfyui", "Wan2.2 TI2V-5B/文本编码/VAE"),
        ("AI-ModelScope/Real-ESRGAN", "comfyui/upscale_models", "超分"),
        ("AI-ModelScope/GFPGAN", "GFPGAN", "磨皮"),
        ("ByteDance/LatentSync-1.5", "LatentSync", "口型 1.5（256）"),
    ],
    "latentsync16": [
        ("ByteDance/LatentSync-1.6", "LatentSync", "口型 1.6（512，需 ≥18G）"),
    ],
    "llm": [
        ("Qwen/Qwen3-30B-A3B-Instruct-AWQ", "llm/Qwen3-30B-A3B-Instruct-AWQ", "LLM 17G"),
    ],
    "wan22": [
        ("Comfy-Org/Wan_2.2_ComfyUI_repackaged", "comfyui", "Wan2.2 TI2V-5B（同 core；推荐 models.manifest）"),
    ],
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", default="", help="core | latentsync16 | llm | wan22 | all")
    ap.add_argument("--root", default=str(MODELS))
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    root = Path(args.root)

    if args.list or not args.group:
        print("可用分组：")
        for g, items in GROUPS.items():
            print(f"\n[{g}]  {len(items)} 项")
            for rid, dst, note in items:
                print(f"    {rid:<58} -> {dst:<28} {note}")
        return 0

    groups = list(GROUPS) if args.group == "all" else [args.group]
    bad = [g for g in groups if g not in GROUPS]
    if bad:
        raise SystemExit(f"[err] 未知分组: {bad}；用 --list 查看")

    if args.dry_run:
        for g in groups:
            for rid, dst, note in GROUPS[g]:
                print(f"[dry] {rid} -> {root / dst}  ({note})")
        return 0

    try:
        from modelscope import snapshot_download
    except ImportError:
        raise SystemExit("[err] 缺 modelscope：pip install modelscope")

    for g in groups:
        print(f"\n===== 分组 {g} =====")
        for rid, dst, note in GROUPS[g]:
            target = root / dst
            target.mkdir(parents=True, exist_ok=True)
            print(f"[dl] {rid}  ({note})  -> {target}")
            try:
                p = snapshot_download(rid, cache_dir=str(target / ".cache"))
                print(f"     ok: {p}")
            except Exception as e:  # noqa: BLE001
                print(f"     FAIL: {e}\n     可改用 HF: HF_ENDPOINT=https://hf-mirror.com huggingface-cli download {rid} --local-dir {target}")
    print("\n完成。注意：ModelScope 的目录结构可能和 ComfyUI 期望不同，"
          "下载后按 deploy/models.manifest 把文件挪到对应子目录。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
