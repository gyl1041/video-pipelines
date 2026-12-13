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

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
COMFY_ROOT = os.environ.get("COMFY_DIR", "/opt/ComfyUI/ComfyUI")
COMFY_PY = os.environ.get("COMFY_PY") or sys.executable
sys.path.insert(0, os.environ.get("COMFY_ROOT", "/opt/ComfyUI"))
sys.path.insert(0, os.environ.get("AI_TOOLS", str(Path(__file__).resolve().parent)))
from asset_route import ensure_link  # noqa: E402  (片段落项目目录，public 用 junction)
sys.stdout.reconfigure(encoding="utf-8")

import wan21_i2v as w  # noqa: E402  (Wan2.1 引擎：build_workflow / run / upload_image)
import wan22_5b_i2v as w22  # noqa: E402  (Wan2.2 TI2V-5B 720p 引擎)
import camera_moves as cam  # noqa: E402  (运镜提示词：按剧情给每镜配运镜)
from comfy_client import ComfyClient  # noqa: E402

DEFAULT_LORA = r"Lightx2v\lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors"
DEFAULT_LORA_W22 = r"Wan22-Turbo\Wan22_TI2V_5B_Turbo_lora_rank_64_fp16.safetensors"
FPS_I2V = 16            # wan21 源帧率
FPS_W22 = 24            # wan22 原生帧率
MAX_FRAMES = 81          # 两引擎实用上限（约 3.4~5s），再长显存/时间吃不消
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


