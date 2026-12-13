#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
短剧流水线（P4 · 全动态 · 约 1 分钟 · 带情绪多角色配音 · 紧凑节奏）

和 P3 小说推文的区别：
  * **每一镜都是图生视频**（不是静态图 + 假运镜）——整片由 Wan2.1 I2V 片段拼接。
  * 节奏紧凑：每镜 2~5 秒，台词即镜头。约 1 分钟 ≈ 12~18 镜。
  * 角色对话带语气：每个角色独立音色（IndexTTS 零样本克隆更佳，情绪随参考音色走）。

复用引擎（不重写）：
  tts_multi.py  -> 多角色配音 + 生成 video.json(type=shot)
  sd_gen.py --engine sdxl -> 每镜关键帧（Juggernaut 写实底模 + IP-Adapter FaceID）
  i2v_gen.py --all -> 把**所有**镜头首帧转成动态片段（Wan2.1 + lightx2v 4步）
  lipsync.py    -> MuseTalk 重绘嘴型（**必须**在 upscale 之前，贴图固定 256x256）
  face_restore.py -> SDXL FaceDetailer 低 denoise 重建脸部细节（补回嘴/皮肤的糊，必须在 lipsync 之后）
  upscale.py    -> RealESRGAN 把 832x480 重建到 1920x1080（消除 i2v 的糊和噪）
  make_video.py -> Remotion 拼接 + 烧字幕（ShotScene 播 clip）
  qc.py -> 抽帧质检

⚠️ 8G 显存两套服务不能共用：
  静帧阶段 ComfyUI 要 --disable-dynamic-vram（关 aimdo）；
  i2v 阶段要 aimdo 开（不加 flag）。本脚本自动切换（起→用→杀）。

用法:
  py tools\\short_drama.py projects\\shortdrama\\<名>\\shots.json                # 全流程
  py tools\\short_drama.py projects\\shortdrama\\<名>\\shots.json --stage tts     # 只配音
  ...   --stage stills | i2v | lipsync | face | upscale | render | qc
  ...   --only 3,5 --force --keep
