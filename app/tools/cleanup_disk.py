#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
磁盘清理：删掉历史项目生成的图片 / 视频 / 音频 / 中间帧，只留当前短剧《第九特区》。

⚠️ 默认 dry-run：只列清单和占用，不动文件。确认后加 --yes 才真删。

用法:
  D:/APP/python/python.exe tools/cleanup_disk.py            # 预览（安全）
  D:/APP/python/python.exe tools/cleanup_disk.py --yes      # 真删
  D:/APP/python/python.exe tools/cleanup_disk.py --yes --comfy-input   # 连 ComfyUI 上传缓存也删

保留规则（这一集人物要用到的）:
  projects/shortdrama/第九特区/**      当前短剧：series.json + ref 参考图 + source + ep01/out
  public/images/第九特区-ep01/**       当前 17 张关键帧
  public/clips/ep01/**                 当前 17 段动态片段
  node_modules / src / tools          代码与依赖

顺手保留（占用小或有价值）:
  老项目的 final*.mp4 / share*.mp4     成品成片，只清中间件（raw.mp4 / audio / 帧）
  _chk/*.py, _chk/logs/**              质检脚本和日志
  ComfyUI output/facerest/**           face_restore 可能正在跑，删了会中断
"""
import argparse
import os
import shutil
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
COMFY_OUT = Path(r"E:\ComfyUI\ComfyUI\output")
COMFY_IN = (Path(os.environ.get("COMFY_DIR", "/opt/ComfyUI/ComfyUI")) / "input")

CUR_SHOW = "第九特区"          # 当前短剧名：其余项目一律视为历史
CUR_IMG = "第九特区-ep01"      # public/images 下的当前关键帧目录
CUR_CLIPS = "ep01"             # public/clips 下的当前片段目录
KEEP_FILES = ("final", "share")  # 老项目只留这些前缀的成品


def du_mb(p):
    """目录/文件占用（MB，按实际字节算）。"""
    p = Path(p)
    if p.is_file():
        return p.stat().st_size / 1048576
    total = 0
    for dp, _dn, fn in os.walk(p):
        for f in fn:
            fp = os.path.join(dp, f)
            try:
                total += os.path.getsize(fp)
            except OSError:
                pass
    return total / 1048576


def under(p, roots):
    """安全闸：只允许动白名单根目录下的东西。"""
    rp = Path(p).resolve()
    return any(rp == Path(r).resolve() or Path(r).resolve() in rp.parents for r in roots)


def prune(path, keep=KEEP_FILES, dry=True):
    """删目录内容，但保留名字以 keep 前缀开头的文件；然后清掉空目录。"""
    path = Path(path)
    freed = 0.0
    for dp, dns, fns in os.walk(path, topdown=False):
        for f in fns:
            if any(f.startswith(k) and f.lower().endswith(".mp4") for k in keep):
                continue
            fp = Path(dp) / f
            try:
                freed += fp.stat().st_size / 1048576
                if not dry:
                    fp.unlink()
            except OSError:
                pass
        for d in dns:
            sub = Path(dp) / d
            try:
                if dry:
                    continue
                sub.rmdir()          # 只删空目录，非空会抛异常，安全
            except OSError:
                pass
    return freed


def rmtree(path, dry=True):
    path = Path(path)
    freed = du_mb(path)
    if not dry:
        shutil.rmtree(path, ignore_errors=True)
    return freed


def collect():
    """返回 [(描述, 动作, 路径)]，动作 = 'rm'（整删）| 'prune'（只留成品）。"""
    items = []

    # A. public/images：当前关键帧之外全删
    img = ROOT / "public" / "images"
    if img.exists():
        for d in sorted(img.iterdir()):
            if d.name != CUR_IMG:
                items.append(("旧关键帧", "rm", d))

    # B. public/audio：渲染缓存，可由 ep01/out/audio 重新拷贝
    aud = ROOT / "public" / "audio"
    if aud.exists():
        for f in sorted(aud.glob("*.wav")):
            items.append(("旧配音缓存", "rm", f))

    # C. public/clips：当前片段之外全删
    clips = ROOT / "public" / "clips"
    if clips.exists():
        for d in sorted(clips.iterdir()):
            if d.name != CUR_CLIPS:
                items.append(("旧动态片段", "rm", d))

    # D. 老项目：out/ 与各集目录只留成品 mp4（父子只留最外层，否则大小重复计算）
    proj = ROOT / "projects"
    picked = []
    if proj.exists():
        for p in sorted(proj.rglob("*")):
            if not p.is_dir() or CUR_SHOW in p.parts:
                continue
            heavy = p.name == "out" or p.name.startswith("ep") \
                or p.name in ("i2v-test", "_ttest", "_comfytest")
            if not heavy or du_mb(p) <= 1:
                continue
            if any(a == p or a in p.parents for a in picked):
                continue
            picked.append(p)
            items.append(("老项目中间件", "prune", p))

    # E. 仓库根的临时备份
    for d in sorted(ROOT.glob("_backup_*")):
        items.append(("旧备份目录", "rm", d))

    # F. _chk 里的抽帧分析目录（脚本和日志保留）
    chk = ROOT / "_chk"
    for name in ("probe", "consec", "pilot", "refcopy"):
        p = chk / name
        if p.exists():
            items.append(("质检抽帧", "rm", p))

    # G. ComfyUI 出图/超分产物（facerest 保留：可能正在补脸）
    if COMFY_OUT.exists():
        for d in sorted(COMFY_OUT.iterdir()):
            if d.name == "facerest":
                continue
            if d.is_dir():
                items.append(("ComfyUI 出图", "rm", d))
            elif d.suffix.lower() in (".png", ".mp4", ".webp"):
                items.append(("ComfyUI 散图", "rm", d))

    return items


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--yes", action="store_true", help="真的删除（不加只预览）")
    ap.add_argument("--comfy-input", action="store_true",
                    help="连 ComfyUI input 的上传缓存一起删（208MB，出图时会自动重传）")
    args = ap.parse_args()
    dry = not args.yes

    allowed = [ROOT / "public" / "images", ROOT / "public" / "audio", ROOT / "public" / "clips",
               ROOT / "projects", ROOT / "_chk", COMFY_OUT, COMFY_IN]
    items = collect()
    if args.comfy_input and COMFY_IN.exists():
        for f in sorted(COMFY_IN.iterdir()):
            if f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                items.append(("ComfyUI 上传缓存", "rm", f))

    total = 0.0
    for desc, act, p in items:
        if not under(p, allowed):
            print(f"  [跳过·越界] {p}")
            continue
        mb = du_mb(p)
        total += mb
        tag = "保留成品后清理" if act == "prune" else "删除"
        print(f"  {mb:9.1f} MB  {tag:<8} {desc:<10} {p}")

    print(f"\n合计可释放 ≈ {total / 1024:.2f} GB（{len(items)} 项）")
    if dry:
        print("这是预览，没有删任何东西。确认后加 --yes 执行：")
        print("  D:/APP/python/python.exe tools/cleanup_disk.py --yes")
        return

    freed = 0.0
    for desc, act, p in items:
        if not under(p, allowed):
            continue
        freed += rmtree(p, dry=False) if act == "rm" else prune(p, dry=False)
    print(f"已完成，实际释放 ≈ {freed / 1024:.2f} GB")


if __name__ == "__main__":
    main()
