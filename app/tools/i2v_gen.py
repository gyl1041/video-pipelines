#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
图生视频（i2v）工具：把 video.json 里标记了 `i2v: true` 的镜头，用它们已出的静态图
生成真动态视频片段（Wan2.1 I2V-14B plain-fp8 + lightx2v 4 步蒸馏 LoRA），
写入 public/clips/<项目>/scene-XX.mp4，并回写 scene 的 `clip` / `clipFrames` 字段，
供 Remotion 用 <OffthreadVideo> 直接播放（替代 Ken Burns 假运镜）。

设计要点（2026-12-10 花屏事故后固化）：
  * 8G 显卡 + comfy-aimdo 环境**不能用 `_scaled` 权重**（fp8_scaled 会让画面全花）；
    必须用普通 fp8（fp8_e4m3fn）的 Wan2.1 I2V。
  * 必带 lightx2v 4 步蒸馏 LoRA（否则 20 步 × 65 帧每镜头 30 分钟，不可用）。
  * i2v 很吃时间，**只给少数「英雄镜头」用**，不要整片全转。
  * 与 SD / TTS 必须串行（都是 8G 显存）。

用法:
  py tools\\i2v_gen.py projects\\science\\<项目>\\video.json [--only 2,7,12] [--frames 65]
  py tools\\i2v_gen.py projects\\novel\\<系列>\\ep01\\video.json --only 3,9 --force
  # 只转标记了 i2v:true 的；不带 --only 就转所有 i2v:true 的镜头
