#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Draw a simple OpenPose-style skeleton (18 keypoints, COCO order) for ControlNet openpose.
Not a detector — a hand-built pose hint. Usage:
  python tools/make_pose.py <name> <out.png> [--cx 0.5 --cy 0.5 --scale 1.0 --flip]
names: seat_front, seat_profile_r, seat_profile_l, closeup, stand_back, stand_front
"""
import argparse
from pathlib import Path

import cv2
import numpy as np

# 0 nose,1 neck,2 Rsho,3 Relb,4 Rwri,5 Lsho,6 Lelb,7 Lwri,
# 8 Rhip,9 Rknee,10 Rankle,11 Lhip,12 Lknee,13 Lankle,
# 14 Reye,15 Leye,16 Rear,17 Lear
POSE_BASE = {
    "seat_front": {
        "kp": {0:(.50,.25),1:(.50,.33),2:(.40,.36),3:(.36,.47),4:(.33,.58),5:(.60,.36),6:(.64,.47),7:(.67,.58),
               8:(.44,.60),9:(.40,.76),10:(.38,.90),11:(.56,.60),12:(.60,.76),13:(.62,.90),
               14:(.485,.235),15:(.515,.235),16:(.465,.25),17:(.535,.25)},
        "torso": True},
    "seat_profile_r": {
        "kp": {0:(.48,.26),1:(.45,.34),2:(.43,.37),3:(.42,.48),4:(.43,.59),5:(.47,.37),6:(.48,.48),7:(.49,.59),
               8:(.42,.61),9:(.50,.76),10:(.56,.90),11:(.46,.61),12:(.54,.76),13:(.60,.90),
               14:(.49,.245),15:(.475,.245),16:(.44,.26),17:(.43,.26)},
        "torso": True},
    "closeup": {
        "kp": {0:(.50,.34),1:(.50,.45),2:(.36,.50),3:(.30,.64),4:(.28,.78),5:(.64,.50),6:(.70,.64),7:(.72,.78),
               8:(.43,.86),9:(.42,.96),10:(.42,1.02),11:(.57,.86),12:(.58,.96),13:(.58,1.02),
               14:(.48,.32),15:(.52,.32),16:(.45,.34),17:(.55,.34)},
        "torso": True},
    "stand_back": {
        "kp": {0:(.50,.18),1:(.50,.27),2:(.41,.30),3:(.39,.44),4:(.38,.58),5:(.59,.30),6:(.61,.44),7:(.62,.58),
               8:(.44,.55),9:(.44,.74),10:(.44,.93),11:(.56,.55),12:(.56,.74),13:(.56,.93),
               14:(.485,.175),15:(.515,.175),16:(.465,.18),17:(.535,.18)},
        "torso": True},
    "stand_front": {
        "kp": {0:(.50,.17),1:(.50,.26),2:(.40,.29),3:(.37,.44),4:(.36,.58),5:(.60,.29),6:(.63,.44),7:(.64,.58),
               8:(.44,.55),9:(.44,.74),10:(.44,.93),11:(.56,.55),12:(.56,.74),13:(.56,.93),
               14:(.48,.16),15:(.52,.16),16:(.46,.17),17:(.54,.17)},
        "torso": True},
}
POSE_BASE["seat_profile_l"] = {"kp": {k: (1.0 - x, y) for k, (x, y) in POSE_BASE["seat_profile_r"]["kp"].items()}, "torso": True}

LIMBS = [(1,2),(1,5),(2,3),(3,4),(5,6),(6,7),(1,8),(8,9),(9,10),(1,11),(11,12),(12,13),
         (0,1),(0,14),(14,16),(0,15),(15,17),(2,16),(5,17)]
COLORS = [(0,0,255),(0,85,255),(0,170,255),(0,255,255),(85,255,0),(170,255,0),(255,255,0),
          (255,170,0),(255,85,0),(255,0,0),(255,0,85),(255,0,170),(170,0,255),(85,0,255),
          (0,0,255),(0,85,255),(0,170,255),(85,255,0),(170,255,0)]


def draw_pose(name, out_path, W=1280, H=720, cx=0.5, cy=0.5, scale=1.0, flip=False, dx=0.0, dy=0.0):
    if name not in POSE_BASE:
        raise SystemExit(f"unknown pose: {name} (have {list(POSE_BASE)})")
    kp0 = POSE_BASE[name]["kp"]
    kps = {}
    for i, (x, y) in kp0.items():
        if flip:
            x = 1.0 - x
        x = cx + (x - 0.5) * scale + dx
        y = cy + (y - 0.5) * scale + dy
        kps[i] = (int(round(x * W)), int(round(y * H)))
    img = np.zeros((H, W, 3), dtype=np.uint8)
    th = max(2, int(W / 180))
    for idx, (a, b) in enumerate(LIMBS):
        if a in kps and b in kps:
            col = COLORS[idx % len(COLORS)]
            cv2.line(img, kps[a], kps[b], col, th, cv2.LINE_AA)
    for i, p in kps.items():
        if 0 <= p[0] < W and 0 <= p[1] < H:
            cv2.circle(img, p, max(2, int(W / 220)), (255, 255, 255), -1, cv2.LINE_AA)
            cv2.circle(img, p, max(2, int(W / 220)), COLORS[(i * 3) % len(COLORS)], max(1, th // 2), cv2.LINE_AA)
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(out_path, img)
    return out_path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("out")
    ap.add_argument("--cx", type=float, default=0.5)
    ap.add_argument("--cy", type=float, default=0.5)
    ap.add_argument("--scale", type=float, default=1.0)
    ap.add_argument("--flip", action="store_true")
    ap.add_argument("--dx", type=float, default=0.0)
    ap.add_argument("--dy", type=float, default=0.0)
    a = ap.parse_args()
    print(draw_pose(a.name, a.out, cx=a.cx, cy=a.cy, scale=a.scale, flip=a.flip, dx=a.dx, dy=a.dy))


if __name__ == "__main__":
    main()
