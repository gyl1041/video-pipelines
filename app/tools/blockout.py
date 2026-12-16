#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
blockout.py — 极简 3D 灰模深度渲染器（numpy，无第三方 3D 依赖）

用途：给专业短剧流水线提供「同一空间、不同机位」的深度约束：
  blockout.json（几何 primitives + 每镜机位 camera）
    → 每镜渲染 depth.png（白=近 黑=远，给 SDXL ControlNet-depth）
    → previz.png（灰模着色预览，用于人工核对机位/构图）

用法:
  py blockout.py <blockout.json> --out <输出目录> [--only s01,s02]
"""
import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

sys.stdout.reconfigure(encoding="utf-8")


def log(m):
    print(f"[blockout {time.strftime('%H:%M:%S')}] {m}", flush=True)


def _norm(v):
    n = np.linalg.norm(v)
    return v / n if n > 1e-9 else v


def camera_rays(pos, look, fov_deg, w, h, up=(0, 1, 0)):
    """返回 (dirs [h,w,3], right, upv, fwd)"""
    fwd = _norm(np.array(look, dtype=np.float64) - np.array(pos, dtype=np.float64))
    right = _norm(np.cross(fwd, np.array(up, dtype=np.float64)))
    upv = np.cross(right, fwd)
    f = 0.5 * h / math.tan(math.radians(fov_deg) / 2.0)
    xs = (np.arange(w) + 0.5 - w / 2.0) / f
    ys = (np.arange(h) + 0.5 - h / 2.0) / f
    xx, yy = np.meshgrid(xs, ys)
    dirs = (fwd[None, None, :] + xx[:, :, None] * right[None, None, :] - yy[:, :, None] * upv[None, None, :])
    dirs /= np.linalg.norm(dirs, axis=2, keepdims=True)
    return dirs.astype(np.float32), right, upv, fwd


def intersect_box(ro, rd, bmin, bmax):
    # slab method, vectorized; returns t (inf if miss)
    inv = 1.0 / np.where(np.abs(rd) < 1e-8, 1e-8, rd)
    t1 = (bmin[None, None, :] - ro[None, None, :]) * inv
    t2 = (bmax[None, None, :] - ro[None, None, :]) * inv
    tmin = np.minimum(t1, t2).max(axis=2)
    tmax = np.maximum(t1, t2).min(axis=2)
    t = np.maximum(tmin, tmax)
    hit = (tmax >= np.maximum(tmin, 0)) & (t > 0)
    return np.where(hit, t, np.inf)


def intersect_sphere(ro, rd, c, r):
    oc = ro[None, None, :] - np.array(c)[None, None, :]
    b = np.sum(oc * rd, axis=2)
    cc = np.sum(oc * oc, axis=2) - r * r
    disc = b * b - cc
    ok = disc > 0
    sq = np.sqrt(np.where(ok, disc, 0))
    t = -b - sq
    hit = ok & (t > 0)
    return np.where(hit, t, np.inf)


def _box_normal(P, bmin, bmax):
    """P [...,3] → 面法线（取最近的面）"""
    d1 = P - bmin
    d2 = bmax - P
    # 六个面里最近的
    cand = np.stack([d1[..., 0], d2[..., 0], d1[..., 1], d2[..., 1], d1[..., 2], d2[..., 2]], axis=-1)
    face = np.argmin(cand, axis=-1)
    n = np.zeros(P.shape, dtype=np.float32)
    for k in range(6):
        m = face == k
        if m.any():
            axis = k // 2
            sign = -1.0 if k % 2 == 0 else 1.0
            n[..., axis] = np.where(m, sign, n[..., axis])
    return n


def _shadow_mask(pts, canopy, sun, sun_strength=1.0, soft=0.0):
    """pts [N,3] → 0..1 受光率。canopy = [(cx,cy,cz,r), ...] 树冠小球，sun = 指向太阳的单位向量"""
    N = pts.shape[0]
    lit = np.ones(N, dtype=np.float32)
    if canopy:
        sp = np.array([[c[0], c[1], c[2], c[3]] for c in canopy], dtype=np.float32)  # [M,4]
        # 每个点往太阳方向射线，检查与每个小球相交
        # 做 2D 分块避免内存过大
        block = 20000
        for s in range(0, N, block):
            P = pts[s:s + block]
            oc = P[:, None, :] - sp[None, :, :3]     # [n,M,3]
            b = np.sum(oc * sun[None, None, :], axis=2)  # [n,M]
            cc = np.sum(oc * oc, axis=2) - sp[None, :, 3] ** 2
            disc = b * b - cc
            hit = (disc > 0) & (-b - np.sqrt(np.maximum(disc, 0)) > 0)
            lit[s:s + block] = np.where(hit.any(axis=1), 0.0, 1.0)
    return (lit * sun_strength).astype(np.float32)


def _box_blur_safe(a, r=2):
    if r <= 0:
        return a.astype(np.float32)
    k = 2 * r + 1
    x = np.pad(a.astype(np.float32), ((r, r), (r, r)), mode="edge")
    cs = np.cumsum(x, axis=0)
    cs = np.vstack([np.zeros((1, cs.shape[1]), np.float32), cs])
    y = (cs[k:] - cs[:-k]) / k
    cs = np.cumsum(y, axis=1)
    cs = np.hstack([np.zeros((cs.shape[0], 1), np.float32), cs])
    z = (cs[:, k:] - cs[:, :-k]) / k
    return z.astype(np.float32)


def check_floating(prims, tol=0.05):
    """检测悬空几何：底面高于地面且不与任何其它 primitive 接触的 box/sphere。
    悬空的门窗/框体在深度图里会被 SDXL 画成漂浮物，建 blockout 时必须避免。"""
    warn = []

    def overlaps(a, b, pad=tol):
        # a/b = (x0, x1, y0, y1, z0, z1)
        return (a[0] <= b[1] + pad and a[1] >= b[0] - pad and
                a[2] <= b[3] + pad and a[3] >= b[2] - pad and
                a[4] <= b[5] + pad and a[5] >= b[4] - pad)

    for i, p in enumerate(prims):
        if p["type"] == "box":
            mn, mx = p["min"], p["max"]
            if mn[1] <= tol:
                continue  # 落地
            iv = (mn[0], mx[0], mn[1], mx[1], mn[2], mx[2])
            touch = False
            for j, q in enumerate(prims):
                if j == i:
                    continue
                if q["type"] == "box":
                    qmn, qmx = q["min"], q["max"]
                    qiv = (qmn[0], qmx[0], qmn[1], qmx[1], qmn[2], qmx[2])
                    if overlaps(iv, qiv) and qmn[1] <= mx[1] + tol and qmx[1] >= mn[1] - tol:
                        touch = True; break
                elif q["type"] == "sphere":
                    c, r = q["c"], float(q["r"])
                    if (mn[0] - tol <= c[0] <= mx[0] + tol and mn[2] - tol <= c[2] <= mx[2] + tol
                            and mn[1] - tol <= c[1] + r and c[1] - r <= mx[1] + tol):
                        touch = True; break
            if not touch:
                warn.append(f"primitive #{i} box 悬空: min={mn} max={mx} (底面无接触)")
        elif p["type"] == "sphere":
            c, r = p["c"], float(p["r"])
            if c[1] - r > tol:
                touch = False
                for j, q in enumerate(prims):
                    if j == i or q["type"] != "box":
                        continue
                    qmn, qmx = q["min"], q["max"]
                    if (qmn[0] - tol <= c[0] <= qmx[0] + tol and qmn[2] - tol <= c[2] <= qmx[2] + tol
                            and qmn[1] - tol <= c[1] + r and c[1] - r <= qmx[1] + tol):
                        touch = True; break
                if not touch:
                    warn.append(f"primitive #{i} sphere 悬空: c={c} r={r:.3f}")
    return warn


def render(prims, cam, out_dir, sid, sun=None, canopy=None):
    w, h = int(cam.get("w", 832)), int(cam.get("h", 1216))
    ro = np.array(cam["pos"], dtype=np.float32)
    dirs, right, upv, fwd = camera_rays(cam["pos"], cam["look"], float(cam.get("fov", 45)), w, h)
    zbuf = np.full((h, w), np.inf, dtype=np.float32)
    idx = np.full((h, w), -1, dtype=np.int16)
    for i, p in enumerate(prims):
        if p["type"] == "box":
            t = intersect_box(ro, dirs, np.array(p["min"], dtype=np.float32), np.array(p["max"], dtype=np.float32))
        elif p["type"] == "sphere":
            t = intersect_sphere(ro, dirs, p["c"], float(p["r"]))
        else:
            continue
        closer = t < zbuf
        zbuf[closer] = t[closer]
        idx[closer] = i
    far = float(cam.get("far", 30.0))
    d = np.where(np.isfinite(zbuf), zbuf, far)
    # 深度归一化（按帧内 2%~98% 拉伸，近=白 远=黑，ControlNet depth 约定）
    fin = np.isfinite(zbuf)
    if cam.get("depth_near") is not None and cam.get("depth_far") is not None:
        # 场景级固定归一（跨机位一致，远景/近景结构都不丢）
        lo, hi = float(cam["depth_near"]), float(cam["depth_far"])
    elif fin.any():
        lo, hi = np.percentile(d[fin], [2, 98])
    else:
        lo, hi = 0.0, far
    dn = np.clip((d - lo) / max(float(hi - lo), 1e-3), 0.0, 1.0)
    depth_img = (255.0 * (1.0 - dn)).astype(np.uint8)
    out_dir.mkdir(parents=True, exist_ok=True)
    Image.fromarray(depth_img, "L").save(out_dir / f"depth-{sid}.png")

    # 命中点 + 法线
    P = ro[None, None, :] + dirs * np.where(np.isfinite(zbuf), zbuf, far)[:, :, None]
    N = np.zeros((h, w, 3), dtype=np.float32)
    for i, p in enumerate(prims):
        m = idx == i
        if not m.any():
            continue
        if p["type"] == "box":
            N[m] = _box_normal(P[m], np.array(p["min"], dtype=np.float32), np.array(p["max"], dtype=np.float32))
        elif p["type"] == "sphere":
            N[m] = (P[m] - np.array(p["c"], dtype=np.float32)[None, :]) / max(float(p["r"]), 1e-6)
    nrm = np.linalg.norm(N, axis=2, keepdims=True)
    N = N / np.maximum(nrm, 1e-6)
    # 法线图（+X→R, +Y→G, +Z→B）
    normal_img = np.clip((N * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    Image.fromarray(normal_img, "RGB").save(out_dir / f"normal-{sid}.png")

    # 光照（太阳 + 树冠投影 gobo）：半分辨率算，再放大
    if sun is not None:
        sv = np.array(sun, dtype=np.float32)
        sv = sv / max(float(np.linalg.norm(sv)), 1e-6)
        sw, sh2 = max(64, w // 2), max(64, h // 2)
        ds, _, _, _ = camera_rays(cam["pos"], cam["look"], float(cam.get("fov", 45)), sw, sh2)
        zs = np.full((sh2, sw), np.inf, dtype=np.float32)
        for p in prims:
            if p["type"] == "box":
                t = intersect_box(ro, ds, np.array(p["min"], dtype=np.float32), np.array(p["max"], dtype=np.float32))
            elif p["type"] == "sphere":
                t = intersect_sphere(ro, ds, p["c"], float(p["r"]))
            else:
                continue
            zs = np.minimum(zs, t)
        Ps = (ro[None, None, :] + ds * np.where(np.isfinite(zs), zs, far)[:, :, None]).reshape(-1, 3)
        lit = _shadow_mask(Ps, canopy or [], sv).reshape(sh2, sw)
        # light-XX.png = 仅「树冠投影 + 柔和阴影」的 gobo 遮罩（后期只做 multiply 压暗）。
        # 🔴 不能混入 ndl 法线明暗：人物头球 / 墙顶水平面会被打成纯白「亮斑/亮线」（2026-12-16 修）。
        lit_s = _box_blur_safe(lit, r=3)
        light = np.clip(0.40 + 0.60 * lit_s, 0, 1)
        light_img = Image.fromarray((255 * light).astype(np.uint8), "L").resize((w, h))
        light_img.save(out_dir / f"light-{sid}.png")
        # previz 仍带 ndl 才能看清立体感（只进 previz，不进 light）
        Nn = np.array(Image.fromarray(normal_img).resize((sw, sh2)), dtype=np.float32) / 127.5 - 1.0
        ndl = np.clip(np.sum(Nn * sv[None, None, :], axis=2), 0.0, 1.0)
        pv = np.clip(0.25 + 0.75 * ndl, 0, 1) * lit_s
        pv_img = Image.fromarray((255 * pv).astype(np.uint8), "L").resize((w, h))
        col = np.full((h, w, 3), 18, dtype=np.uint8)
        L = np.asarray(pv_img, dtype=np.float32) / 255.0
        for i, p in enumerate(prims):
            m = idx == i
            if not m.any():
                continue
            base = np.array(p.get("color", [150, 150, 150]), dtype=np.float32)
            col[m] = np.clip(base[None, :] * (0.55 * L[m][:, None] + 0.15), 0, 255).astype(np.uint8)
        Image.fromarray(col, "RGB").save(out_dir / f"previz-{sid}.png")
    else:
        # 无太阳：旧的深度着色 previz
        col = np.full((h, w, 3), 20, dtype=np.uint8)
        for i, p in enumerate(prims):
            m = idx == i
            if not m.any():
                continue
            base = np.array(p.get("color", [150, 150, 150]), dtype=np.float32)
            shade = 0.35 + 0.65 * np.clip(1.0 - (d[m] / far), 0, 1)
            col[m] = np.clip(base[None, :] * shade[:, None], 0, 255).astype(np.uint8)
        Image.fromarray(col, "RGB").save(out_dir / f"previz-{sid}.png")
    return depth_img


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("blockout")
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", default="")
    args = ap.parse_args()
    spec = json.loads(Path(args.blockout).read_text(encoding="utf-8"))
    prims = spec["primitives"]
    warn = check_floating(prims)
    for wmsg in warn:
        log(f"[warn] 悬空几何: {wmsg}")
    cams = spec["cameras"]
    sun = spec.get("sun")
    canopy = spec.get("canopy") or []
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    out_dir = Path(args.out)
    for sid, cam in cams.items():
        if only and sid not in only:
            continue
        t0 = time.time()
        render(prims, cam, out_dir, sid, sun=sun, canopy=canopy)
        log(f"{sid} depth+normal+{'light+' if sun else ''}previz ({time.time()-t0:.1f}s)")


if __name__ == "__main__":
    main()
