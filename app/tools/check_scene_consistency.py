#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""cinema-v2 场景一致性卡口：同场镜头背景必须来自同一张场景 plate 的裁切。

检查两件事：
  1) 静帧/末帧：keyframe_meta.json 记录的 compose mask 之外（背景区域）必须与
     plate 按 crop 裁切并缩放后的像素一致（MAE <= 6/255）。人物只允许出现在
     compose mask 内；任何「换镜背景跟着变」都会在这里被拦下。
  2) 片段（可选 --clips）：片段 5% / 50% / 95% 帧的低频背景（缩到 64x36）与对应
     关键帧背景的平均绝对差，防止 i2v 把背景改造成别的场景。

用法: python tools/check_scene_consistency.py <ep_dir> [--clips] [--mae 6] [--warn-only]
"""
import argparse
import json
import os
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)


def _crop_plate(plate_img, crop, w, h):
    pw, ph = plate_img.size
    x0, y0, x1, y1 = [float(x) for x in (crop or [0, 0, 1, 1])]
    box = (int(round(max(0, x0) * pw)), int(round(max(0, y0) * ph)),
           int(round(min(1, x1) * pw)), int(round(min(1, y1) * ph)))
    box = (max(0, box[0]), max(0, box[1]), min(pw, max(box[2], box[0] + 2)), min(ph, max(box[3], box[1] + 2)))
    return plate_img.crop(box).resize((w, h), Image.LANCZOS)


def _mask_from_meta(h, w, entries, base_mask_fn):
    m = np.zeros((h, w), np.uint8)
    for e in entries or []:
        try:
            mm = base_mask_fn(w, h, e.get("bbox"), e.get("shape", "bust"))
        except Exception:
            continue
        m = np.maximum(m, mm)
    # 人物边缘羽化带重新绘制时允许轻微差异：向外膨胀 mask 再比较
    k = max(5, int(min(w, h) * 0.015)) | 1
    return cv2.dilate(m, np.ones((k, k), np.uint8))


def _load_cinema_stills_mod():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import cinema_stills as cs
    return cs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("ep_dir")
    ap.add_argument("--clips", action="store_true", help="额外检查片段背景稳定性")
    ap.add_argument("--mae", type=float, default=6.0, help="静帧 mask 外 MAE 上限（0~255）")
    ap.add_argument("--clip-mae", type=float, default=26.0, help="片段低频背景 MAE 上限")
    ap.add_argument("--warn-only", action="store_true")
    a = ap.parse_args()
    ep_dir = Path(a.ep_dir).resolve()
    if ep_dir.is_file():
        ep_dir = ep_dir.parent
    data = json.loads((ep_dir / "shots.json").read_text(encoding="utf-8-sig"))
    meta_p = ep_dir / "out" / "keyframe_meta.json"
    if not meta_p.exists():
        print("[scene] 缺 out/keyframe_meta.json（先跑 cinema_stills.py）")
        return 1 if not a.warn_only else 0
    meta = json.loads(meta_p.read_text(encoding="utf-8-sig"))
    cs = _load_cinema_stills_mod()
    shots = [dict(x) for x in (data.get("shots") or [])]
    # clip / clipFrames 由 i2v/lipsync 回写到 video.json，shots.json 里没有；按序号合并进来
    vj = ep_dir / "video.json"
    if vj.is_file():
        try:
            vsc = (json.loads(vj.read_text(encoding="utf-8-sig")).get("scenes") or [])
            for i, sh in enumerate(shots):
                if i < len(vsc):
                    for k in ("clip", "clipFrames", "clipFps", "flf"):
                        if vsc[i].get(k) is not None and sh.get(k) is None:
                            sh[k] = vsc[i][k]
        except Exception:
            pass
    scenes_by_id = {str(s.get("id") or f"S{i}"): s for i, s in enumerate(data.get("scenes") or [], 1)}
    fails, warns, rows = [], [], []
    for idx, shot in enumerate(shots, 1):
        key = f"scene-{idx:02d}"
        m = meta.get(key) or {}
        sid = shot.get("scene_id") or ""
        plate_tag = shot.get("plate") or "A"
        plate_fp = ep_dir / "plates" / f"{cs.slug(sid)}_{plate_tag}.png"
        if not plate_fp.exists():
            fails.append(f"[{idx:02d}] 缺 plate {plate_fp.name}")
            continue
        plate_img = Image.open(plate_fp).convert("RGB")
        for kind, entry_key, still_name in (("still", "still", f"scene-{idx:02d}.png"),
                                            ("end", "end", f"scene-{idx:02d}-end.png")):
            me = m.get(entry_key)
            if not me:
                if kind == "end" and (shot.get("end_src") or shot.get("end_compose") or shot.get("end_crop")):
                    warns.append(f"[{idx:02d}] 有首尾帧配置但 meta 缺 end")
                continue
            sp = ep_dir / "stills" / still_name
            if not sp.exists():
                fails.append(f"[{idx:02d}] {kind} 缺静帧 {still_name}")
                continue
            simg = Image.open(sp).convert("RGB")
            if simg.size != (1920, 1080):
                warns.append(f"[{idx:02d}] {kind} 尺寸 {simg.size} != 1920x1080")
            g = cs.crop_plate(plate_img, me.get("crop") or shot.get("crop"), cs.W, cs.H)
            ref = np.asarray(g.resize(simg.size, Image.LANCZOS), dtype=np.float32)
            cur = np.asarray(simg, dtype=np.float32)
            mf = me.get("mask_file")
            if mf and (ep_dir / mf).is_file():
                # 人物实际落位 alpha 蒙版（cinema_stills 贴图时保存）——只检查人物以外的背景像素
                mm = Image.open(ep_dir / mf).convert("L").resize(simg.size, Image.LANCZOS)
                mask = np.asarray(mm, dtype=np.uint8)
                k = max(5, int(min(simg.size) * 0.012)) | 1
                mask = cv2.dilate((mask > 8).astype(np.uint8) * 255, np.ones((k, k), np.uint8))
            else:
                mask = _mask_from_meta(simg.size[1], simg.size[0], me.get("compose"), cs.make_mask)
            bg = mask == 0
            if bg.sum() < 100:
                warns.append(f"[{idx:02d}] {kind} 背景区域过小，跳过")
                continue
            diff = np.abs(cur - ref).mean(axis=2)
            mae = float(diff[bg].mean())
            p99 = float(np.percentile(diff[bg], 99))
            rows.append((idx, kind, mae, p99, sid, plate_tag, me.get("crop")))
            if mae > a.mae:
                fails.append(f"[{idx:02d}] {kind} 背景与 plate 不一致：MAE={mae:.1f} (>{a.mae}) p99={p99:.1f}"
                             f" — 同场景镜头背景被改动/换了 plate")
            # 记录同场不同镜的 plate 一致
            print(f"[scene] [{idx:02d}] {kind:5s} scene={sid} plate={plate_tag} crop={me.get('crop')} "
                  f"bgMAE={mae:.2f} p99={p99:.1f}")
        if a.clips and shot.get("clip"):
            cp = ROOT / "public" / str(shot["clip"]).replace("\\", "/")
            if not cp.exists():
                cp = ep_dir / str(shot["clip"])
            still_path = ep_dir / "stills" / f"scene-{idx:02d}.png"
            if not cp.exists() or not still_path.exists():
                continue
            s_img = cv2.imread(str(still_path))
            end_path = ep_dir / "stills" / f"scene-{idx:02d}-end.png"
            e_img = cv2.imread(str(end_path)) if end_path.exists() else None

            def _lf(x):
                return cv2.resize(cv2.GaussianBlur(x, (31, 31), 0), (64, 36),
                                  interpolation=cv2.INTER_AREA).astype(np.float32)
            lf_s = _lf(s_img)
            lf_e = _lf(e_img) if e_img is not None else None
            cap = cv2.VideoCapture(str(cp))
            n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            bad = []
            for frac in (0.05, 0.5, 0.95):
                cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, min(n - 1, int(n * frac))))
                ok, fr = cap.read()
                if not ok:
                    continue
                a1 = _lf(fr)
                if lf_e is not None:
                    # FLF 推/拉镜：背景随首尾帧 crop 线性变化，按进度插值目标
                    t = max(0.0, min(1.0, (frac - 0.05) / 0.9))
                    a2 = lf_s * (1.0 - t) + lf_e * t
                else:
                    a2 = lf_s
                d = float(np.abs(a1 - a2).mean())
                if d > a.clip_mae:
                    bad.append(f"@{frac:.2f} lowfreqMAE={d:.1f}")
            cap.release()
            if bad:
                warns.append(f"[{idx:02d}] 片段背景漂移: " + "; ".join(bad))
            else:
                print(f"[scene] [{idx:02d}] clip 背景稳定 OK")
    print()
    for w in warns:
        print("  WARN ", w)
    for f in fails:
        print("  FAIL ", f)
    print(f"[scene] 结果: {'PASS' if not fails else 'FAIL'} ({len(fails)} FAIL / {len(warns)} WARN, 检查 {len(rows)} 张关键帧)")
    if fails and not a.warn_only:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
