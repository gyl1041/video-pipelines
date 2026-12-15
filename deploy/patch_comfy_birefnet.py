#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""给 ComfyUI 打 BiRefNet_lite 架构补丁（幂等）。

BiRefNet_lite 使用 swin_v1_t 骨干（embed_dim=96 / depths=[2,2,6,2] / window=7），
上游 ComfyUI 的 BiRefNet 只认 base 版（embed_dim=192 / window=12），直接加载会报错。
本脚本给 `comfy/background_removal/birefnet.py` 增加 `lite` 分支，并在
`comfy/bg_removal_model.py` 按权重 shape 自动检测 lite。

用法：python deploy/patch_comfy_birefnet.py [--comfy-dir /path/ComfyUI]
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

OLD_INIT = '''class BiRefNet(nn.Module):
    def __init__(self, dtype=None, device=None, operations=None):
        super(BiRefNet, self).__init__()
        self.bb = SwinTransformer(embed_dim=192, depths=[2, 2, 18, 2], num_heads=[6, 12, 24, 48], window_size=12, device=device, dtype=dtype, operations=operations)

        channels = [1536, 768, 384, 192]
'''

NEW_INIT = '''class BiRefNet(nn.Module):
    def __init__(self, dtype=None, device=None, operations=None, lite=False):
        super(BiRefNet, self).__init__()
        if lite:
            # BiRefNet_lite uses the swin_v1_t backbone (embed 96, depths [2,2,6,2], window 7)
            self.bb = SwinTransformer(embed_dim=96, depths=[2, 2, 6, 2], num_heads=[3, 6, 12, 24], window_size=7, device=device, dtype=dtype, operations=operations)
            channels = [768, 384, 192, 96]
        else:
            self.bb = SwinTransformer(embed_dim=192, depths=[2, 2, 18, 2], num_heads=[6, 12, 24, 48], window_size=12, device=device, dtype=dtype, operations=operations)
            channels = [1536, 768, 384, 192]
'''

OLD_CXT = '                ][-len(CXT):],'
NEW_CXT = '                ][-len(self.cxt):],'

OLD_DETECT = '''    if "bb.layers.1.blocks.0.attn.relative_position_index" in sd:
        bg_model = BackgroundRemovalModel(comfy.background_removal.birefnet.BiRefNet, [torch.float32], fast_disk=fast_disk)'''
NEW_DETECT = '''    if "bb.layers.1.blocks.0.attn.relative_position_index" in sd:
        lite = "bb.patch_embed.proj.weight" in sd and sd["bb.patch_embed.proj.weight"].shape[0] == 96
        bg_model = BackgroundRemovalModel(comfy.background_removal.birefnet.BiRefNet, [torch.float32], fast_disk=fast_disk, lite=lite)'''


def patch_file(path: Path, replacements: list[tuple[str, str]], marker: str) -> tuple[bool, str]:
    if not path.is_file():
        return False, f"文件不存在: {path}"
    txt = path.read_text(encoding="utf-8")
    if marker in txt:
        return True, "已是补丁后版本（跳过）"
    changed = 0
    for old, new in replacements:
        if old not in txt:
            return False, f"未找到待补丁片段（ComfyUI 版本可能变化）: {path.name}"
        txt = txt.replace(old, new, 1)
        changed += 1
    path.write_text(txt, encoding="utf-8")
    return True, f"已打补丁（{changed} 处）"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--comfy-dir", default=os.environ.get("COMFY_DIR", "/mnt/workspace/ComfyUI/ComfyUI"))
    args = ap.parse_args()
    root = Path(args.comfy_dir)
    ok1, m1 = patch_file(
        root / "comfy" / "background_removal" / "birefnet.py",
        [(OLD_INIT, NEW_INIT), (OLD_CXT, NEW_CXT)],
        "def __init__(self, dtype=None, device=None, operations=None, lite=False):",
    )
    ok2, m2 = patch_file(
        root / "comfy" / "bg_removal_model.py",
        [(OLD_DETECT, NEW_DETECT)],
        'lite = "bb.patch_embed.proj.weight" in sd',
    )
    print(f"[birefnet] {m1}")
    print(f"[bg_removal_model] {m2}")
    if not (ok1 and ok2):
        print("[fail] BiRefNet_lite 补丁未完整应用；请检查 ComfyUI 版本", file=sys.stderr)
        return 2
    print("[ok] ComfyUI BiRefNet_lite 补丁就绪")
    return 0


if __name__ == "__main__":
    sys.exit(main())