"""
import argparse
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COMFY_ROOT = str(__import__("paths").COMFY_ROOT)
COMFY_PY = str(__import__("paths").COMFY_PY)
_here = __import__("os").path.dirname(__import__("os").path.abspath(__file__))
sys.path.insert(0, __import__("os").path.join(_here, "_vendor"))
sys.stdout.reconfigure(encoding="utf-8")

import wan21_i2v as w  # noqa: E402  (复用 build_workflow / run / upload_image / FFMPEG)
from comfy_client import ComfyClient  # noqa: E402

DEFAULT_LORA = r"Lightx2v\lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors"
FPS_I2V = 16
MAX_FRAMES = 81          # Wan2.1 480p 实用上限（约 5s），再长显存/时间吃不消
DEVNULL = subprocess.DEVNULL


def log(m):
    print(f"[i2v {time.strftime('%H:%M:%S')}] {m}", flush=True)


def ensure_server(wait=180):
    """确保 ComfyUI 在跑；返回 (client, started_pid|None)。"""
    c = ComfyClient()
    if c.is_up():
        return c, None
    log("启动 ComfyUI ...")
    logf = open(os.path.join(os.path.dirname(COMFY_ROOT), "comfy-server.log"), "ab")
    p = subprocess.Popen(
        [COMFY_PY, "main.py", "--listen", "127.0.0.1", "--port", "8188"],
        cwd=COMFY_ROOT, stdout=logf, stderr=subprocess.STDOUT,
        creationflags=0x00000008,  # DETACHED_PROCESS
    )
    for _ in range(max(1, wait // 2)):
        time.sleep(2)
        if c.is_up():
            log(f"ComfyUI 就绪（{_ * 2}s）")
            return c, p.pid
    raise SystemExit("[err] ComfyUI 启动超时")


def kill_server(pid):
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], stdout=DEVNULL, stderr=DEVNULL)


def snap_frames(n):
    """Wan 要求帧数 = 4k+1。"""
    n = max(1, min(MAX_FRAMES, int(n)))
    return ((n - 1) // 4) * 4 + 1


def scene_frames(sc, cues, idx, default=65):
    """有 cues.json 就按该幕时长算帧（封顶 MAX_FRAMES），否则用 default。"""
    if cues and idx < len(cues):
        dur_ms = cues[idx].get("dur") or 0
        if dur_ms:
            return snap_frames(round(dur_ms / 1000.0 * FPS_I2V))
    return snap_frames(default)


def clip_prompt(sc, suffix):
    p = sc.get("i2v_prompt") or sc.get("visual") or sc.get("text") or ""
    p = (p or "").strip()
    if suffix:
        p = f"{p}，{suffix}" if p else suffix
    return p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config", help="projects/xxx/video.json")
    ap.add_argument("--only", default="", help="逗号分隔的 1-based 幕号；只转这些（仍须 i2v:true）")
    ap.add_argument("--all", action="store_true", help="忽略 i2v 标记，转所有有 src 的镜头")
    ap.add_argument("--frames", type=int, default=0, help="强制帧数（默认按 cues 时长或 65）")
    ap.add_argument("--size", default="832x480")
    ap.add_argument("--lora", default=DEFAULT_LORA)
    ap.add_argument("--lora-strength", type=float, default=1.0)
    ap.add_argument("--steps", type=int, default=4)
    ap.add_argument("--cfg", type=float, default=1.0)
    ap.add_argument("--shift", type=float, default=8.0)
    ap.add_argument("--motion-suffix", default="镜头运动自然流畅，画面稳定不抖",
                    help="给所有 i2v prompt 追加的运动描述；传空串关闭")
    ap.add_argument("--interp-fps", type=int, default=30,
                    help="把 16fps 片段光流补帧到该帧率（30=成片流畅；0=不补）")
    ap.add_argument("--force", action="store_true", help="已有 clip 也重出")
    ap.add_argument("--keep", action="store_true", help="跑完不关 ComfyUI")
    args = ap.parse_args()

    cfg_path = Path(args.config).resolve()
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    proj = cfg_path.parent.name
    public = ROOT / "public"
    clip_dir = public / "clips" / proj
    clip_dir.mkdir(parents=True, exist_ok=True)

    # 幕时长（若已跑过 TTS）
    cues = None
    cues_p = cfg_path.parent / "out" / "cues.json"
    if cues_p.exists():
        try:
            cues = json.loads(cues_p.read_text(encoding="utf-8-sig"))
        except Exception:
            cues = None

    only = {int(x) for x in args.only.split(",") if x.strip().isdigit()}
    todo = []
    for i, sc in enumerate(cfg["scenes"], 1):
        if not args.all and not sc.get("i2v"):
            continue
        if only and i not in only:
            continue
        if not sc.get("src"):
            log(f"{i:02d} 跳过：没有 src（先跑 sd_gen.py 出图）")
            continue
        src_path = public / str(sc["src"]).replace("\\", "/")
        if not src_path.exists():
            log(f"{i:02d} 跳过：图片不存在 {src_path}")
            continue
        clip_rel = f"clips/{proj}/scene-{i:02d}.mp4"
        clip_abs = public / clip_rel
        if clip_abs.exists() and not args.force:
            sc["clip"] = clip_rel
            sc["clipFrames"] = sc.get("clipFrames")  # 保留
            log(f"{i:02d} 已有 clip，跳过（--force 重出）")
            continue
        todo.append((i, sc, src_path, clip_rel, clip_abs))

    if not todo:
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        log("没有需要转的镜头（缺 i2v:true / src / 或已全部存在）")
        return

    wpx, hpx = [int(x) for x in args.size.lower().split("x")]
    log(f"待转 {len(todo)} 镜：{', '.join(str(t[0]) for t in todo)}")

    c, srv_pid = ensure_server()
    try:
        for i, sc, src_path, clip_rel, clip_abs in todo:
            frames = args.frames or scene_frames(sc, cues, i - 1)
            prompt = clip_prompt(sc, args.motion_suffix)
            seed = int(sc.get("i2v_seed", (hash(clip_rel) & 0x7FFFFFFF)))
            t0 = time.time()
            log(f"{i:02d} 生成中 {wpx}x{hpx} {frames}f {args.steps}步 seed={seed}")
            name = w.upload_image(c, str(src_path))
            wf, _ = w.build_workflow(
                name, prompt, w.NEG, wpx, hpx, frames, args.steps, seed,
                cfg=args.cfg, lora=args.lora, lora_strength=args.lora_strength, shift=args.shift,
            )
            outs = w.run(c, wf)
            it = outs[-1]
            root = "output" if it.get("type") == "output" else "temp"
            src_mp4 = os.path.join(w.COMFY_ROOT, root, it.get("subfolder", ""), it["filename"])
            w.to_mp4(src_mp4, str(clip_abs), fps=FPS_I2V)
            # 16fps → 30fps 光流补帧：Wan 直出 16fps，混进 30fps 时间轴会明显顿
            if args.interp_fps and args.interp_fps > FPS_I2V:
                tmp = str(clip_abs) + ".interp.mp4"
                subprocess.run(
                    [w.FFMPEG, "-y", "-v", "error", "-i", str(clip_abs),
                     "-vf", f"minterpolate=fps={args.interp_fps}:mi_mode=mci:"
                            "mc_mode=aobmc:me_mode=bidir:vsbmc=1",
                     "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                     "-pix_fmt", "yuv420p", tmp],
                    check=True,
                )
                os.replace(tmp, str(clip_abs))
            sc["clip"] = clip_rel
            sc["clipFrames"] = frames
            sc["clipFps"] = FPS_I2V   # 源帧率：Remotion 用 clipFrames/clipFps 换算真实时长
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            log(f"{i:02d} -> {clip_rel} ({frames}f, {(time.time() - t0) / 60:.1f}min)")
    finally:
        if srv_pid and not args.keep:
            log("关闭 ComfyUI")
            kill_server(srv_pid)

    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"完成，已回写 clip 字段 -> {cfg_path.name}")


if __name__ == "__main__":
    main()
