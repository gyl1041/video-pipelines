# -*- coding: utf-8 -*-
"""Wan2.2 5B 批量：先连续采样全部镜头（ComfyUI 常驻），再关 ComfyUI 统一解码，
避免 8G 卡上解码进程和 ComfyUI 抢显存；同时免去每镜重载模型。
用法: python i2v_wan22_batch.py <video.json> [--only 1,2] [--force] [--steps 4] [--size 1280x704]
"""
import sys
import os
import argparse, json, os, subprocess, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import i2v_gen as g
import wan22_5b_i2v as w22

PY312 = os.environ.get("COMFY_PY") or sys.executable
DECODE = os.path.join(os.environ.get("COMFY_ROOT", "/opt/ComfyUI"), "decode_latent.py")
FFMPEG = g.w.FFMPEG if hasattr(g, "w") else (os.environ.get("FFMPEG") or "ffmpeg")
FFPROBE = os.environ.get("FFPROBE") or "ffprobe"
PUBLIC = (Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)) / "public"
def kill_comfy_all():
    ps = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'main.py' -and $_.CommandLine -match 'ComfyUI' } | ForEach-Object { $_.ProcessId }"],
        capture_output=True, text=True)
    for line in ps.stdout.splitlines():
        pid = line.strip()
        if pid.isdigit():
            subprocess.run(["taskkill", "/PID", pid, "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--only", default="")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--steps", type=int, default=4)
    ap.add_argument("--cfg", type=float, default=1.0)
    ap.add_argument("--size", default="1280x704")
    ap.add_argument("--interp-fps", type=int, default=30)
    args = ap.parse_args()

    cfg_path = Path(args.video).resolve()
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    proj = cfg_path.parent.name
    wpx, hpx = [int(x) for x in args.size.lower().split("x")]
    cues_p = cfg_path.parent / "out" / "cues.json"
    cues = json.loads(cues_p.read_text(encoding="utf-8-sig")) if cues_p.exists() else None

    clip_dir = PUBLIC / "clips" / proj
    clip_dir.mkdir(parents=True, exist_ok=True)

    only = {int(x) for x in args.only.split(",") if x.strip().isdigit()}
    plan = g.cam.plan(cfg["scenes"])

    c, srv_pid = g.ensure_server()
    jobs = []
    try:
        for i, sc in enumerate(cfg["scenes"], 1):
            if only and i not in only:
                continue
            if not sc.get("src"):
                continue
            src = PUBLIC / str(sc["src"]).replace("\\", "/")
            if not src.exists():
                print(f"[skip] {i:02d} 缺图 {src}")
                continue
            clip_abs = clip_dir / f"scene-{i:02d}.mp4"
            if clip_abs.exists() and not args.force:
                print(f"[skip] {i:02d} clip 已存在")
                sc["clip"] = f"clips/{proj}/scene-{i:02d}.mp4"
                continue
            frames = g.snap_frames(round((cues[i - 1].get("dur", 0) / 1000.0) * 24)) if cues and i - 1 < len(cues) and cues[i - 1].get("dur") else 81
            move_key, move_why = plan[i - 1]
            prompt = g.cam.compose(sc.get("i2v_prompt") or sc.get("visual") or "", move_key)
            seed = int(sc.get("i2v_seed", (hash(f"clips/{proj}/scene-{i:02d}.mp4") & 0x7FFFFFFF)))
            print(f"[{i:02d}] 采样 {wpx}x{hpx} {frames}f {args.steps}步 seed={seed} 运镜={move_key}")
            t0 = time.time()
            name = w22.upload_image(c, str(src))
            wf = w22.build_workflow(name, prompt, w22.NEG, wpx, hpx, frames, args.steps, seed,
                                    cfg=args.cfg, shift=8.0,
                                    lora=g.DEFAULT_LORA_W22, lora_strength=1.0,
                                    sampler="uni_pc", decode_mode="separate")
            outs = w22.run(c, wf)
            it = outs[-1]
            root = "output" if it.get("type") == "output" else "temp"
            latent = os.path.join(w22.COMFY_ROOT, root, it.get("subfolder", ""), it["filename"])
            print(f"[{i:02d}] latent={latent} ({(time.time()-t0)/60:.2f}min)")
            jobs.append((i, sc, latent, clip_abs, frames, move_key))
    finally:
        if srv_pid:
            g.kill_server(srv_pid)

    if not jobs:
        print("没有需要解码的镜头")
        return

    print("[decode] 关闭 ComfyUI 释放显存 …")
    kill_comfy_all()
    time.sleep(4)

    for i, sc, latent, clip_abs, frames, move_key in jobs:
        t0 = time.time()
        print(f"[{i:02d}] 解码 720p -> {clip_abs.name}")
        subprocess.run([PY312, DECODE, latent, str(clip_abs), "--fps", "24"], check=True)
        if args.interp_fps and args.interp_fps > 24:
            tmp = str(clip_abs) + ".interp.mp4"
            subprocess.run([FFMPEG, "-y", "-v", "error", "-i", str(clip_abs),
                            "-vf", f"minterpolate=fps={args.interp_fps}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                            "-pix_fmt", "yuv420p", tmp], check=True)
            os.replace(tmp, str(clip_abs))
        if move_key:
            sc["move"] = move_key
        sc["clip"] = f"clips/{proj}/scene-{i:02d}.mp4"
        # 用 ffprobe 拿真实帧率/帧数（interp 后可能变），别再用采样时的 24/81 瞎填，
        # 否则 Remotion 按错帧数算时长 → 冻末帧卡顿。
        eff_fps, eff_nf = 24, frames
        try:
            o = subprocess.run([FFPROBE, "-v", "error", "-select_streams", "v:0",
                                "-show_entries", "stream=r_frame_rate,nb_frames",
                                "-of", "json", str(clip_abs)],
                               capture_output=True, text=True)
            s = json.loads(o.stdout)["streams"][0]
            num, den = s["r_frame_rate"].split("/")
            eff_fps = round(float(num) / float(den or 1))
            nf = s.get("nb_frames")
            if nf not in (None, "N/A"):
                eff_nf = int(nf)
        except Exception:
            pass
        sc["clipFrames"] = eff_nf
        sc["clipFps"] = eff_fps
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[{i:02d}] done {eff_fps}fps/{eff_nf}f ({(time.time()-t0)/60:.2f}min)")

    print("[ok] 全部完成")


if __name__ == "__main__":
    main()
