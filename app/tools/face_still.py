#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""在**静帧**上做脸部重建（而不是逐帧），让 i2v 从清晰的脸开始。

为什么改这个（2026-12-11 质量+速度定稿）
--------------------------------------
原来的顺序：i2v(832x480) → lipsync(嘴部256) → 逐帧 face_restore(denoise .55) → 超分
问题：
  1) 逐帧独立重绘，脸在帧间"重新长一遍" → 实测面部清晰度 23.9~136.2 乱跳、帧差最大 24.7，
     肉眼看就是"脸不稳、有大块拼贴感"；
  2) 100+ 帧 × ~18s ≈ 30+ 分钟/镜，是整条流水线最大的时间黑洞。

新顺序：stills → **face_still（每镜 1 张）** → i2v → lipsync → upscale → render
  * i2v 的输入脸本身清晰 → 生成出来的每一帧都稳定，无拼贴；
  * 成本从 100+ 次降到 1 次/镜（快 ~100 倍）。

用法：
  py tools\\face_still.py <video.json>            # 全部
  py tools\\face_still.py <video.json> --only 3,5 --force
  py tools\\face_still.py <video.json> --dry-run
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import face_restore as fr  # 复用 build_wf / run_frames / Comfy / 提示词逻辑


def log(m):
    print(f"[face-still] {m}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config", help="projects/xxx/video.json")
    ap.add_argument("--only", default="")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--denoise", type=float, default=0.45,
                    help="静帧可以略低（i2v 会再扩散），0.4~0.5 保纹理又不易变形")
    ap.add_argument("--guide", type=float, default=1024)
    ap.add_argument("--steps", type=int, default=18)
    ap.add_argument("--cfg", type=float, default=4.5)
    ap.add_argument("--crop-factor", type=float, default=1.6)
    ap.add_argument("--feather", type=int, default=16)
    ap.add_argument("--dilation", type=int, default=20)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--keep", action="store_true", help="跑完不关 ComfyUI（整集连续跑复用）")
    args = ap.parse_args()

    cfg_path = Path(args.config).resolve()
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    ep_dir = cfg_path.parent
    only = {int(x) for x in args.only.split(",") if x.strip().isdigit()}
    characters, style, _locs, extra_neg = fr.series_info(cfg_path)
    ckpt = style.get("base_model")
    public = fr.PUBLIC

    jobs = []
    for i, sc in enumerate(cfg.get("scenes", []), 1):
        if only and i not in only:
            continue
        src = sc.get("src")
        if not src:
            continue
        if sc.get("stillFaceRestored") and not args.force:
            log(f"{i:02d} 已重建，跳过（--force 重做）")
            continue
        img = public / str(src).replace("\\", "/")
        if not img.exists():
            log(f"{i:02d} 缺静帧 {img.name}，跳过（先跑 sd_gen）")
            continue
        who, pos, neg = fr.scene_prompt(sc, characters, style, extra_neg)
        if not who or who in ("旁白", "narrator", "narration") or who not in characters:
            log(f"{i:02d} 空镜/旁白（无绑定角色），跳过")
            continue
        face = characters.get(who, {}) or {}
        fid_w = float(face.get("faceid_weight", 0.55))
        fidv2_w = float(face.get("faceidv2_weight", 0.8))
        refp = fr.ref_path(cfg_path, characters, who)
        jobs.append(dict(idx=i, sc=sc, img=img, who=who, pos=pos, neg=neg,
                         refp=refp, fid_w=fid_w, fidv2_w=fidv2_w))

    if not jobs:
        log("没有需要重建的静帧")
        return
    log(f"待重建 {len(jobs)} 张: " + ", ".join(f"{j['idx']:02d}({j['who']})" for j in jobs))
    if args.dry_run:
        return

    import short_drama as sd

    c = fr.Comfy()
    started = False
    if not c.up():
        sd.start_comfy(disable_dynamic_vram=True)
        started = True

    def kill_comfy():
        if started and not args.keep:
            try:
                sd.kill_comfy()
            except Exception:
                pass
    try:
        cks = c.checkpoints()
        if not ckpt:
            ckpt = next((x for x in cks if "uggernaut" in x), cks[0])
        if ckpt not in cks:
            raise SystemExit(f"[err] 读不到底模 {ckpt}，现有 {cks}")

        ref_names = {}
        for jb in jobs:
            if jb["refp"] and jb["refp"] not in ref_names:
                ref_names[jb["refp"]] = c.upload(jb["refp"], jb["refp"].name)

        tmpdir = ep_dir / "_tmp" / "face_still"
        tmpdir.mkdir(parents=True, exist_ok=True)

        for jb in jobs:
            i, sc, img = jb["idx"], jb["sc"], jb["img"]
            opts = dict(ckpt=ckpt, pos=jb["pos"], neg=jb["neg"],
                        prefix=f"facestill/{ep_dir.name}/{i:02d}",
                        guide=args.guide, denoise=args.denoise, steps=args.steps,
                        cfg=args.cfg, seed=sc.get("seed") or 12345,
                        crop_factor=args.crop_factor, dilation=args.dilation,
                        feather=args.feather,
                        ref_name=ref_names.get(jb["refp"]) if jb["refp"] else None,
                        faceid_weight=jb["fid_w"], faceidv2_weight=jb["fidv2_w"],
                        faceid_lora=0.6)
            log(f"{i:02d} 重建 {img.name} ({jb['who']} denoise={args.denoise})")
            got = fr.run_frames(c, [img], opts)
            out = got.get(img.name)
            if not out:
                log(f"{i:02d} 失败：没有返回结果")
                continue
            bak = tmpdir / f"{img.stem}_orig{img.suffix}"
            if not bak.exists():
                shutil.copy2(img, bak)
            shutil.copy2(out, img)
            sc["stillFaceRestored"] = True
            sc["stillFaceDenoise"] = args.denoise
            log(f"{i:02d} ok -> {img.name}（原图备份 {bak.name}）")

        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        log("回写 video.json 完成")
    finally:
        kill_comfy()


if __name__ == "__main__":
    main()
