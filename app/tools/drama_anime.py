#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
P5 动漫短剧流水线编排（本地 8G 版 / Wan2.1 14B 480p）

阶段顺序（和 DSW P5 设计一致，按本地显存现实做取舍）：
  bible → plates → tts → stills → i2v → lipsync → edit → qc

与 DSW 版的差异（本地 8G 现实）：
  * 视频引擎固定 wan21（14B 480p fp8 + lightx2v 4步），不跑 Wan2.2 A14B
  * 口型用 LatentSync 1.5（256，8G 可跑），DSW 用 1.6（512）
  * 角色一致性：优先角色 LoRA（如存在）；没有 LoRA 时靠 固定 seed + wardrobe + 场景板 img2img
  * dynamic_comic 镜头 = 关键帧静帧慢推（i2v_gen 的 still-zoom）+ lipsync；不跑 Wan

用法:
  py tools\\drama_anime.py <项目目录> [--stage all|bible|plates|tts|stills|i2v|lipsync|edit|qc]
                                  [--only 1,3] [--force] [--keep-servers] [--allow-still]
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
TOOLS = Path(__file__).resolve().parent
ROOT = Path(r"E:\AI\engines\autovideo")
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, r"E:\AI\tools")

from asset_bible import load_bible, load_storyboard, validate, build_prompt, build_video_prompt  # noqa: E402

CAMERA_PHRASE = {
    "固定": "机位固定，画面稳定",
    "推": "镜头缓慢匀速向前推进",
    "拉": "镜头缓慢向后拉远",
    "摇": "机位固定，镜头平稳横摇",
    "移": "镜头平行横移",
    "跟": "镜头跟随主体同步移动",
}


def log(m):
    print(f"[drama {time.strftime('%H:%M:%S')}] {m}", flush=True)


def run(script, *args, cwd=None):
    cmd = [sys.executable, str(TOOLS / script), *[str(a) for a in args]]
    log("RUN " + " ".join(cmd))
    return subprocess.run(cmd, check=True, cwd=str(cwd) if cwd else None)


def setup_links(proj: Path):
    try:
        from asset_route import ensure_link
    except Exception as e:
        log(f"[warn] asset_route 不可用（{e}），跳过 junction")
        return
    (proj / "stills").mkdir(exist_ok=True)
    (proj / "clips").mkdir(exist_ok=True)
    ensure_link(ROOT / "public" / "images" / proj.name, proj / "stills")
    ensure_link(ROOT / "public" / "clips" / proj.name, proj / "clips")


def outline(sb, proj_name):
    """storyboard → i2v_gen 用的 video.json（先不写 clips；i2v_gen 会回写 clip 字段）。"""
    props = load_bible(proj_path_of(sb))
    shots = sb["shots"]
    scenes = []
    for i, shot in enumerate(shots, 1):
        pos, _neg = build_prompt(shot, props)
        mode = shot.get("mode", "i2v")
        cam = CAMERA_PHRASE.get(shot.get("camera_move", "固定"), "机位固定，画面稳定")
        prompt = build_video_prompt(shot, props, camera_phrase=cam)
        scenes.append({
            "type": "shot",
            "src": f"images/{proj_name}/shot-{i:02d}.png",
            "visual": pos,
            "i2v": mode != "dynamic_comic",
            "i2v_prompt": prompt,
            "cast": [] if mode == "dynamic_comic" else (shot.get("chars") or ["*"]),
            "camera": "none",
            "lip": bool(shot.get("dialogue")) and shot.get("shot_size") in ("中近", "近", "特"),
            "seed": shot.get("seed"),
            "duration": shot.get("duration", 4),
        })
    return {
        "title": sb.get("title", proj_name),
        "pipeline": "drama_anime",
        "fps": 25,
        "scenes": scenes,
    }


def proj_path_of(sb):
    return Path(sb.get("_proj_path", "."))


