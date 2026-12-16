#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""角色一致性卡口：静帧/视频帧里必须是 series.json 指定的那个人。

背景（2026-12-15 第九特区 ep01 复盘，对照红果漫剧）：
- 观众一眼就出戏的头号原因是「同一个人每镜换脸」和「双人镜少一个人」；
- 旧 QC 只查性别、不查身份。本脚本用 insightface 人脸 embedding 与 ref_images 比对：
    1) cast 非空的镜头：静帧主脸必须最像该角色参考图，且余弦相似度 >= 阈值；
    2) 双人镜（cast>=2）：画面里至少要有 len(cast) 张脸，并逐一匹配到对应参考图；
    3) cast=[] 的镜头：画面里不允许出现占幅过大的正脸（说明人物误入空镜）；
    4) 视频镜头：抽 0/50/95% 三帧复查身份，防止 i2v 把脸画跑或把人群熔成怪脸。

用法:
  python tools/check_cast.py <video.json> --mode stills
  python tools/check_cast.py <video.json> --mode clips
  python tools/check_cast.py <video.json> --mode both --threshold 0.45
退出码 0=通过 1=有 FAIL
"""
import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
PUBLIC = ROOT / "public"
MODELS = Path(os.environ.get("AV_MODELS") or "/models")
IFDIR = Path(os.environ.get("INSIGHTFACE_DIR") or (MODELS / "insightface"))


def _ensure_if_root():
    """insightface 默认会在 root/models/buffalo_l 找权重；兼容已解压到 root/buffalo_l 的目录。"""
    if (IFDIR / "models" / "buffalo_l").is_dir():
        return IFDIR
    if (IFDIR / "buffalo_l").is_dir():
        d = Path(tempfile.gettempdir()) / "av_ifroot"
        (d / "models").mkdir(parents=True, exist_ok=True)
        link = d / "models" / "buffalo_l"
        if not link.exists():
            os.symlink(IFDIR / "buffalo_l", link)
        return d
    return IFDIR


_app = None


def app():
    global _app
    if _app is None:
        from insightface.app import FaceAnalysis
        _app = FaceAnalysis(name="buffalo_l", root=str(_ensure_if_root()),
                            providers=["CPUExecutionProvider"])
        _app.prepare(ctx_id=-1, det_size=(480, 480))
    return _app


def faces_of(img):
    fs = app().get(img)
    out = []
    for f in fs:
        x1, y1, x2, y2 = [float(v) for v in f.bbox]
        yaw = pitch = 0.0
        try:
            k = f.kps
            if k is not None and len(k) >= 5:
                le, re_, nose, lm, rm = k[0], k[1], k[2], k[3], k[4]
                ed = float(np.linalg.norm(re_ - le)) or 1.0
                # 0=正对镜头；|yaw|>0.35 偏头/侧脸，pitch>0.72 低头
                yaw = float((nose[0] - (le[0] + re_[0]) / 2) / ed)
                em = (le + re_) / 2
                m = (lm + rm) / 2
                pitch = float((nose[1] - em[1]) / max(float(m[1] - em[1]), 1.0))
        except Exception:
            pass
        out.append({"emb": f.normed_embedding, "box": (x1, y1, x2, y2),
                    "yaw": yaw, "pitch": pitch, "frontal": abs(yaw) <= 0.35 and pitch <= 0.72,
                    "area": max(0.0, x2 - x1) * max(0.0, y2 - y1)})
    out.sort(key=lambda x: -x["area"])
    return out


def sim(a, b):
    return float(np.dot(a, b))


def resolve_still(ep_dir, sc, idx):
    for cand in (
        ep_dir / "stills" / f"scene-{idx:02d}.png",
        ep_dir / "stills" / f"shot-{idx:02d}.png",
        PUBLIC / str(sc.get("src") or "").replace("\\", "/"),
        ep_dir / str(sc.get("src") or ""),
    ):
        if cand.is_file():
            return cand
    return None


def resolve_clip(ep_dir, sc):
    rel = sc.get("clip")
    if not rel:
        return None
    for cand in (PUBLIC / str(rel).replace("\\", "/"), ep_dir / str(rel)):
        if cand.is_file():
            return cand
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video", help="ep01/video.json")
    ap.add_argument("--mode", choices=["stills", "clips", "both"], default="both")
    ap.add_argument("--threshold", type=float, default=0.45,
                    help="与参考脸的余弦相似度下限（实测同人 0.55~0.75，不同人 <0.35）")
    ap.add_argument("--margin", type=float, default=0.05,
                    help="cast 主脸须比第二像的参考图至少高出的相似度")
    a = ap.parse_args()

    vj = Path(a.video).resolve()
    ep_dir = vj.parent
    cfg = json.loads(vj.read_text(encoding="utf-8-sig"))
    scenes = cfg.get("scenes") or []
    series_p = ep_dir.parent / "series.json"
    series = json.loads(series_p.read_text(encoding="utf-8-sig")) if series_p.exists() else {}
    chars = series.get("characters", {}) or {}

    # 参考脸 embedding
    refs = {}
    for name, ch in chars.items():
        for r in (ch.get("ref_images") or []):
            rp = Path(r) if Path(r).is_absolute() else (series_p.parent / r)
            if rp.is_file():
                im = cv2.imread(str(rp))
                fs = faces_of(im) if im is not None else []
                if fs:
                    refs[name] = fs[0]["emb"]
                    break
    if not refs:
        print("[cast] 无参考脸可比对，跳过（检查 series.json ref_images）")
        return 0

    fails, warns = [], []
    def check_still(p, i, sc, label=""):
        im = cv2.imread(str(p))
        if im is None:
            warns.append(f"[{i:02d}]{label} 静帧读不出: {p}")
            return
        h, w = im.shape[:2]
        fs = faces_of(im)
        cast = [c for c in (sc.get("cast") or []) if c in refs]
        if sc.get("lip") and not cast:
            fails.append(f"[{i:02d}]{label} 对口型镜但没有可用 cast 参考脸")
        if not cast:
            big = [f for f in fs if (f["box"][2] - f["box"][0]) / max(1, w) > 0.18]
            if big:
                fails.append(f"[{i:02d}]{label} cast=[] 空镜/远景里出现大正脸（占幅 {big[0]['box'][2]-big[0]['box'][0]:.0f}px）"
                             f"——多半是 on_screen 误触发 FaceID，应生成环境/背影镜头")
            return
        if sc.get("face_check") is False:
            return
        if len(cast) >= 2 and len(fs) < len(cast):
            fails.append(f"[{i:02d}]{label} 双人镜 cast={cast} 但静帧只检测到 {len(fs)} 张脸")
        if len(cast) == 1:
            name = cast[0]
            # 单人镜：用画面最大脸比对
            f = fs[0]
            sims = {n: sim(f["emb"], e) for n, e in refs.items()}
            best = max(sims, key=sims.get)
            s = sims.get(name, -1.0)
            if best != name and s < a.threshold + a.margin:
                fails.append(f"[{i:02d}]{label} 脸对不上：cast={name} 最像 {best}({sims[best]:.2f})，"
                             f"与 {name} 仅 {s:.2f}")
            elif s < a.threshold:
                fails.append(f"[{i:02d}]{label} cast={name} 与参考脸相似度 {s:.2f} < {a.threshold}（脸跑了）")
            else:
                print(f"[cast] [{i:02d}]{label} still OK  {name} sim={s:.2f} best={best}")
        else:
            # 多人镜：人脸面积排序不可靠（谁离镜头近谁大），按身份最佳匹配 + 一一对应
            used = set()
            for name in cast:
                best_fi, best_s = -1, -1.0
                for fi, f in enumerate(fs):
                    if fi in used:
                        continue
                    sv = sim(f["emb"], refs[name])
                    if sv > best_s:
                        best_s, best_fi = sv, fi
                if best_fi < 0:
                    fails.append(f"[{i:02d}]{label} cast={name} 没匹配到人脸")
                    continue
                used.add(best_fi)
                if best_s < a.threshold:
                    fails.append(f"[{i:02d}]{label} 多人镜中 {name} 与参考脸相似度 {best_s:.2f} < {a.threshold}（脸跑了）")
                else:
                    print(f"[cast] [{i:02d}]{label} still OK  {name} sim={best_s:.2f}")

    if a.mode in ("stills", "both"):
        for i, sc in enumerate(scenes, 1):
            p = resolve_still(ep_dir, sc, i)
            if not p:
                warns.append(f"[{i:02d}] 缺静帧，跳过")
                continue
            check_still(p, i, sc)
            # 首尾帧模式：末帧关键帧也要过身份卡口
            ep = ep_dir / "stills" / f"scene-{i:02d}-end.png"
            if ep.is_file():
                check_still(ep, i, sc, label=" end")

    if a.mode in ("clips", "both"):
        cmd_fail_no_ff = None
        for i, sc in enumerate(scenes, 1):
            clip = resolve_clip(ep_dir, sc)
            if not clip:
                continue
            cap = cv2.VideoCapture(str(clip))
            n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            if n <= 0:
                cap.release()
                continue
            cast = [c for c in (sc.get("cast") or []) if c in refs]
            if sc.get("face_check") is False or not cast:
                print(f"[cast] [{i:02d}] clip OK (face_check off / 无 cast)")
                continue
            bad = []
            seen_frontal = {c: False for c in cast}
            for frac in (0.05, 0.25, 0.5, 0.75, 0.95):
                cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, min(n - 1, int(n * frac))))
                ok, im = cap.read()
                if not ok:
                    continue
                fs = faces_of(im)
                if not cast:
                    continue
                if len(cast) >= 2 and len(fs) < len(cast):
                    bad.append(f"@{frac:.2f} 只检测到 {len(fs)} 张脸")
                    continue
                if not fs:
                    if sc.get("lip"):
                        bad.append(f"@{frac:.2f} 无脸")
                    continue
                # 只对正脸/微侧脸做身份比对：低头/转头会让 ArcFace 相似度天然掉到 0.2~0.4，
                # 那不是「换脸」，是表演动作（旧逻辑会在 06 低头、07 转头时误报）。
                used = set()
                for name in cast:
                    cand = [(sim(f["emb"], refs[name]), j, f) for j, f in enumerate(fs)
                            if j not in used and f.get("frontal", True)]
                    if not cand:
                        continue
                    cand.sort(key=lambda x: -x[0])
                    s, j, _ = cand[0]
                    used.add(j)
                    seen_frontal[name] = True
                    if s < a.threshold:
                        bad.append(f"@{frac:.2f} {name} 相似度 {s:.2f}")
            cap.release()
            if bad:
                fails.append(f"[{i:02d}] 视频身份漂移/缺人: " + "; ".join(sorted(set(bad))[:4]))
            else:
                miss = [c for c, ok_ in seen_frontal.items() if not ok_]
                if miss:
                    msg = f"[{i:02d}] 片段全程未见正脸（无法核对身份）: {','.join(miss)}"
                    if sc.get("lip"):
                        fails.append(msg + " — 口型镜必须有正脸")
                    else:
                        warns.append(msg)
                else:
                    print(f"[cast] [{i:02d}] clip OK")

    print()
    for w in warns:
        print("  WARN ", w)
    for f in fails:
        print("  FAIL ", f)
    print(f"[cast] 结果: {'PASS' if not fails else 'FAIL'} ({len(fails)} FAIL / {len(warns)} WARN)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
