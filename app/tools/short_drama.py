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
  upscale.py    -> RealESRGAN 把 1280x704 重建到 1920x1080（消除 i2v 的糊和噪；默认预览跳过）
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
        if sys.platform == "win32":
            ps = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command",
                 "Get-CimInstance Win32_Process | Where-Object {$_.CommandLine -match 'main.py --listen'} | "
                 "ForEach-Object { $_.ProcessId }"], text=True)
            pids = [x.strip() for x in ps.splitlines() if x.strip().isdigit()]
            for pid in pids:
                subprocess.run(["taskkill", "/PID", pid, "/T", "/F"], stdout=DEVNULL, stderr=DEVNULL)
        else:
            out = subprocess.run(["pgrep", "-f", r"ComfyUI/main\.py|main\.py --listen"],
                                 capture_output=True, text=True).stdout
            pids = [x for x in out.split() if x.strip().isdigit()]
            for pid in pids:
                try:
                    os.kill(int(pid), 9)
                except Exception:
                    pass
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
    detach = ({"creationflags": 0x00000008} if sys.platform == "win32"
              else {"start_new_session": True})
    subprocess.Popen(argv, cwd=COMFY_ROOT, stdout=logf, stderr=subprocess.STDOUT, **detach)
    for _ in range(max(1, wait // 2)):
        time.sleep(2)
        if comfy_up():
            log("ComfyUI 就绪")
            return
    raise SystemExit("[err] ComfyUI 启动超时")


# ---------- 阶段 ----------
def _is_cinema(shots_path):
    """cinema-v2：screenplay.json 编译出来的 shots.json / video.json 带 format=cinema-v2。"""
    p = Path(shots_path)
    for cand in (p, p.parent / "shots.json", p.parent / "video.json"):
        try:
            if cand.is_file():
                d = json.loads(cand.read_text(encoding="utf-8-sig"))
                if str(d.get("format") or "").startswith("cinema"):
                    return True
        except Exception:
            pass
    return False


def stage_check(shots, strict=False):
    if _is_cinema(shots):
        ep_dir = Path(shots).parent
        sp = ep_dir / "screenplay.json"
        if sp.is_file():
            run("cinema_prep.py", str(sp), "--compile", "--strict")
        else:
            log("cinema-v2：缺 screenplay.json，跳过 cinema_prep 校验")
        return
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
    sj = {}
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
        # shots 里显式写 "cast": null 表示画面里没人（旁白空镜/道具特写），
        # 不能拿 speaker（旁白）兜底，否则 i2v 会给空镜跑生成、QC 也会误判。
        if "cast" in sh:
            cast = [c for c in (sh.get("cast") or []) if c in characters]
        else:
            spk = sc.get("speaker")
            cast = [spk] if spk in characters else []
        ward = ", ".join(
            characters[c]["wardrobe"] for c in cast
            if c in characters and characters[c].get("wardrobe")
        )
        if ward and ward not in (sc.get("visual") or ""):
            sc["visual"] = (sc.get("visual", "") + ", " + ward).strip(", ")
        sc["cast"] = list(cast)
    video.setdefault("style", "realistic")   # Juggernaut 写实底模
    # 交付节奏/成片样式参数必须从 series.json 同步进 video.json：
    # 旧版只在 tts_multi 里写一次，老项目重跑 patch 后仍会退回 gap_ms 留白 + 白闪 + HUD。
    if sj:
        shortdrama = sj.get("kind") == "shortdrama"
        if sj.get("fps") is not None:
            video["fps"] = int(sj["fps"])
        if sj.get("gap_ms") is not None:
            video["gap_ms"] = int(sj["gap_ms"])
        ov = sj.get("overlap_ms")
        if ov is not None or shortdrama:
            video["overlap_ms"] = int(ov if ov is not None else 150)
        video["hud"] = bool(sj.get("hud", not shortdrama))
        video["flash"] = bool(sj.get("flash", not shortdrama))
        video["show_speaker"] = bool(sj.get("show_speaker", not shortdrama))
        sub_cfg = sj.get("subtitle") or {}
        sub = dict(video.get("subtitle") or {})
        sub.setdefault("font_size", 40 if shortdrama else 18)
        sub.setdefault("margin_v", 76 if shortdrama else 42)
        sub.setdefault("box", False)
        sub.setdefault("outline", 3)
        sub.setdefault("max_chars", 16)
        for k in ("font_size", "margin_v", "box", "outline", "max_chars", "font"):
            if k in sub_cfg:
                sub[k] = sub_cfg[k]
        video["subtitle"] = sub
    # 负面词：系列级 negative_extra（反日系/反塑料皮）污染所有镜头，单镜 negative 仍可覆盖
    video["negative"] = ", ".join(x for x in (SDXL_NEG, neg_extra) if x)
    vj.write_text(json.dumps(video, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"回填 i2v_prompt/style/negative/scene(场景一致性) -> {vj.name}")


def stage_stills(video_json, only, force):
    # 静帧：关 aimdo（否则 SDXL+hires 色块/发黑）
    kill_comfy()
    start_comfy(disable_dynamic_vram=True)
    try:
        if _is_cinema(video_json):
            ep_dir = Path(video_json).parent
            args = [str(ep_dir)]
            if only:
                args += ["--only", only]
            if force:
                args.append("--force")
            run("cinema_stills.py", *args)
            return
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


def stage_upscale(video_json, only, force, batch=0, fast=False):
    # 必须在 lipsync 之后：MuseTalk 贴图固定 256x256，先超分等于把糊放大
    args = [video_json]
    if only:
        args += ["--only", only]
    if force:
        args += ["--force"]
    if batch:
        args += ["--batch", str(batch)]
    if fast:
        args.append("--fast")
    run("upscale.py", *args)


def stage_normalize(video_json):
    """把 25fps 口型片段光流补帧到 30fps，避免整片 5:6 顿挫（红果 30fps 流畅基线）。"""
    fps = 30
    try:
        fps = int(json.loads(Path(video_json).read_text(encoding="utf-8-sig")).get("fps", 30))
    except Exception:
        pass
    run("normalize_clips.py", video_json, "--fps", str(fps), "--interp")


def stage_castcheck(video_json):
    """角色一致性卡口（静帧 + 成片片段抽帧）：对不上参考脸/双人镜缺人直接拦截渲染。"""
    run("check_cast.py", video_json, "--mode", "both")


def stage_scenecheck(video_json):
    """cinema-v2 场景一致性卡口：同场镜头背景必须锁定在同一张 plate 的裁切。"""
    if not _is_cinema(video_json):
        log("非 cinema-v2，跳过 scenecheck")
        return
    run("check_scene_consistency.py", str(Path(video_json).parent), "--clips")


def stage_motion(video_json):
    """渲染前的动态完整性卡口：静帧总时长占比 >10% 直接失败，避免整片割裂。"""
    share = os.environ.get("AV_MAX_STATIC_SHARE", "0.10")
    run("check_motion.py", video_json, "--max-static-share", share)


def stage_render(video_json, quality="final"):
    args = [video_json, "--no-tts", "--align", "--no-sfx"]
    if quality == "preview":
        # 720p 预览：跳过超分，Remotion 直接按 2/3 输出（1280x720）
        args += ["--scale", "0.6666666666666666"]
    run("make_video.py", *args)


def resolve_quality(video_json):
    """auto：已经全部超分过 -> final；否则默认 preview（迭代阶段先看 720p）。"""
    try:
        cfg = json.loads(Path(video_json).read_text(encoding="utf-8-sig"))
    except Exception:
        return "preview"
    clips = [s for s in (cfg.get("scenes") or []) if s.get("clip")]
    if clips and all(s.get("upscaled") for s in clips):
        return "final"
    return "preview"


def stage_sfx(video_json, plan=None, auto=True):
    args = [video_json, "--in-place"]
    if plan:
        args += ["--plan", plan]
    elif auto:
        args += ["--auto"]
    run("sfx_mix.py", *args)


def stage_qc(ep_dir, video_json=None):
    final = ep_dir / "out" / "final.mp4"
    if video_json and Path(video_json).exists():
        # 交付前再查一次运动完整性（只报告，不重复中断）
        run("check_motion.py", video_json, "--max-static-share", "1.0", "--warn-only",
            check=False)
    if final.exists():
        run("qc.py", str(final))
    else:
        log(f"未找到 {final}，跳过 QC")



DRAMA_STAGES = ["bible", "lora", "plates", "tts", "stills", "i2v", "dc", "lipsync", "edit", "qc"]


def _drama_stage_script(ep_dir, shots_path):
    return str(Path(shots_path).resolve())


def run_drama_anime(shots_path, stage="all", only="", force=False, start_from=""):
    """P5 drama_anime 新流程（默认 P4 不动）。"""
    sp = str(Path(shots_path).resolve())
    ep_dir = Path(sp).parent
    if stage not in ("all",) + ():
        stages = [stage]
    else:
        stages = list(DRAMA_STAGES)
    if start_from:
        if start_from not in DRAMA_STAGES:
            raise SystemExit(f"[err] --from 未知阶段 {start_from}，可选: {', '.join(DRAMA_STAGES)}")
        stages = stages[stages.index(start_from):]
    log(f"[drama_anime] 阶段: {' -> '.join(stages)}")
    for st in stages:
        log(f"===== drama_anime 阶段 {st} =====")
        if st == "bible":
            run("asset_bible.py", sp, "--check")
        elif st == "lora":
            bible = __import__("asset_bible")
            try:
                b = bible.load_bible(ep_dir)
                for ch in (b.get("characters") or []).values():
                    lrel = ch.get("lora")
                    if lrel and not (ep_dir / lrel).is_file():
                        log(f"[lora] {ch.get('id')} 尚无 LoRA ({lrel})，跳过训练（可手动跑 tools/train_lora.sh）")
            except Exception as e:
                log(f"[lora] skip: {e}")
        elif st == "plates":
            args = ["scene_plates.py", sp]
            if force: args.append("--force")
            run(*args)
        elif st == "tts":
            run("drama_tts.py", sp)
        elif st == "stills":
            args = ["make_keyframes.py", sp]
            if only: args += ["--only", only]
            if force: args += ["--force"]
            run(*args)
        elif st == "i2v":
            args = ["drama_i2v.py", sp]
            if only: args += ["--only", only]
            if force: args += ["--force"]
            run(*args)
        elif st == "dc":
            args = ["dynamic_comic.py", sp]
            if only: args += ["--only", only]
            if force: args += ["--force"]
            run(*args)
        elif st == "lipsync":
            args = ["lipsync.py", sp, "--mode", "drama_anime"]
            if only: args += ["--only", only]
            if force: args += ["--force"]
            run(*args)
        elif st == "edit":
            run("edit.py", sp)
        elif st == "qc":
            run("drama_qc.py", sp)
    log(f"[drama_anime] 完成。成片: {ep_dir / 'out' / 'final.mp4'}")


JIMENG_PRO_STAGES = ["script", "audio", "plates", "stills", "i2v", "dc", "lipsync", "edit", "qc"]
PRO_EXTRA_STAGE_ALIASES = {
    "tts": "audio", "render": "edit", "sfx": "audio",
}


def _resolve_pro_target(target):
    p = Path(target).resolve()
    if p.is_file():
        ep_dir = p.parent
        custom_script = str(p) if p.name == "script.json" else ""
    else:
        ep_dir = p
        custom_script = ""
    return ep_dir, custom_script


def run_jimeng_pro(target, stage="all", only="", force=False, start_from="", script_arg=""):
    """P6 jimeng_pro 电影化竖屏短视频流程（音频先行 → 反向分镜 → 出图/动态 → 剪辑 → 专项 QC）。"""
    ep_dir, custom_script = _resolve_pro_target(target)
    script_arg = script_arg or custom_script
    st = PRO_EXTRA_STAGE_ALIASES.get(stage, stage)
    if st == "all":
        stages = list(JIMENG_PRO_STAGES)
    elif st in JIMENG_PRO_STAGES:
        stages = [st]
    else:
        raise SystemExit(f"[err] jimeng_pro 不支持阶段 {stage!r}，可选: all, {', '.join(JIMENG_PRO_STAGES)}")
    if start_from:
        sf = PRO_EXTRA_STAGE_ALIASES.get(start_from, start_from)
        if sf not in JIMENG_PRO_STAGES:
            raise SystemExit(f"[err] --from 未知阶段 {start_from}，可选: {', '.join(JIMENG_PRO_STAGES)}")
        stages = stages[stages.index(sf):]
    sb_path = ep_dir / "storyboard.json"
    log(f"[jimeng_pro] EP目录: {ep_dir}")
    log(f"[jimeng_pro] 阶段: {' -> '.join(stages)}")

    for s in stages:
        log(f"===== jimeng_pro 阶段 {s} =====")
        if s == "script":
            args = ["pro_script.py", str(ep_dir), "--compile"]
            if script_arg:
                args += ["--script", script_arg]
            run(*args)
        elif s == "audio":
            if not sb_path.is_file():
                raise SystemExit(f"[jimeng_pro] 缺少 {sb_path}（先跑 script 阶段）")
            args = ["pro_audio.py", str(sb_path)]
            run(*args)
        elif s == "plates":
            args = ["scene_plates.py", str(sb_path)]
            if force:
                args.append("--force")
            run(*args)
        elif s == "stills":
            args = ["make_keyframes.py", str(sb_path)]
            if only:
                args += ["--only", only]
            if force:
                args.append("--force")
            run(*args)
        elif s == "i2v":
            args = ["drama_i2v.py", str(sb_path)]
            if only:
                args += ["--only", only]
            if force:
                args.append("--force")
            run(*args)
        elif s == "dc":
            args = ["dynamic_comic.py", str(sb_path)]
            if only:
                args += ["--only", only]
            if force:
                args.append("--force")
            run(*args)
        elif s == "lipsync":
            args = ["lipsync.py", str(sb_path), "--mode", "drama_anime"]
            if only:
                args += ["--only", only]
            if force:
                args.append("--force")
            run(*args)
        elif s == "edit":
            run("edit.py", str(sb_path))
        elif s == "qc":
            args = ["pro_qc.py", str(sb_path)]
            run(*args)
    log(f"[jimeng_pro] 完成。成片: {ep_dir / 'out' / 'final.mp4'} · 报告: {ep_dir / 'out' / 'pro_qc_report.md'}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("shots", help="projects/shortdrama/<名>/.../shots.json（pro 模式可传 ep 目录/script.json/storyboard.json）")
    ap.add_argument("--mode", choices=["short_drama", "drama_anime", "jimeng_pro"], default="short_drama",
                    help="流程模式：short_drama=默认 P4 旧流程；drama_anime=P5 新流程；jimeng_pro=P6 竖屏电影化")
    ap.add_argument("--script", default="", help="jimeng_pro：显式指定 script.json（默认 <ep>/script.json）")
    ap.add_argument("--from", dest="start_from", default="",
                    help="drama_anime/pro：从指定阶段开始（pro: script|audio|plates|stills|i2v|dc|lipsync|edit|qc）")
    ap.add_argument("--stage", choices=["all", "check", "tts", "stills", "facestill", "i2v", "lipsync", "face", "upscale",
                                        "normalize", "motion", "castcheck", "scenecheck", "render", "sfx", "qc",
                                        "bible", "lora", "plates", "dc", "edit", "script", "audio"], default="all")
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
    ap.add_argument("--final", action="store_true",
                    help="成片模式：RealESRGAN 超分到 1080p（慢，交付用）")
    ap.add_argument("--preview", action="store_true",
                    help="预览模式：720p，跳过超分（默认；迭代阶段用）")
    ap.add_argument("--upscale-batch", type=int, default=0,
                    help="超分每批帧数（0=upscale.py 默认：torch 引擎 1；调大不提速只吃显存）")
    ap.add_argument("--fast-upscale", action="store_true",
                    help="超分换更快的模型（细节略软）")
    args = ap.parse_args()

    if args.final and args.preview:
        raise SystemExit("[err] --final 和 --preview 只能选一个")

    shots = str(Path(args.shots).resolve())
    ep_dir = Path(shots).parent
    mode = args.mode
    env_mode = os.environ.get("PIPELINE_MODE", "")
    if mode == "short_drama" and env_mode in ("drama_anime", "jimeng_pro"):
        mode = env_mode
    if mode == "jimeng_pro":
        run_jimeng_pro(shots, stage=args.stage, only=args.only, force=args.force,
                       start_from=args.start_from, script_arg=args.script)
        return
    if mode == "drama_anime":
        run_drama_anime(shots, stage=args.stage, only=args.only, force=args.force,
                        start_from=args.start_from)
        return
    video_json = str(ep_dir / "video.json")

    # auto：全部超分过才按 1080p 渲染，否则走 720p 预览。
    # 这样 `--stage render` 不会把没超分的素材硬拉成 1080p 糊片。
    quality = "final" if args.final else ("preview" if args.preview else resolve_quality(video_json))

    # 新默认顺序：静帧上修脸（1 张/镜）→ i2v → 口型 → 逐帧修脸(补 MuseTalk 256 嘴糊) → 超分 → 渲染
    # face 默认开启：MuseTalk 用 256×256 贴嘴，嘴部注定发虚；face 阶段逐帧 SDXL FaceDetailer 低降噪补回。
    # 想跳过（快，但嘴糊）用 --no-face；--per-frame-face 保留兼容。
    stages = ([args.stage] if args.stage != "all"
              else ["check", "tts", "stills", "facestill", "i2v", "lipsync", "face", "upscale",
                    "normalize", "motion", "castcheck", "scenecheck", "render", "sfx", "qc"])
    if args.stage == "all" and quality == "preview" and "upscale" in stages:
        stages.remove("upscale")
        log("预览模式：跳过 upscale（原生 720p 素材直接渲染）")
    if args.no_face and "face" in stages:
        stages.remove("face")
    if _is_cinema(shots) and "facestill" in stages:
        # cinema-v2 关键帧由 cinema_stills 用 FaceID+masked inpaint 直接出，背景必须逐像素锁定；
        # face_still 会重绘整块脸部裁切并回贴，可能改动人物边缘背景 → 新流程跳过。
        stages.remove("facestill")
        log("cinema-v2：跳过 facestill（关键帧已带 FaceID，背景像素锁定）")
    if args.per_frame_face and args.stage == "all" and "face" not in stages:
        anchor = stages.index("upscale") if "upscale" in stages else stages.index("render")
        stages.insert(anchor, "face")
    log(f"画质模式: {quality}（{'1080p 成片' if quality == 'final' else '720p 预览'}）")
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
            stage_upscale(video_json, args.only, args.force,
                          batch=args.upscale_batch, fast=args.fast_upscale)
        elif st == "normalize":
            if not Path(video_json).exists():
                raise SystemExit("[err] 缺 video.json")
            stage_normalize(video_json)
        elif st == "motion":
            if not Path(video_json).exists():
                raise SystemExit("[err] 缺 video.json")
            stage_motion(video_json)
        elif st == "castcheck":
            if not Path(video_json).exists():
                raise SystemExit("[err] 缺 video.json")
            stage_castcheck(video_json)
        elif st == "scenecheck":
            if not Path(video_json).exists():
                raise SystemExit("[err] 缺 video.json")
            stage_scenecheck(video_json)
        elif st == "render":
            stage_render(video_json, quality)
        elif st == "sfx":
            if not Path(video_json).exists():
                raise SystemExit("[err] 缺 video.json")
            if args.no_sfx:
                log("已指定 --no-sfx，跳过")
            else:
                stage_sfx(video_json, args.sfx_plan or None, auto=not args.sfx_plan)
        elif st == "qc":
            stage_qc(ep_dir, video_json)
    log(f"完成。成片: {ep_dir / 'out' / 'final.mp4'}")


if __name__ == "__main__":
    main()