def write_video_json(proj: Path):
    sb = load_storyboard(proj)
    sb["_proj_path"] = str(proj)
    vj = outline(sb, proj.name)
    p = proj / "video.json"
    if p.exists():
        try:
            old = json.loads(p.read_text(encoding="utf-8-sig"))
            old_clips = {i: sc.get("clip") for i, sc in enumerate(old.get("scenes", []), 1) if sc.get("clip")}
            for i, sc in enumerate(vj["scenes"], 1):
                if i in old_clips:
                    sc["clip"] = old_clips[i]
        except Exception:
            pass
    p.write_text(json.dumps(vj, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"video.json 已生成（{len(vj['scenes'])} 镜）")
    return vj


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("proj")
    ap.add_argument("--stage", default=None,
                    choices=["all", "none", "bible", "plates", "tts", "stills", "review",
                             "i2v", "upscale", "lipsync", "edit", "qc"])
    ap.add_argument("--only", default="")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--keep-servers", action="store_true")
    ap.add_argument("--allow-still", action="store_true")
    ap.add_argument("--approve", default="", help="确认镜头关键帧，如 s01,s02（写入 approvals.json）")
    ap.add_argument("--reject", default="", help="否决镜头关键帧，如 s05（需配合 --note）")
    ap.add_argument("--note", default="", help="审批备注（否决原因）")
    ap.add_argument("--allow-unapproved", action="store_true",
                    help="i2v 阶段允许未确认的镜头也生成（默认只跑审批通过的）")
    args = ap.parse_args()
    proj = Path(args.proj).resolve()
    if not (proj / "storyboard.json").exists():
        raise SystemExit(f"[err] 找不到 {proj/'storyboard.json'}")

    # 审批：--approve / --reject → 更新 approvals.json
    ap_path = proj / "approvals.json"
    def load_approvals():
        if ap_path.exists():
            try:
                return json.loads(ap_path.read_text(encoding="utf-8-sig"))
            except Exception:
                return {}
        return {}

    if args.approve or args.reject:
        approvals = load_approvals()
        for sid in [x.strip() for x in args.approve.split(",") if x.strip()]:
            cur = approvals.get(sid) or {}
            approvals[sid] = {**cur, "status": "已确认", "note": args.note or cur.get("note", ""),
                              "updated": time.strftime("%Y-%m-%d %H:%M:%S")}
            log(f"审批 {sid} → 已确认")
        for sid in [x.strip() for x in args.reject.split(",") if x.strip()]:
            cur = approvals.get(sid) or {}
            approvals[sid] = {**cur, "status": "用户否决", "note": args.note,
                              "updated": time.strftime("%Y-%m-%d %H:%M:%S")}
            log(f"审批 {sid} → 用户否决（{args.note}）")
        ap_path.write_text(json.dumps(approvals, ensure_ascii=False, indent=1), encoding="utf-8")

    if args.stage is None:
        args.stage = "review" if (args.approve or args.reject) else "all"
    if args.stage == "none":
        return

    order = ["bible", "plates", "tts", "stills", "review", "i2v", "upscale", "lipsync", "edit", "qc"]
    stages = order if args.stage == "all" else [args.stage]
    only = {int(x) for x in args.only.split(",") if x.strip().isdigit()}
    only_s = ",".join(str(x) for x in sorted(only))

    for st in stages:
        log(f"===== STAGE {st} =====")
        t0 = time.time()
        if st == "bible":
            errs, warns = validate(proj)
            for w in warns:
                log("warn: " + w)
            if errs:
                for e in errs:
                    log("err: " + e)
                raise SystemExit(1)
            log(f"bible 校验通过（{len(load_storyboard(proj)['shots'])} 镜）")
        elif st == "plates":
            a = ["--force"] if args.force else []
            if only_s:
                a += ["--only", only_s]
            run("scene_plates.py", proj, *a)
        elif st == "tts":
            a = ["--force"] if args.force else []
            run("drama_tts.py", proj, *a)
        elif st == "stills":
            setup_links(proj)
            a = []
            if only_s:
                a += ["--only", only_s]
            if args.force:
                a += ["--force"]
            run("make_keyframes.py", proj, *a)
        elif st == "review":
            sb = load_storyboard(proj)
            approvals = load_approvals()
            kp = proj / "stills" / "keyframes.json"
            km = json.loads(kp.read_text(encoding="utf-8")) if kp.exists() else {}
            log("镜头审批表（--approve s01,s02 / --reject s05 --note 原因）:")
            for i, shot in enumerate(sb["shots"], 1):
                sid = shot.get("id") or f"s{i:02d}"
                a = approvals.get(sid) or {}
                stt = a.get("status") or ("未生成" if not (proj / "stills" / f"shot-{i:02d}.png").exists() else "待检查")
                ver = a.get("version") or km.get(sid, {}).get("version") or "-"
                note = ("  // " + a["note"]) if a.get("note") else ""
                log(f"  {sid}  v{ver}  {stt}{note}")
            n_ok = sum(1 for x in approvals.values() if x.get("status") == "已确认")
            log(f"已确认 {n_ok} / {len(sb['shots'])}")
            try:
                from PIL import Image, ImageDraw
                cols = 4
                rows = (len(sb["shots"]) + cols - 1) // cols
                tw, th = 480, 270
                sheet = Image.new("RGB", (cols * tw, rows * th), (20, 20, 20))
                dr = ImageDraw.Draw(sheet)
                for i, shot in enumerate(sb["shots"], 1):
                    p = proj / "stills" / f"shot-{i:02d}.png"
                    if not p.exists():
                        continue
                    im = Image.open(p).convert("RGB")
                    im.thumbnail((tw, th))
                    cx, cy = ((i - 1) % cols) * tw, ((i - 1) // cols) * th
                    sheet.paste(im, (cx, cy))
                    sid = shot.get("id") or f"s{i:02d}"
                    a = approvals.get(sid) or {}
                    stt = a.get("status") or "?"
                    tag = {"已确认": "OK", "待检查": "PENDING", "用户否决": "REJECTED"}.get(stt, stt)
                    dr.rectangle([cx, cy, cx + 200, cy + 26], fill=(0, 0, 0))
                    dr.text((cx + 6, cy + 6), f"{sid}  {tag}", fill=(255, 255, 255))
                outp = proj / "out"
                outp.mkdir(exist_ok=True)
                sheet.save(outp / "review-sheet.png")
                log(f"缩略图审片表 -> {outp/'review-sheet.png'}")
            except Exception as e:
                log(f"[warn] 生成审片表失败: {e}")
        elif st == "i2v":
            setup_links(proj)
            approvals = load_approvals()
            sb = load_storyboard(proj)
            if approvals and not (args.force or args.allow_unapproved):
                approved_idx = set()
                for i, shot in enumerate(sb["shots"], 1):
                    sid = shot.get("id") or f"s{i:02d}"
                    if (approvals.get(sid) or {}).get("status") == "已确认":
                        approved_idx.add(i)
                want = only or set(range(1, len(sb["shots"]) + 1))
                allowed = want & approved_idx
                skipped = sorted(want - approved_idx)
                if skipped:
                    log("未确认跳过: " + ",".join(f"s{x:02d}" for x in skipped) + "（--approve sXX 确认后再跑）")
                if not allowed:
                    log("没有已确认的镜头 → 跳过 i2v（先 --stage review 看图，再 --approve s01,s02）")
                    continue
                only_s = ",".join(str(x) for x in sorted(allowed))
            write_video_json(proj)
            vj = proj / "video.json"
            a = ["--engine", "wan21", "--all", "--no-camera-move"]
            if only_s:
                a += ["--only", only_s]
            if args.force:
                a += ["--force"]
            if args.keep_servers:
                a += ["--keep"]
            run("i2v_gen.py", vj, *a, cwd=proj)
        elif st == "upscale":
            vj = proj / "video.json"
            if not vj.exists():
                write_video_json(proj)
            a = ["--engine", "esrgan", "--fast"]
            if only_s:
                a += ["--only", only_s]
            if args.force:
                a += ["--force"]
            run("upscale.py", vj, *a, cwd=proj)
        elif st == "lipsync":
            setup_links(proj)
            if not load_bible(proj)["style"].get("lipsync", False):
                log("style.lipsync=false（漫剧风：insightface 检测不到二次元人脸，LatentSync 跳过）")
                continue
            sb = load_storyboard(proj)
            lip_idx = []
            for i, shot in enumerate(sb["shots"], 1):
                if only and i not in only:
                    continue
                if (shot.get("dialogue") or shot.get("narration")) and shot.get("shot_size") in ("中近", "近", "特写"):
                    lip_idx.append(i)
            if not lip_idx:
                log("没有需要对口型的镜头（对话 中近/近/特）→ 跳过")
            else:
                if not (proj / "video.json").exists():
                    write_video_json(proj)
                a = ["--engine", "latentsync", "--only", ",".join(map(str, lip_idx))]
                if args.force:
                    a += ["--force"]
                run("lipsync.py", proj / "video.json", *a, cwd=proj)
        elif st == "edit":
            a = []
            if args.allow_still:
                a += ["--allow-still"]
            run("drama_edit.py", proj, *a)
        elif st == "qc":
            run("drama_qc.py", proj)
        log(f"===== {st} 完成 {time.time()-t0:.0f}s =====")


if __name__ == "__main__":
    main()