def scene_frames(sc, cues, idx, default=65, fps=FPS_I2V):
    """有 cues.json 就按该幕时长算帧（封顶 MAX_FRAMES），否则用 default。"""
    if cues and idx < len(cues):
        dur_ms = cues[idx].get("dur") or 0
        if dur_ms:
            return snap_frames(round(dur_ms / 1000.0 * fps))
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
    ap.add_argument("--engine", default="wan21", choices=["wan21", "wan22"],
                    help="i2v 引擎：wan21=14B 480p(默认)，wan22=TI2V-5B 720p")
    ap.add_argument("--size", default="")
    ap.add_argument("--lora", default="")
    ap.add_argument("--lora-strength", type=float, default=1.0)
    ap.add_argument("--steps", type=int, default=0, help="0=按引擎默认（都是4）")
    ap.add_argument("--cfg", type=float, default=0.0, help="0=按引擎默认（都是1.0）")
    ap.add_argument("--shift", type=float, default=8.0)
    ap.add_argument("--motion-suffix", default="",
                    help="额外追加到所有 i2v prompt 末尾的描述（默认空：运镜句由 camera_moves 按剧情给）")
    ap.add_argument("--no-camera-move", action="store_true",
                    help="不用运镜库，直接用 i2v_prompt + motion-suffix（旧行为）")
    ap.add_argument("--interp-fps", type=int, default=30,
                    help="把源片段光流补帧到该帧率（30=成片流畅；0=不补）")
    ap.add_argument("--force", action="store_true", help="已有 clip 也重出")
    ap.add_argument("--keep", action="store_true", help="跑完不关 ComfyUI")
    ap.add_argument("--no-still-zoom", action="store_true",
                    help="关闭「道具/空镜用静帧运镜」规则（默认开启：无人物镜不跑 i2v，避免手部幻觉）")
    args = ap.parse_args()

    # ---- 引擎默认值 ----
    W22 = args.engine == "wan22"
    if W22:
        args.size = args.size or "1280x704"
        args.lora = args.lora or DEFAULT_LORA_W22
        w_step_default, w_cfg_default, fps_src = 4, 1.0, FPS_W22
    else:
        args.size = args.size or "832x480"
        args.lora = args.lora or DEFAULT_LORA
        w_step_default, w_cfg_default, fps_src = 4, 1.0, FPS_I2V
    args.steps = args.steps or w_step_default
    args.cfg = args.cfg or w_cfg_default
    log(f"引擎={args.engine} {args.size} {args.steps}步 cfg={args.cfg} lora={args.lora}")

    cfg_path = Path(args.config).resolve()
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    proj = cfg_path.parent.name
    public = ROOT / "public"
    # 规范化：真实片段在项目目录 clips/，public/clips/<proj> 用 junction 指过来
    clip_dir = cfg_path.parent / "clips"
    ensure_link(public / "clips" / proj, clip_dir)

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

    # 运镜决策：整集一起算（开场/收尾/空镜/人物登场/情绪张力/台词长短都会影响），
    # 让同一集里不会一路 "镜头极缓推近"（那正是「AI 味」的来源）
    plan = cam.plan(cfg["scenes"])

    c, srv_pid = ensure_server()
    try:
        for i, sc, src_path, clip_rel, clip_abs in todo:
            frames = args.frames or scene_frames(sc, cues, i - 1, fps=fps_src)
            # 道具/空镜（无人物 cast 且未显式要求 i2v）不跑 i2v：
            # Wan 在手/道具特写上会幻觉出多指、断手、指节粘连。
            # 改用静帧缓慢推近（zoompan），画面干净且绝对无畸形，且不受 81 帧上限约束。
            if (not sc.get("cast")) and not sc.get("i2v") and sc.get("src") and not args.no_still_zoom:
                cdur = None
                if cues and i - 1 < len(cues) and cues[i - 1].get("dur"):
                    cdur = cues[i - 1]["dur"] / 1000.0
                sec = max(0.8, cdur if cdur else frames / float(fps_src))
                log(f"{i:02d} 道具/空镜 → 静帧运镜（跳过 i2v，杜绝手部幻觉） {sec:.2f}s")
                zf = make_zoompan(src_path, clip_abs, sec, fps=30, wd=wpx, hd=hpx)
                sc["clip"] = clip_rel
                sc["clipFrames"] = zf
                sc["clipFps"] = 30
                sc["still"] = True
                cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
                log(f"{i:02d} -> {clip_rel} ({zf}f @30fps, 静帧运镜)")
                continue
            if args.no_camera_move:
                prompt = clip_prompt(sc, args.motion_suffix)
                move_key, move_why = "", ""
            else:
                move_key, move_why = plan[i - 1]
                prompt = cam.compose(sc.get("i2v_prompt") or sc.get("visual") or "", move_key)
                if args.motion_suffix:
                    prompt = f"{prompt}，{args.motion_suffix}"
            seed = int(sc.get("i2v_seed", (hash(clip_rel) & 0x7FFFFFFF)))
            t0 = time.time()
            log(f"{i:02d} 运镜 {move_why}" if move_key else f"{i:02d} 生成中")
            log(f"{i:02d} 生成中 {wpx}x{hpx} {frames}f {args.steps}步 seed={seed}")
            if W22:
                name = w22.upload_image(c, str(src_path))
                wf = w22.build_workflow(
                    name, prompt, w22.NEG, wpx, hpx, frames, args.steps, seed,
                    cfg=args.cfg, shift=args.shift, lora=args.lora,
                    lora_strength=args.lora_strength, sampler="uni_pc",
                    decode_mode="separate",
                )
                outs = w22.run(c, wf)
            else:
                name = w.upload_image(c, str(src_path))
                wf, _ = w.build_workflow(
                    name, prompt, w.NEG, wpx, hpx, frames, args.steps, seed,
                    cfg=args.cfg, lora=args.lora, lora_strength=args.lora_strength, shift=args.shift,
                )
                outs = w.run(c, wf)
            it = outs[-1]
            root = "output" if it.get("type") == "output" else "temp"
            src_mp4 = os.path.join(w.COMFY_ROOT, root, it.get("subfolder", ""), it["filename"])
            if W22 and src_mp4.lower().endswith(".latent"):
                # 解码前让 ComfyUI 卸载模型，避免和独立解码进程抢显存（8G 卡）
                try:
                    import urllib.request as _ur
                    _req = _ur.Request(
                        "http://127.0.0.1:8188/free",
                        data=b'{"unload_models":true,"free_memory":true}',
                        headers={"Content-Type": "application/json"}, method="POST")
                    _ur.urlopen(_req, timeout=5).read()
                except Exception:
                    pass
                log(f"{i:02d} 独立解码 720p …")
                subprocess.run([(os.environ.get("COMFY_PY") or sys.executable), r"E:\ComfyUI\decode_latent.py",
                                src_mp4, str(clip_abs), "--fps", str(fps_src)], check=True)
            else:
                w.to_mp4(src_mp4, str(clip_abs), fps=fps_src)
            # 16fps → 30fps 光流补帧：Wan 直出 16fps，混进 30fps 时间轴会明显顿
            if args.interp_fps and args.interp_fps > fps_src:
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
            if move_key:
                sc["move"] = move_key          # 记下来，重跑/排查时能看到这一镜为什么这么动
            sc["clip"] = clip_rel
            sc["clipFrames"] = frames
            sc["clipFps"] = fps_src   # 源帧率：Remotion 用 clipFrames/clipFps 换算真实时长
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            log(f"{i:02d} -> {clip_rel} ({frames}f @{fps_src}fps, {(time.time() - t0) / 60:.1f}min)")
    finally:
        if srv_pid and not args.keep:
            log("关闭 ComfyUI")
            kill_server(srv_pid)

    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"完成，已回写 clip 字段 -> {cfg_path.name}")


def make_zoompan(src, dst, seconds, fps=30, wd=1280, hd=704):
    """道具/空镜：静帧做缓慢推近运镜，替代 i2v，避免生成模型幻觉出畸形手/多指。
    返回输出帧数。"""
    seconds = max(0.8, float(seconds))
    subprocess.run([
        w.FFMPEG, "-y", "-v", "error", "-loop", "1", "-i", str(src),
        "-t", f"{seconds:.3f}",
        "-vf", (f"scale={wd*2}:{hd*2},"
                "zoompan=z='min(zoom+0.0009,1.18)':"
                "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"d=1:s={wd}x{hd}:fps={fps}"),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
        "-pix_fmt", "yuv420p", str(dst)], check=True)
    return max(1, int(round(seconds * fps)))


if __name__ == "__main__":
    main()