"""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
COMFY_ROOT = os.environ.get("COMFY_DIR", "/opt/ComfyUI/ComfyUI")
COMFY_PY = os.environ.get("COMFY_PY") or sys.executable
SD_PY = os.environ.get("SD_PY") or sys.executable  # face_gfpgan 用它（gfpgan+torch cu124+insightface）
TOOLS = ROOT / "tools"
DEVNULL = subprocess.DEVNULL


def log(m):
    print(f"[shortdrama {time.strftime('%H:%M:%S')}] {m}", flush=True)


def run(script, *args, **kw):
    cmd = [sys.executable, str(TOOLS / script), *[str(a) for a in args]]
    log("RUN " + " ".join(cmd))
    return subprocess.run(cmd, check=kw.pop("check", True), **kw)


def run_sd(script, *args, **kw):
    cmd = [SD_PY, str(TOOLS / script), *[str(a) for a in args]]
    log("RUN-SD " + " ".join(cmd))
    return subprocess.run(cmd, check=kw.pop("check", True), **kw)


# ---------- ComfyUI 服务（两套 flag） ----------
def comfy_up(timeout=3):
    try:
        with urllib.request.urlopen("http://127.0.0.1:8188/system_stats", timeout=timeout):
            return True
    except Exception:
        return False


def kill_comfy():
    """杀掉所有 ComfyUI main.py 进程，释放显存（切换 flag 前必做）。"""
    try:
        ps = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command",
             "Get-CimInstance Win32_Process | Where-Object {$_.CommandLine -match 'main.py --listen'} | "
             "ForEach-Object { $_.ProcessId }"], text=True)
        pids = [x.strip() for x in ps.splitlines() if x.strip().isdigit()]
        for pid in pids:
            subprocess.run(["taskkill", "/PID", pid, "/T", "/F"], stdout=DEVNULL, stderr=DEVNULL)
        if pids:
            log(f"已关闭 ComfyUI PID: {', '.join(pids)}")
        time.sleep(3)
    except Exception as e:
        log(f"kill_comfy 异常(忽略): {e}")


def start_comfy(disable_dynamic_vram: bool, wait=180):
    if comfy_up():
        return
    logf = open(os.path.join(os.path.dirname(COMFY_ROOT), "comfy-server.log"), "ab")
    argv = [COMFY_PY, "main.py", "--listen", "127.0.0.1", "--port", "8188"]
    if disable_dynamic_vram:
        argv.append("--disable-dynamic-vram")
    log(f"启动 ComfyUI ({'关 aimdo(SDXL)' if disable_dynamic_vram else '开 aimdo(i2v)'}) ...")
    subprocess.Popen(argv, cwd=COMFY_ROOT, stdout=logf, stderr=subprocess.STDOUT,
                     creationflags=0x00000008)
    for _ in range(max(1, wait // 2)):
        time.sleep(2)
        if comfy_up():
            log("ComfyUI 就绪")
            return
    raise SystemExit("[err] ComfyUI 启动超时")


# ---------- 阶段 ----------
def stage_check(shots, strict=False):
    args = [shots]
    if strict:
        args.append("--strict")
    run("adapt_check.py", *args, check=False)


def stage_tts(shots, keep):
    # tts_multi 生成 <ep_dir>/video.json（会丢掉 i2v_prompt/style/negative，下面回填）
    args = [shots]
    if keep:
        args.append("--keep-tts")
    run("tts_multi.py", *args)
    _patch_video_from_shots(shots)


SDXL_NEG = ("lineart, line art, cel shading, anime, cartoon, sketch, doodle, flat color, crude, "
            "rough lines, rough sketch, grain, noise, film grain, jpeg artifacts, lowres, blurry, "
            "text, words, watermark, signature, seal, extra limbs, deformed, bad anatomy, "
            "extra fingers, fused fingers, mutated hand")


def _patch_video_from_shots(shots_path):
    """把 shots.json 的 i2v_prompt/style/negative/scene 合并回 video.json，并应用 locations 场景一致性。"""
    ep_dir = Path(shots_path).parent
    vj = ep_dir / "video.json"
    if not vj.exists():
        return
    shots = json.loads(Path(shots_path).read_text(encoding="utf-8-sig")).get("shots", [])
    video = json.loads(vj.read_text(encoding="utf-8-sig"))
    # 场景表（跨镜头背景一致性）
    series_p = ep_dir.parent / "series.json"
    locations = {}
    characters = {}
    neg_extra = ""
    if series_p.exists():
        try:
            sj = json.loads(series_p.read_text(encoding="utf-8-sig"))
            locations = sj.get("locations", {}) or {}
            characters = sj.get("characters", {}) or {}
            neg_extra = (sj.get("negative_extra") or "").strip()
        except Exception:
            locations = {}
    for idx, sc in enumerate(video.get("scenes", [])):
        if idx >= len(shots):
            break
        sh = shots[idx]
        for k in ("i2v_prompt", "i2v_seed", "style", "negative", "camera", "move",
                  "on_screen", "lip"):
            if sh.get(k) is not None:
                sc[k] = sh[k]
        # 同场景 → 同环境前缀 + 同 seed（背景连贯）
        loc = locations.get(sh.get("scene"))
        if loc:
            prefix = ", ".join(x for x in (loc.get("env", ""), loc.get("palette", "")) if x)
            # 幂等：重复跑回填不会把环境前缀叠两遍
            if prefix and prefix not in (sc.get("visual") or ""):
                sc["visual"] = (prefix + ", " + (sc.get("visual") or "")).strip(", ")
            if loc.get("seed") is not None and sh.get("seed") is None:
                sc["seed"] = loc["seed"]
            sc["scene"] = sh.get("scene")
        # 服装也必须是硬约束：FaceID 只锁脸，不锁衣服。
        # 不把 wardrobe 写进每一镜的 prompt，警帽这种单品就会时有时无。
        cast = sh.get("cast") or ([sc.get("speaker")] if sc.get("speaker") else [])
        ward = ", ".join(
            characters[c]["wardrobe"] for c in cast
            if c in characters and characters[c].get("wardrobe")
        )
        if ward and ward not in (sc.get("visual") or ""):
            sc["visual"] = (sc.get("visual", "") + ", " + ward).strip(", ")
        if cast:
            sc["cast"] = list(cast)
    video.setdefault("style", "realistic")   # Juggernaut 写实底模
    # 负面词：系列级 negative_extra（反日系/反塑料皮）污染所有镜头，单镜 negative 仍可覆盖
    video["negative"] = ", ".join(x for x in (SDXL_NEG, neg_extra) if x)
    vj.write_text(json.dumps(video, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"回填 i2v_prompt/style/negative/scene(场景一致性) -> {vj.name}")


def stage_stills(video_json, only, force):
    # 静帧：关 aimdo（否则 SDXL+hires 色块/发黑）
    kill_comfy()
    start_comfy(disable_dynamic_vram=True)
    try:
        args = [video_json, "--engine", "sdxl"]
        if only:
            args += ["--only", only]
        run("sd_gen.py", *args)
    finally:
        kill_comfy()


def stage_i2v(video_json, only, force, keep):
    # i2v：开 aimdo（Wan 14B 才塞得进 8G）。i2v_gen 自起自停；若上一阶段残留先清。
    kill_comfy()
    args = [video_json, "--all"]
    if only:
        args += ["--only", only]
    if force:
        args += ["--force"]
    if keep:
        args += ["--keep"]
    run("i2v_gen.py", *args)


def stage_lipsync(video_json, only, force, keep, engine="latentsync", steps=20, guidance=1.5, no_deepcache=False):
    # 口型引擎要独占 8G：先杀 ComfyUI（i2v 阶段刚跑完，服务可能还在）
    kill_comfy()
    args = [video_json, "--engine", engine, "--steps", str(steps),
            "--guidance", str(guidance)]
    if no_deepcache:
        args.append("--no-deepcache")
    if only:
        args += ["--only", only]
    if force:
        args += ["--force"]
    run("lipsync.py", *args)


def stage_face_still(video_json, only, force, keep=False):
    """在静帧上修脸（1 张/镜）——i2v 从清晰的脸开始，帧间才稳定。
    这是 2026-12-11 的新默认；逐帧修脸只在 --per-frame-face 时用。"""
    args = [video_json]
    if only:
        args += ["--only", only]
    if force:
        args += ["--force"]
    if keep:
        args += ["--keep"]
    run("face_still.py", *args)


def stage_face_restore(video_json, only, force, engine="gfpgan"):
    # 必须在 lipsync 之后（会改嘴）、upscale 之前（补出来的细节要一起放大）
    # MuseTalk 出的嘴部是 256x256 贴图 → 嘴糊的根因。
    # 默认引擎 gfpgan（GFPGANv1.4 逐帧快速重建，~0.7s/帧，blend 0.7 保皮肤纹理）；
    # --face-engine sdxl 切回旧的 SDXL FaceDetailer（更慢但唇纹更强，需 series.json 参考图）。
    kill_comfy()  # 释放显存
    if engine == "sdxl":
        args = [video_json]
        if only:
            args += ["--only", only]
        if force:
            args += ["--force"]
        run("face_restore.py", *args)
    else:
        args = [video_json, "--blend", "0.7"]
        if only:
            args += ["--only", only]
        if force:
            args += ["--force"]
        run_sd("face_gfpgan.py", *args)


def stage_upscale(video_json, only, force):
    # 必须在 lipsync 之后：MuseTalk 贴图固定 256x256，先超分等于把糊放大
    args = [video_json]
    if only:
        args += ["--only", only]
    if force:
        args += ["--force"]
    run("upscale.py", *args)


def stage_render(video_json):
    run("make_video.py", video_json, "--no-tts", "--align", "--no-sfx")


def stage_sfx(video_json, plan=None, auto=True):
    args = [video_json, "--in-place"]
    if plan:
        args += ["--plan", plan]
    elif auto:
        args += ["--auto"]
    run("sfx_mix.py", *args)


def stage_qc(ep_dir):
    final = ep_dir / "out" / "final.mp4"
    if final.exists():
        run("qc.py", str(final))
    else:
        log(f"未找到 {final}，跳过 QC")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("shots", help="projects/shortdrama/<名>/.../shots.json")
    ap.add_argument("--stage", choices=["all", "check", "tts", "stills", "facestill", "i2v", "lipsync", "face", "upscale",
                                        "render", "sfx", "qc"], default="all")
    ap.add_argument("--only", default="", help="逗号分隔幕号，传 stills/i2v 局部重跑")
    ap.add_argument("--force", action="store_true", help="i2v 已有片段也重出")
    ap.add_argument("--keep", action="store_true", help="不关 TTS/ComfyUI 进程")
    ap.add_argument("--per-frame-face", action="store_true",
                    help="旧行为：i2v 之后逐帧修脸（慢且脸会抖，仅在静帧修脸无效时再用）")
    ap.add_argument("--no-face", action="store_true",
                    help="跳过 lipsync 后的逐帧修脸阶段（更快，但保留 MuseTalk 256 嘴糊）")
    ap.add_argument("--face-engine", choices=["gfpgan", "sdxl"], default="gfpgan",
                    help="修脸引擎：gfpgan（默认，GFPGANv1.4 快速重建）或 sdxl（SDXL FaceDetailer，慢）")
    ap.add_argument("--keep-servers", action="store_true",
                    help="整集连续跑：ComfyUI 不逐镜重启（省 ~35s/镜），结束时统一关闭")
    ap.add_argument("--lipsync-engine", choices=["latentsync", "musetalk"], default="latentsync",
                    help="口型引擎：latentsync（默认，扩散 25fps，嘴更自然）/ musetalk（旧，30fps 贴图）")
    ap.add_argument("--ls-steps", type=int, default=20, help="LatentSync 推理步数")
    ap.add_argument("--ls-guidance", type=float, default=1.5, help="LatentSync guidance_scale")
    ap.add_argument("--ls-no-deepcache", action="store_true", help="LatentSync 关 DeepCache")
    ap.add_argument("--no-sfx", action="store_true", help="不混环境音/拟音/BGM")
    ap.add_argument("--sfx-plan", default="", help="指定 sfx.json；默认按台词/场景自动生成")
    ap.add_argument("--strict-adapt", action="store_true", help="改编质检有硬伤时中止")
    args = ap.parse_args()

    shots = str(Path(args.shots).resolve())
    ep_dir = Path(shots).parent
    video_json = str(ep_dir / "video.json")

    # 新默认顺序：静帧上修脸（1 张/镜）→ i2v → 口型 → 逐帧修脸(补 MuseTalk 256 嘴糊) → 超分 → 渲染
    # face 默认开启：MuseTalk 用 256×256 贴嘴，嘴部注定发虚；face 阶段逐帧 SDXL FaceDetailer 低降噪补回。
    # 想跳过（快，但嘴糊）用 --no-face；--per-frame-face 保留兼容。
    stages = ([args.stage] if args.stage != "all"
              else ["check", "tts", "stills", "facestill", "i2v", "lipsync", "face", "upscale", "render", "sfx", "qc"])
    if args.no_face and "face" in stages:
        stages.remove("face")
    if args.per_frame_face and args.stage == "all" and "face" not in stages:
        stages.insert(stages.index("upscale"), "face")
    log(f"计划阶段: {' -> '.join(stages)}")

    for st in stages:
        log(f"===== 阶段 {st} =====")
        if st == "tts":
            stage_tts(shots, args.keep)
        elif st == "check":
            stage_check(shots, args.strict_adapt)
        elif st == "stills":
            if not Path(video_json).exists():
                raise SystemExit("[err] 缺 video.json，先跑 --stage tts")
            stage_stills(video_json, args.only, args.force)
        elif st == "facestill":
            if not Path(video_json).exists():
                raise SystemExit("[err] 缺 video.json")
            stage_face_still(video_json, args.only, args.force,
                             keep=args.keep or args.keep_servers)
        elif st == "i2v":
            if not Path(video_json).exists():
                raise SystemExit("[err] 缺 video.json")
            stage_i2v(video_json, args.only, args.force,
                      args.keep or args.keep_servers)
        elif st == "lipsync":
            if not Path(video_json).exists():
                raise SystemExit("[err] 缺 video.json")
            stage_lipsync(video_json, args.only, args.force, args.keep,
                          engine=args.lipsync_engine, steps=args.ls_steps,
                          guidance=args.ls_guidance, no_deepcache=args.ls_no_deepcache)
        elif st == "face":
            if not Path(video_json).exists():
                raise SystemExit("[err] 缺 video.json")
            stage_face_restore(video_json, args.only, args.force, args.face_engine)
        elif st == "upscale":
            if not Path(video_json).exists():
                raise SystemExit("[err] 缺 video.json")
            stage_upscale(video_json, args.only, args.force)
        elif st == "render":
            stage_render(video_json)
        elif st == "sfx":
            if not Path(video_json).exists():
                raise SystemExit("[err] 缺 video.json")
            if args.no_sfx:
                log("已指定 --no-sfx，跳过")
            else:
                stage_sfx(video_json, args.sfx_plan or None, auto=not args.sfx_plan)
        elif st == "qc":
            stage_qc(ep_dir)
    log(f"完成。成片: {ep_dir / 'out' / 'final.mp4'}")


if __name__ == "__main__":
    main()
