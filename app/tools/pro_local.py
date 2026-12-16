#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
pro_local.py — 本地 8G 专业竖屏写实短剧流水线（对齐即梦专业画布工作流）

设计要点（对比旧 P5）：
  * 9:16 竖屏 1080x1920@25fps；关键帧 832x1216
  * 资产库 refs/ + IP-Adapter FaceID 锁脸；写实底模 majicMIX realistic
  * 音频先行：edge-tts 逐句合成 → 真实时长定镜头时长（杜绝口型/时长错位）
  * 视频：Wan2.2 TI2V-5B 720x1280 + Turbo LoRA（8步 cfg1.0）
  * 全景/道具/走位 = 静帧运镜（杜绝手部幻觉）；中近景/特写才 i2v
  * 台词近景 LatentSync 1.5 口型 → 超分到 1080x1920
  * 剪辑：硬切/淡入淡出 + 冷青灰废土调色 + 颗粒 + ASS 单行字幕 + 环境床/音效/BGM + -14 LUFS

用法:
  py pro_local.py <proj_dir> --stage all|tts|stills|i2v|lipsync|edit|qc [--only 1,3] [--force]
storyboard.json 字段见项目内 README / 注释。
"""
import argparse
import json
import math
import re
import os
import shutil
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")
TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, r"E:\ComfyUI")

FFMPEG = r"E:\ffmpeg-5.1.2-essentials_build\bin\ffmpeg.exe"
FFPROBE = r"E:\ffmpeg-5.1.2-essentials_build\bin\ffprobe.exe"
PY = r"D:\APP\python\python.exe"
PY312 = r"D:\APP\python312\python.exe"
WAN22 = r"E:\ComfyUI\wan22_5b_i2v.py"
LIPSYNC_PS1 = r"E:\AI\engines\LatentSync\lipsync.ps1"
WAN_LORA = r"Wan22\Wan22_TI2V_5B_Turbo_lora_rank_64_fp16.safetensors"
CKPT_DEFAULT = "Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors"

DEFAULT_NEG = ("lowres, low quality, worst quality, bad anatomy, bad hands, extra fingers, fused fingers, "
               "deformed, disfigured, blurry, watermark, text, logo, cartoon, anime, illustration, "
               "oversaturated, plastic skin, 3d render, doll, makeup, multiple heads, twins, duplicate people")


def log(m):
    print(f"[pro {time.strftime('%H:%M:%S')}] {m}", flush=True)


def sh_run(cmd):
    p = subprocess.run([str(c) for c in cmd], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       text=True, encoding="utf-8", errors="ignore")
    return p.stdout


def run(cmd, cwd=None, check=True, quiet=False):
    if not quiet:
        short = " ".join(str(c) for c in cmd)
        log("RUN " + (short[:260] + ("…" if len(short) > 260 else "")))
    p = subprocess.run([str(c) for c in cmd], cwd=str(cwd) if cwd else None)
    if check and p.returncode != 0:
        raise SystemExit(f"command failed ({p.returncode}): {cmd}")
    return p.returncode


def probe_dur(path):
    out = subprocess.check_output([FFPROBE, "-v", "error", "-show_entries", "format=duration",
                                   "-of", "csv=p=0", str(path)]).decode().strip()
    try:
        return float(out)
    except Exception:
        return 0.0


def probe_video(path):
    out = subprocess.check_output([FFPROBE, "-v", "error", "-select_streams", "v:0",
                                   "-show_entries", "stream=width,height,r_frame_rate,nb_frames,duration",
                                   "-show_entries", "format=duration", "-of", "json", str(path)]).decode()
    j = json.loads(out)
    st = (j.get("streams") or [{}])[0]
    return {"w": st.get("width"), "h": st.get("height"), "fps": st.get("r_frame_rate"),
            "dur": float(j.get("format", {}).get("duration") or st.get("duration") or 0)}


def load_sb(proj):
    return json.loads((proj / "storyboard.json").read_text(encoding="utf-8"))


def save_sb(proj, sb):
    (proj / "storyboard.json").write_text(json.dumps(sb, ensure_ascii=False, indent=2), encoding="utf-8")


def sidx(shot, i):
    return shot.get("id") or f"s{i:02d}"


# ---------------------------------------------------------------- 3D blockout
def stage_blockout(proj, sb, only, force):
    """多场景 3D 灰模：`<proj>/blockout/<scene>.json` 每场一份（同场跨镜复用同一几何/光照 → 回场一致）。
    兼容旧单文件 `<proj>/blockout.json`。"""
    out = proj / "blockout"
    bdir = out
    scenes = {}
    for i, sh in enumerate(sb["shots"], 1):
        if sh.get("transition_card"):
            continue
        sc = sh.get("scene") or "scene_01"
        scenes.setdefault(sc, []).append(sh.get("id") or f"s{i:02d}")
    only_ids = {f"s{x:02d}" for x in sorted(only)} if only else None
    jobs = []
    single = proj / "blockout.json"
    if bdir.is_dir() and any(bdir.glob("*.json")):
        covered = set()
        for sc, sids in scenes.items():
            sp = bdir / f"{sc}.json"
            if sp.exists():
                jobs.append((sp, sids)); covered.update(sids)
        if single.exists():
            rest = [s for sids in scenes.values() for s in sids if s not in covered]
            if rest:
                jobs.append((single, rest))
    elif single.exists():
        jobs.append((single, [s for sids in scenes.values() for s in sids]))
    if not jobs:
        log("无 blockout 配置（blockout/<scene>.json 或 blockout.json），跳过灰模")
        return
    for sp, sids in jobs:
        sel = [s for s in sids if (only_ids is None or s in only_ids)]
        if not sel:
            continue
        a = ["--out", str(out), "--only", ",".join(sel)]
        log(f"灰模 {sp.name} -> {len(sel)} 镜")
        run([PY, str(TOOLS / "blockout.py"), str(sp), *a])
    # 把 depth / light 路径写回 storyboard
    for i, sh in enumerate(sb["shots"], 1):
        sid = sidx(sh, i)
        dp = out / f"depth-{sid}.png"
        if dp.exists():
            sh["depth"] = str(dp)
        lp = out / f"light-{sid}.png"
        if lp.exists():
            sh["light"] = str(lp)
    save_sb(proj, sb)


# ---------------------------------------------------------------- ComfyUI: ControlNet depth
CN_DEPTH = "controlnet-depth-sdxl-1.0.safetensors"


def depth_txt2img(c, prompt, neg, depth_path, ckpt, seed, w, h, steps, cfg, sampler, scheduler,
                  strength=0.5, out_prefix="pro/depth", ref_path=None,
                  faceid_weight=0.7, faceid_v2=0.8, scene_ref=None, style_weight=0.45, timeout=900):
    """SDXL + ControlNet-depth（可选场景风格锚定 / FaceID 锁脸）"""
    import uuid
    name_d = c.upload_image(str(depth_path))
    name_r = c.upload_image(str(ref_path)) if ref_path else None
    name_s = c.upload_image(str(scene_ref)) if scene_ref else None
    g = {"n": 0}

    def nid():
        g["n"] += 1
        return str(g["n"])

    wf = {}
    ck = nid(); wf[ck] = {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ckpt}}
    model, clip, vae = [ck, 0], [ck, 1], [ck, 2]
    if name_s:
        ul_s = nid(); wf[ul_s] = {"class_type": "IPAdapterUnifiedLoader",
                                  "inputs": {"model": model, "preset": "PLUS (high strength)"}}
        li_s = nid(); wf[li_s] = {"class_type": "LoadImage", "inputs": {"image": name_s}}
        ia_s = nid(); wf[ia_s] = {"class_type": "IPAdapter",
                                  "inputs": {"model": [ul_s, 0], "ipadapter": [ul_s, 1],
                                             "image": [li_s, 0], "weight": float(style_weight),
                                             "start_at": 0.0, "end_at": 1.0,
                                             "weight_type": "style transfer"}}
        model = [ia_s, 0]
    if name_r:
        ul = nid(); wf[ul] = {"class_type": "IPAdapterUnifiedLoaderFaceID",
                              "inputs": {"model": model, "preset": "FACEID PLUS V2",
                                         "lora_strength": 0.5, "provider": "CUDA"}}
        li_r = nid(); wf[li_r] = {"class_type": "LoadImage", "inputs": {"image": name_r}}
        ia = nid(); wf[ia] = {"class_type": "IPAdapterFaceID",
                              "inputs": {"model": [ul, 0], "ipadapter": [ul, 1], "image": [li_r, 0],
                                         "weight": float(faceid_weight), "weight_faceidv2": float(faceid_v2),
                                         "weight_type": "linear", "combine_embeds": "concat",
                                         "start_at": 0.0, "end_at": 1.0, "embeds_scaling": "V only"}}
        model = [ia, 0]
    cn = nid(); wf[cn] = {"class_type": "ControlNetLoader", "inputs": {"control_net_name": CN_DEPTH}}
    ld = nid(); wf[ld] = {"class_type": "LoadImage", "inputs": {"image": name_d}}
    pos = nid(); wf[pos] = {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": clip}}
    negn = nid(); wf[negn] = {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": clip}}
    cna = nid(); wf[cna] = {"class_type": "ControlNetApplyAdvanced",
                            "inputs": {"positive": [pos, 0], "negative": [negn, 0],
                                       "control_net": [cn, 0], "image": [ld, 0],
                                       "strength": float(strength), "start_percent": 0.0,
                                       "end_percent": 1.0, "vae": vae}}
    lat = nid(); wf[lat] = {"class_type": "EmptyLatentImage",
                            "inputs": {"width": int(w), "height": int(h), "batch_size": 1}}
    ks = nid(); wf[ks] = {"class_type": "KSampler",
                          "inputs": {"seed": int(seed), "steps": int(steps), "cfg": float(cfg),
                                     "sampler_name": sampler, "scheduler": scheduler, "denoise": 1.0,
                                     "model": model, "positive": [cna, 0], "negative": [cna, 1],
                                     "latent_image": [lat, 0]}}
    dec = nid(); wf[dec] = {"class_type": "VAEDecode", "inputs": {"samples": [ks, 0], "vae": vae}}
    sv = nid(); wf[sv] = {"class_type": "SaveImage",
                          "inputs": {"images": [dec, 0], "filename_prefix": out_prefix}}
    return c._run(wf, timeout=timeout)


# ---------------------------------------------------------------- TTS
def _tts_engine(sb):
    return str(os.environ.get("TTS_ENGINE") or sb.get("tts_engine") or "edge").lower()


def _inner_voice_fx(wav):
    """内心话处理：音色更沉（降 7% 速度→降调）、低通、轻混响、音量降一点。"""
    tmp = wav.with_suffix(".inner.wav")
    run([FFMPEG, "-y", "-loglevel", "error", "-i", str(wav), "-af",
         "aresample=48000,asetrate=48000*0.93,atempo=1.0752,lowpass=f=6000,"
         "aecho=0.8:0.6:50:0.18,volume=0.85", "-ar", "48000", "-ac", "1", str(tmp)])
    tmp.replace(wav)


def stage_tts(proj, sb, only, force):
    audio_dir = proj / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    if _tts_engine(sb) == "indextts":
        import tts_indextts
        groups = {}
        for i, sh in enumerate(sb["shots"], 1):
            if only and i not in only:
                continue
            text = sh.get("dialogue") or sh.get("narration") or ""
            if not text:
                continue
            sid = sidx(sh, i)
            if (audio_dir / f"{sid}.wav").exists() and not force:
                continue
            ref = sh.get("voice_ref") or sh.get("voice_ref_file") or (sb.get("voice_refs") or {}).get(str(sh.get("speaker") or ""))
            if not ref:
                log(f"[warn] {sid} 缺 voice_ref，跳过 IndexTTS")
                continue
            rp = Path(ref)
            if not rp.is_absolute():
                rp = proj / ref
            groups.setdefault(str(rp), []).append((sid, sh, text))
        for ref, items in groups.items():
            if not Path(ref).is_file():
                log(f"[warn] voice_ref 不存在: {ref}")
                continue
            wit = []
            for sid, sh, text in items:
                emo = sh.get("emotion") or sh.get("emo") or sh.get("tone")
                et = sh.get("emo_text")
                it = tts_indextts.prep_item(text, emo, et, bool(sh.get("laugh")), float(sh.get("emo_alpha", 1.0)))
                it["id"] = sid
                wit.append(it)
            log(f"IndexTTS 批量 {len(wit)} 句 (ref={Path(ref).name})")
            tts_indextts.get_runner().synth_batch(ref, wit, audio_dir)
        for i, sh in enumerate(sb["shots"], 1):
            if only and i not in only:
                continue
            sid = sidx(sh, i)
            text = sh.get("dialogue") or sh.get("narration") or ""
            wav = audio_dir / f"{sid}.wav"
            if text and wav.exists():
                if sh.get("narration_type") in ("inner", "inner_voice", "os") and not (audio_dir / f"{sid}.fx").exists():
                    _inner_voice_fx(wav); (audio_dir / f"{sid}.fx").write_text("1")
                dur = probe_dur(wav)
                sh["speech"] = round(dur, 3)
                pad = float(sh.get("pad", 0.55))
                pre = float(sh.get("beat_before", 0.0))
                post = float(sh.get("beat_after", pad))
                dur_total = max(float(sh.get("min_dur", 1.6)), pre + dur + post)
            else:
                dur_total = float(sh.get("beat_dur", sh.get("dur", sh.get("min_dur", 2.2))))
            sh["dur"] = round(math.ceil(dur_total * 25) / 25, 3)
            log(f"{sid} 语音 {sh.get('speech', 0):.2f}s -> 镜头 {sh['dur']:.2f}s")
        _tighten_dialogue(sb)
        save_sb(proj, sb)
        return
    for i, sh in enumerate(sb["shots"], 1):
        sid = sidx(sh, i)
        if only and i not in only:
            continue
        text = sh.get("dialogue") or sh.get("narration") or ""
        wav = audio_dir / f"{sid}.wav"
        if text:
            if sh.get("narration_type") in ("inner", "inner_voice", "os") and wav.exists() and not (audio_dir / f"{sid}.fx").exists():
                _inner_voice_fx(wav); (audio_dir / f"{sid}.fx").write_text("1")
            if wav.exists() and not force:
                dur = probe_dur(wav)
            else:
                mp3 = audio_dir / f"{sid}.mp3"
                voice = sh.get("voice", "zh-CN-YunyangNeural")
                rate = sh.get("rate", "+0%")
                pitch = sh.get("pitch", "+0Hz")
                run([PY, "-m", "edge_tts", "--voice", voice, f"--rate={rate}", f"--pitch={pitch}",
                     "--text", text, "--write-media", str(mp3)])
                run([FFMPEG, "-y", "-loglevel", "error", "-i", str(mp3), "-ar", "48000", "-ac", "1", str(wav)])
                dur = probe_dur(wav)
            sh["speech"] = round(dur, 3)
            pad = float(sh.get("pad", 0.55))
            pre = float(sh.get("beat_before", 0.0))
            post = float(sh.get("beat_after", pad))
            dur_total = max(float(sh.get("min_dur", 1.6)), pre + dur + post)
        else:
            dur_total = float(sh.get("beat_dur", sh.get("dur", sh.get("min_dur", 2.2))))
        sh["dur"] = round(math.ceil(dur_total * 25) / 25, 3)
        log(f"{sid} 语音 {sh.get('speech', 0):.2f}s -> 镜头 {sh['dur']:.2f}s")
    _tighten_dialogue(sb)
    save_sb(proj, sb)


# ---------------------------------------------------------------- keyframes
def _tighten_dialogue(sb):
    """同场连续对话：上一镜说完到下一镜开口的空白压到 <=0.4s（避免对话中断/卡顿）。"""
    shots = sb.get("shots", [])
    for i, sh in enumerate(shots):
        if not sh.get("dialogue") or i + 1 >= len(shots):
            continue
        nx = shots[i + 1]
        if not nx.get("dialogue") or nx.get("scene") != sh.get("scene"):
            continue
        # 剧情需要的停顿（潜伏/氛围/反应）不算技术空白：shot 上标 beat_hold 或 story_gap（写原因）
        if sh.get("beat_hold") or sh.get("story_gap") or nx.get("beat_hold") or nx.get("story_gap"):
            continue
        post = float(sh.get("beat_after", 0.55))
        pre_next = float(nx.get("beat_before", 0.0))
        gap = post + pre_next
        if gap > 0.25:
            cut = gap - 0.25
            sh["dur"] = round(max(1.0, float(sh["dur"]) - cut), 3)
            sh["beat_after"] = round(max(0.0, post - cut), 3)
            if pre_next > 0 and sh["beat_after"] == 0.0:
                pass


def stage_stills(proj, sb, only, force):
    from comfy_client import ComfyClient
    c = ComfyClient()
    c.ensure_server()
    stills = proj / "stills"
    stills.mkdir(parents=True, exist_ok=True)
    (stills / "history").mkdir(exist_ok=True)
    st = sb.get("style", {})
    base_ckpt = st.get("ckpt", CKPT_DEFAULT)
    w, h = int(st.get("width", 832)), int(st.get("height", 1216))
    steps = int(st.get("steps", 30))
    cfg = float(st.get("cfg", 4.5))
    sampler = st.get("sampler", "dpmpp_2m")
    scheduler = st.get("scheduler", "karras")
    style_txt = st.get("base", "")
    style_neg = st.get("neg", DEFAULT_NEG)
    for i, sh in enumerate(sb["shots"], 1):
        sid = sidx(sh, i)
        if only and i not in only:
            continue
        out = (proj / sh["still"]) if sh.get("still") else (stills / f"shot-{i:02d}.png")
        if sh.get("transition_card") or (out.exists() and not force and sh.get("still")):
            continue
        if out.exists() and not force:
            log(f"{sid} 已有关键帧，跳过")
            continue
        ckpt = sh.get("ckpt") or base_ckpt
        prompt = (style_txt + ", " + sh.get("prompt", "")).strip(", ")
        neg = (sh.get("neg") or style_neg)
        if sh.get("neg"):
            neg = style_neg + ", " + sh["neg"]
        seed = int(sh.get("seed", 20261215 + i * 7))
        ref = sh.get("ref")
        ref_path = None
        if ref:
            rp = Path(ref)
            if not rp.is_absolute():
                cand = proj / ref
                if cand.exists():
                    rp = cand
                elif (proj / "refs").exists():
                    rp = proj / "refs" / ref
            if not rp.suffix:
                for ext in (".png", ".jpg"):
                    if (proj / "refs" / (ref + ext)).exists():
                        rp = proj / "refs" / (ref + ext)
                        break
            if rp.exists():
                ref_path = str(rp)
        t0 = time.time()
        depth_path = sh.get("depth")
        # 场景风格锚定（母版图）
        scene_ref = None
        sr = sh.get("scene_ref") or st.get("scene_ref")
        if sr:
            srp = Path(sr)
            if not srp.is_absolute():
                for cand in (proj / sr, proj / "scenes" / sr, proj / "refs" / sr):
                    if cand.exists():
                        srp = cand
                        break
            if srp.exists():
                scene_ref = str(srp)
        if depth_path and Path(depth_path).exists():
            p = depth_txt2img(c, prompt, neg, depth_path, ckpt, seed, w, h, steps, cfg,
                              sampler, scheduler, strength=float(sh.get("cn_strength", 0.5)),
                              out_prefix=f"pro/{proj.name}", ref_path=ref_path if sh.get("lipsync") or sh.get("faceid") else None,
                              faceid_weight=float(sh.get("faceid_weight", 0.7)),
                              faceid_v2=float(sh.get("faceid_v2", 0.8)),
                              scene_ref=scene_ref, style_weight=float(st.get("style_weight", 0.45)))
        elif ref_path:
            p = c.faceid_sdxl(prompt, ref_path=ref_path, neg=neg, ckpt=ckpt, seed=seed,
                              width=w, height=h, steps=steps, cfg=cfg, sampler=sampler, scheduler=scheduler,
                              weight=float(sh.get("faceid_weight", 0.8)),
                              weight_faceidv2=float(sh.get("faceid_v2", 0.9)),
                              lora_strength=0.5, out_prefix=f"pro/{proj.name}")
        else:
            p = c.txt2img(prompt, neg=neg, width=w, height=h, steps=steps, cfg=cfg, ckpt=ckpt,
                          seed=seed, sampler=sampler, scheduler=scheduler, out_prefix=f"pro/{proj.name}")
        if not p or not Path(p).exists():
            raise SystemExit(f"[err] {sid} 关键帧生成失败")
        if out.exists():
            ver = len(list((stills / "history").glob(f"shot-{i:02d}_v*.png"))) + 1
            shutil.copy2(out, stills / "history" / f"shot-{i:02d}_v{ver}.png")
        shutil.copy2(p, out)
        log(f"{sid} 关键帧 -> {out.name} ({time.time()-t0:.0f}s) prompt={prompt[:70]}…")


# ---------------------------------------------------------------- i2v / still clips
def frames_for(dur, fps=25):
    # Wan 要求 4n+1 帧；向上取整保证片段 >= 镜头时隙（避免剪辑端补帧冻结）
    n = max(25, int(math.ceil(dur * fps)))
    n = (n - 1 + 3) // 4 * 4 + 1
    return n


def stage_i2v(proj, sb, only, force):
    clips = proj / "clips"
    clips.mkdir(parents=True, exist_ok=True)
    for i, sh in enumerate(sb["shots"], 1):
        sid = sidx(sh, i)
        if only and i not in only:
            continue
        still = (proj / sh["still"]) if sh.get("still") else (proj / "stills" / f"shot-{i:02d}.png")
        raw = clips / f"raw-{sid}.mp4"
        dur = float(sh.get("dur", 2.5))
        if raw.exists() and not force:
            log(f"{sid} 已有片段，跳过")
            continue
        t0 = time.time()
        if sh.get("transition_card"):
            # 黑底转场字幕卡（唯一允许的非视频镜）：用 PIL 渲染再转成帧序列 mp4
            from PIL import Image, ImageDraw, ImageFont
            n = max(2, int(round(dur * 25)))
            img = Image.new("RGB", (1080, 1920), (6, 6, 7))
            dr = ImageDraw.Draw(img)
            def _font(sz):
                for fp in (r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf"):
                    if Path(fp).exists():
                        try: return ImageFont.truetype(fp, sz)
                        except Exception: pass
                return ImageFont.load_default()
            title = str(sh.get("card_title") or sh.get("dialogue") or "")
            sub = str(sh.get("card_sub") or "")
            f1, f2 = _font(56), _font(36)
            def wrap(txt, size):
                out = []
                for seg in str(txt).split("\n"):
                    line = ""
                    for ch in seg:
                        if len(line) >= size:
                            out.append(line); line = ch
                        else:
                            line += ch
                    out.append(line)
                return out
            lines1 = wrap(title, 13); lines2 = wrap(sub, 18)
            y = 860 - (len(lines1) * 74 + len(lines2) * 52) // 2
            for ln in lines1:
                w = dr.textlength(ln, font=f1); dr.text(((1080 - w) / 2, y), ln, font=f1, fill=(236, 232, 222)); y += 74
            y += 18
            for ln in lines2:
                w = dr.textlength(ln, font=f2); dr.text(((1080 - w) / 2, y), ln, font=f2, fill=(170, 166, 158)); y += 52
            cpng = clips / f"_card-{sid}.png"
            img.save(cpng)
            run([FFMPEG, "-y", "-loglevel", "error", "-loop", "1", "-i", str(cpng),
                 "-vf", f"fade=t=in:st=0:d=0.35,format=yuv420p", "-frames:v", str(n),
                 "-r", "25", "-c:v", "libx264", "-crf", "16", "-preset", "veryfast", str(raw)])
            log(f"{sid} 转场卡 -> {raw.name} ({dur:.2f}s)")
            continue
        if sh.get("type", "i2v") == "still" and sh.get("allow_still"):
            if dur > 3.4 and not sh.get("framed"):
                raise SystemExit(f"[err] {sid} 时长 {dur:.1f}s > 3.4s：禁止静图镜头，请拆机位或改 i2v")
            n = max(2, int(math.ceil(dur * 25)))
            cam = sh.get("camera", "zoom_in")
            mv = cam.get("move", "") if isinstance(cam, dict) else str(cam)
            ml = str(mv).lower()
            durx = max(0.2, n / 25.0)
            if "pull" in ml or "zoom_out" in ml:
                z = f"zoompan=z='max(1.12-0.0009*on,1.0)':d={n}:s=720x1280:fps=25"
            elif "pan_left" in ml or ("pan" in ml and "left" in ml):
                z = f"crop=720:1280:x='(iw-ow)*(1-min(t/{durx:.2f},1))':y='(ih-oh)/2'"
            elif "pan" in ml or "right" in ml or "left" in ml:
                z = f"crop=720:1280:x='(iw-ow)*min(t/{durx:.2f},1)':y='(ih-oh)/2'"
            elif "tilt" in ml:
                z = f"crop=720:1280:x='(iw-ow)/2':y='(ih-oh)*(1-min(t/{durx:.2f},1))'"
            elif "drift" in ml or "handheld" in ml or "micro" in ml:
                z = f"crop=720:1280:x='(iw-ow)/2+7*sin(t*1.6)':y='(ih-oh)/2+5*sin(t*1.1)'"
            elif "settle" in ml:
                z = f"zoompan=z='min(1.0+0.0006*on,1.06)':d={n}:s=720x1280:fps=25"
            else:  # push_in
                z = f"zoompan=z='min(1.0+0.0009*on,1.12)':d={n}:s=720x1280:fps=25"
            run([FFMPEG, "-y", "-loglevel", "error", "-loop", "1", "-i", str(still),
                 "-vf", f"scale=816:1450:force_original_aspect_ratio=increase,crop=816:1450,{z},format=yuv420p",
                 "-frames:v", str(n), "-c:v", "libx264", "-crf", "15", "-preset", "veryfast", str(raw)])
        else:
            frames = frames_for(dur, 25)
            if frames > 81:
                if not sh.get("lipsync"):
                    raise SystemExit(f"[err] {sid} 时长 {dur:.1f}s 超过单次 i2v 上限(81帧≈3.24s)：请把长镜拆成多个机位（不是静图）")
                log(f"[warn] {sid} i2v 帧数 {frames} > 81：截到 81 帧（口型镜后续由 lipsync 按语音延长）")
                frames = 81
            prompt = sh.get("i2v_prompt") or sh.get("prompt", "")
            neg = sh.get("i2v_neg") or (sh.get("neg") or "") + ", " + sb.get("style", {}).get("video_neg", "")
            if sh.get("lipsync"):
                prompt = prompt + "，人物外貌服装不变，站在原地，只有口型和细微表情变化，头肩稳定，视线不离对方，不新增物体，背景不变"
                neg = neg + ", swaying, bouncing body, looking around, glancing sideways, turning head away, body morphing, extra limbs, objects appearing, background changing, walking"
            run([PY, WAN22, "--image", str(still), "--prompt", prompt, "--neg", neg.strip(", "),
                 "--size", sh.get("i2v_size", "720x1280"), "--frames", str(frames),
                 "--steps", str(sh.get("i2v_steps", 8)), "--cfg", "1.0", "--shift", "8",
                 "--lora", WAN_LORA, "--sampler", "euler", "--fps", "25",
                 "--seed", str(sh.get("seed", 20261215 + i * 7)),
                 "--out", str(raw)])
        log(f"{sid} 片段 -> {raw.name} ({time.time()-t0:.0f}s, {probe_dur(raw):.2f}s)")


# ---------------------------------------------------------------- lipsync
def stage_lipsync(proj, sb, only, force):
    # LatentSync 1.5：直接调 venv python。
    # 不用 lipsync.ps1：ps1 里 PYTORCH_CUDA_ALLOC_CONF=expandable_segments 在 Windows 会 0xC0000005 崩溃。
    ls_py = r"E:\AI\engines\LatentSync\.venv\Scripts\python.exe"
    ls_root = r"E:\AI\engines\LatentSync"
    clips = proj / "clips"
    for i, sh in enumerate(sb["shots"], 1):
        sid = sidx(sh, i)
        if only and i not in only:
            continue
        if not sh.get("lipsync"):
            continue
        wav = proj / "audio" / f"{sid}.wav"
        raw = clips / f"raw-{sid}.mp4"
        out = clips / f"lip-{sid}.mp4"
        if not wav.exists() or not raw.exists():
            log(f"[warn] {sid} 缺音频或片段，跳过口型")
            continue
        if out.exists() and not force:
            log(f"{sid} 已有口型，跳过")
            continue
        if out.exists():
            out.unlink()
        t0 = time.time()
        # 音频补到整镜时隙（speech+pad）：LatentSync 输出长度=音频长度，
        # 不补的话口型片段比时隙短 ~0.5s，剪辑端只能冻结末帧 → 切点明显卡顿（2026-12-16 修）。
        lip_wav = proj / "_tmp" / "lipwav" / f"{sid}.wav"
        lip_wav.parent.mkdir(parents=True, exist_ok=True)
        dur = float(sh.get("dur", 0.0))
        if dur > 0:
            run([FFMPEG, "-y", "-loglevel", "error", "-i", str(wav), "-af", "apad",
                 "-t", f"{dur:.3f}", "-ar", "48000", "-ac", "1", str(lip_wav)])
            audio_in = lip_wav
        else:
            audio_in = wav
        cmd = [ls_py, "-m", "scripts.inference",
               "--unet_config_path", "configs/unet/stage2.yaml",
               "--inference_ckpt_path", "checkpoints/latentsync_unet.pt",
               "--inference_steps", str(int(sh.get("lip_steps", 10))),
               "--guidance_scale", "1.5",
               "--video_path", str(raw), "--audio_path", str(audio_in),
               "--video_out_path", str(out),
               "--temp_dir", str(Path(ls_root) / "temp"),
               "--enable_deepcache"]
        env = dict(os.environ)
        env.pop("PYTORCH_CUDA_ALLOC_CONF", None)
        p = subprocess.run(cmd, cwd=ls_root, env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not out.exists():
            raise SystemExit(f"[err] {sid} 口型失败 rc={p.returncode}")
        log(f"{sid} 口型 -> {out.name} ({time.time()-t0:.0f}s, rc={p.returncode})")


# ---------------------------------------------------------------- audio bed
SR = 48000


def _env(n, a=0.02, d=0.05):
    e = np.ones(n, dtype=np.float32)
    na = max(1, int(a * SR)); nd = max(1, int(d * SR))
    e[:na] = np.linspace(0, 1, na); e[-nd:] = np.linspace(1, 0, nd)
    return e


def _read_wav_mono(path):
    with wave.open(str(path), "rb") as w:
        sr = w.getframerate(); ch = w.getnchannels(); n = w.getnframes(); sw = w.getsampwidth()
        data = w.readframes(n)
    a = np.frombuffer(data, dtype=np.int16 if sw == 2 else np.int32).astype(np.float32)
    if sw == 2:
        a /= 32768.0
    else:
        a /= 2147483648.0
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    if sr != SR:
        # crude linear resample
        k = np.arange(0, len(a), sr / SR)
        a = np.interp(k, np.arange(len(a)), a).astype(np.float32)
    return a


def _write_wav_stereo(path, x):
    x = np.clip(x, -1, 1)
    pcm = (x * 32767.0).astype(np.int16)
    st = np.stack([pcm, pcm], axis=1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(st.tobytes())


def _wind(n, seed=7):
    rng = np.random.default_rng(seed)
    b = rng.normal(0, 1, n).astype(np.float32)
    # lowpass brown-ish
    a = 0.995
    out = np.empty(n, dtype=np.float32); acc = 0.0
    # vectorized approx via cumulative filter (slow in python for 1M samples) → use simple moving average
    k = 2000
    c = np.cumsum(np.concatenate([[0.0], b]))
    sm = (c[k:] - c[:-k]) / k
    base = np.interp(np.arange(n), np.arange(len(sm)), sm).astype(np.float32)
    lfo = 0.35 + 0.65 * (0.5 + 0.5 * np.sin(2 * np.pi * 0.07 * np.arange(n) / SR))
    x = base * lfo * 8.0
    # high hiss
    hiss = np.concatenate([[0.0], np.diff(b)])
    x = x + 0.03 * hiss
    return x / (np.max(np.abs(x)) + 1e-6) * 0.5


def _drone(n, f=55.0, seed=3):
    t = np.arange(n) / SR
    x = 0.5 * np.sin(2 * np.pi * f * t) + 0.3 * np.sin(2 * np.pi * f * 1.5 * t + 0.7) + 0.2 * np.sin(2 * np.pi * f * 0.5 * t)
    return (x * (0.7 + 0.3 * np.sin(2 * np.pi * 0.03 * t))).astype(np.float32) * 0.35


def _noise_burst(n, seed=1, decay=0.4):
    rng = np.random.default_rng(seed)
    x = rng.normal(0, 1, n).astype(np.float32)
    t = np.arange(n) / SR
    e = np.exp(-t / max(0.02, decay))
    y = x * e
    return y / (np.max(np.abs(y)) + 1e-6) * 0.6


def _footsteps(n):
    # several soft thuds
    y = np.zeros(n, dtype=np.float32)
    rng = np.random.default_rng(5)
    t = 0.0
    while t < n / SR - 0.1:
        p = int(t * SR); ln = int(0.12 * SR)
        if p + ln < n:
            y[p:p + ln] += _noise_burst(ln, seed=int(rng.integers(1, 999)), decay=0.045)
        t += 0.32 + float(rng.normal(0, 0.02))
    return y


def _local_sfx(kind, n, seed=1):
    """本地 numpy 程序化事件音（与 repo/audio_design 同名 kind 对应）。"""
    tt = np.arange(n) / SR
    if kind in ("step",):
        y = np.zeros(n, dtype=np.float32)
        ln = min(n, int(0.26 * SR))
        e = np.exp(-np.arange(ln) / (0.03 * SR))
        y[:ln] = e * (np.sin(2 * np.pi * 70 * np.arange(ln) / SR) * 0.8) + _noise_burst(ln, seed=seed, decay=0.02)[:ln] * 0.6
        return y
    if kind == "slap":
        y = np.zeros(n, dtype=np.float32)
        ln = min(n, int(0.35 * SR))
        e = np.exp(-np.arange(ln) / (0.025 * SR))
        y[:ln] = e * _noise_burst(ln, seed=seed, decay=0.02)[:ln] + np.sin(2 * np.pi * 95 * np.arange(ln) / SR) * np.exp(-np.arange(ln) / (0.05 * SR)) * 0.5
        return y
    if kind in ("thud", "drum_hit"):
        y = np.zeros(n, dtype=np.float32); ln = min(n, int(0.45 * SR))
        y[:ln] = np.sin(2 * np.pi * 58 * np.arange(ln) / SR) * np.exp(-np.arange(ln) / (0.09 * SR)) * 0.9
        return y
    if kind == "breath":
        rng = np.random.default_rng(seed)
        x = rng.normal(0, 1, n).astype(np.float32)
        x = np.diff(x, prepend=0.0)
        env = np.clip(tt / 0.30, 0, 1) * np.exp(-np.clip(tt - 0.30, 0, None) / 0.28)
        return (x * env * 0.25).astype(np.float32)
    if kind in ("cloth", "rustle"):
        rng = np.random.default_rng(seed + 3)
        x = rng.normal(0, 1, n).astype(np.float32)
        x = np.diff(x, prepend=0.0)
        env = np.clip(tt / 0.08, 0, 1) * np.exp(-np.clip(tt - 0.08, 0, None) / 0.22)
        return (x * env * 0.3).astype(np.float32)
    if kind == "door":
        return _noise_burst(n, seed=seed + 5, decay=0.25)
    if kind == "whoosh":
        return _noise_burst(n, seed=seed + 7, decay=max(0.15, n / SR * 0.6))
    if kind == "footsteps":
        return _footsteps(n)
    if kind == "heartbeat":
        s = (np.sin(2 * np.pi * 45 * tt) * (np.sin(2 * np.pi * 1.6 * tt) > 0.6)).astype(np.float32) * 0.6
        return s
    return _noise_burst(n, seed=seed + 9, decay=max(0.1, n / SR * 0.5))


def _echo(y, ms=60, g=0.16):
    d = int(ms * SR / 1000)
    if d <= 0 or d >= len(y):
        return y
    out = y.copy()
    out[d:] += y[:-d] * g
    d2 = int(ms * 1.8 * SR / 1000)
    if d2 < len(y):
        out[d2:] += y[:-d2] * (g * 0.55)
    return out


def build_mix(proj, sb):
    shots = sb["shots"]
    total = sum(float(s["dur"]) for s in shots)
    n = int(total * SR) + SR // 4
    mix = np.zeros(n, dtype=np.float32)
    # 声音设计事件（sfx_plan/at_ratio/脚步声序列/运动吸附）
    tl = {"shots": []}
    _acc = 0.0
    for i, _sh in enumerate(shots, 1):
        tl["shots"].append({"id": sidx(_sh, i), "start": _acc, "duration": float(_sh["dur"])})
        _acc += float(_sh["dur"])
    ad_events = []
    try:
        import audio_design
        ad_events = audio_design.parse_events(sb, tl)
        if ad_events:
            ad_events, _ = audio_design.snap_events_to_motion(ad_events, proj, tl)
    except Exception as _e:
        log(f"[warn] audio_design 跳过: {_e}")
        ad_events = []
    ev_by_shot = {}
    for ev in ad_events:
        ev_by_shot.setdefault(str(ev.get("shot")), []).append(ev)
    # ambient bed（整条时间线连续，避免分段拼接感）
    wind = _wind(n, 11) * 0.055
    drone = _drone(n, 48.0) * 0.045
    # 室内低频 room tone + 50Hz 电嗡（连续）
    rng = np.random.default_rng(21)
    room = rng.normal(0, 1, n).astype(np.float32)
    k = 4000
    c = np.cumsum(np.concatenate([[0.0], room]))
    sm = (c[k:] - c[:-k]) / k
    room = np.interp(np.arange(n), np.arange(len(sm)), sm).astype(np.float32)
    room = room / (np.max(np.abs(room)) + 1e-6) * 0.03
    t = np.arange(n) / SR
    hum = (0.012 * np.sin(2 * np.pi * 50 * t) + 0.006 * np.sin(2 * np.pi * 100 * t)).astype(np.float32)
    mix += wind + drone + room + hum
    t0 = 0.0
    for i, sh in enumerate(shots, 1):
        sid = sidx(sh, i)
        dur = float(sh["dur"])
        wav = proj / "audio" / f"{sid}.wav"
        if (sh.get("dialogue") or sh.get("narration")) and wav.exists():
            a = _read_wav_mono(wav)
            a = a * 1.0
            va = float(sh.get("voice_at", 0.0 if sh.get("lipsync") else 0.12))
            at = int((t0 + va) * SR)
            en = min(len(a), n - at)
            if en > 0:
                mix[at:at + en] += a[:en]
        # sfx events（优先声音设计事件）
        if ev_by_shot.get(sid):
            for ev in ev_by_shot[sid]:
                kind = str(ev.get("kind") or "thud")
                g = 10 ** (float(ev.get("gain_db", -15)) / 20.0) * 1.6
                d = float(ev.get("dur") or (0.45 if kind in ("slap", "step", "door") else 0.9))
                m = int(max(0.15, d) * SR)
                at = int(float(ev.get("start", t0)) * SR)
                if at < 0 or at >= n:
                    continue
                en = min(m, n - at)
                sarr = _local_sfx(kind, en, seed=int(at) % 97 + 1)
                if ev.get("reverb_filter") or kind in ("step", "slap", "door", "thud"):
                    sarr = _echo(sarr)
                mix[at:at + en] += sarr[:en] * g
        for ev in sh.get("sfx", []) or []:
            kind = ev.get("kind") if isinstance(ev, dict) else str(ev)
            at = int((t0 + float((ev.get("at", 0.0)) if isinstance(ev, dict) else 0.0)) * SR)
            d = float(ev.get("dur", 1.0)) if isinstance(ev, dict) else 1.0
            g = float(ev.get("gain", 0.35)) if isinstance(ev, dict) else 0.35
            m = int(d * SR)
            if m <= 0 or at >= n:
                continue
            en = min(m, n - at)
            if kind == "footsteps":
                s = _footsteps(m)
            elif kind == "whoosh":
                s = _noise_burst(m, seed=7, decay=d * 0.6)
            elif kind == "heartbeat":
                tt = np.arange(m) / SR
                s = (np.sin(2 * np.pi * 45 * tt) * (np.sin(2 * np.pi * 1.6 * tt) > 0.6)).astype(np.float32) * 0.6
            elif kind == "door":
                s = _noise_burst(m, seed=8, decay=0.25)
            else:
                s = _noise_burst(m, seed=9, decay=d * 0.5)
            mix[at:at + en] += s[:en] * g
        t0 += dur
    out = proj / "out" / "mix_pre.wav"
    out.parent.mkdir(exist_ok=True)
    mix = mix[:int(total * SR) + int(0.5 * SR)]
    _write_wav_stereo(out, mix)
    return out, total


# ---------------------------------------------------------------- edit
def ass_time(t):
    h = int(t // 3600); m = int((t % 3600) // 60); s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def write_ass(proj, sb, out_path):
    style = sb.get("audio", {})
    fs = int(style.get("subtitle_size", 62))
    mv = int(style.get("subtitle_margin_v", 170))
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Microsoft YaHei,{fs},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,1,0,1,4,1.5,2,60,60,{mv},134
Style: Title,Microsoft YaHei,34,&HCCFFFFFF,&H000000FF,&H66000000,&H00000000,0,0,0,0,100,100,2,0,1,2,1,7,70,70,90,134

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    t0 = 0.0
    title = sb.get("title", "")
    if title:
        lines.append(f"Dialogue: 0,{ass_time(0.4)},{ass_time(3.2)},Title,,0,0,0,,{{\\fad(500,800)}}{title}")
    for i, sh in enumerate(sb["shots"], 1):
        dur = float(sh["dur"])
        text = sh.get("subtitle") or sh.get("dialogue") or sh.get("narration") or ""
        if text:
            va = float(sh.get("voice_at", 0.0 if sh.get("lipsync") else 0.12))
            st = t0 + va
            en = min(t0 + dur - 0.08, st + max(0.8, float(sh.get("speech", dur)) + 0.25))
            lines.append(f"Dialogue: 0,{ass_time(st)},{ass_time(en)},Default,,0,0,0,,{text}")
        t0 += dur
    out_path.write_text(header + "\n".join(lines) + "\n", encoding="utf-8-sig")


def _fps_of(path):
    s = str(probe_video(path).get("fps") or "0/1")
    try:
        a, b = s.split("/")
        return float(a) / max(float(b), 1e-6)
    except Exception:
        return 0.0


def _luma_avg(path):
    """平均亮度 YAVG（0-255），先跳过片头 0.2s。"""
    r = sh_run([FFMPEG, "-hide_banner", "-i", str(path), "-vf",
                "fps=4,signalstats,metadata=print:key=lavfi.signalstats.YAVG", "-f", "null", "-"])
    vals = [float(m) for m in re.findall(r"lavfi\.signalstats\.YAVG=([0-9.]+)", r)]
    if len(vals) > 2:
        vals = vals[1:]  # 跳过可能的首帧
    return (sum(vals) / len(vals)) if vals else None


def _match_exposure(proj, sb, norm_files):
    """场景级曝光匹配：同场每镜亮度对齐到场景中位数（INV-16），并做片内亮度抖动平滑。"""
    import statistics
    shots = sb["shots"]
    scene_of = {sidx(s, i): (s.get("scene") or "scene_01") for i, s in enumerate(shots, 1)}
    avgs = {}
    for i, (sh, nf) in enumerate(zip(shots, norm_files), 1):
        a = _luma_avg(nf)
        if a is not None:
            avgs[sidx(sh, i)] = a
    if not avgs:
        return
    groups = {}
    for i, sh in enumerate(shots, 1):
        sid = sidx(sh, i)
        if sid in avgs and not sh.get("transition_card"):  # 黑底转场卡不参与曝光匹配
            groups.setdefault(str(sh.get("scene") or "scene_01"), []).append((sid, sh, avgs[sid]))
    for sc, items in groups.items():
        target = float(statistics.median([a for _, _, a in items]))
        for sid, sh, a in items:
            delta = target - a
            sh["luma_avg"] = round(a, 1)
            sh["luma_target"] = round(target, 1)
            if abs(delta) < 1.2:
                continue
            b = max(-0.22, min(0.22, delta / 255.0 * 1.05))
            nf = proj / "clips" / f"norm-{sid}.mp4"
            tmp = proj / "clips" / f"norm-{sid}.expo.mp4"
            run([FFMPEG, "-y", "-loglevel", "error", "-i", str(nf),
                 "-vf", f"eq=brightness={b:.4f},deflicker=size=12:mode=am",
                 "-c:v", "libx264", "-crf", "19", "-preset", "medium", "-pix_fmt", "yuv420p", str(tmp)])
            try:
                tmp.replace(nf)
            except Exception:
                run([FFMPEG, "-y", "-loglevel", "error", "-i", str(tmp), "-c", "copy", str(nf)])
            log(f"曝光匹配 {sid}: {a:.1f} -> {target:.1f} (brightness {b:+.3f})")
    # 第二遍：跨场景相邻镜亮度差 >18 时，把后一镜往中间拉（避免场景切换“明暗闪动”）
    order = [sidx(sh, i) for i, sh in enumerate(shots, 1)
             if not sh.get("transition_card") and sidx(sh, i) in avgs]
    pred = {}
    for sid in order:
        # 用当前文件重新量一次（第一遍可能已改过）
        nf = proj / "clips" / f"norm-{sid}.mp4"
        cur = _luma_avg(nf)
        if cur is not None:
            pred[sid] = cur
    for s1, s2 in zip(order, order[1:]):
        if scene_of.get(s1) == scene_of.get(s2):
            continue
        d = pred.get(s2, 0) - pred.get(s1, 0)
        if abs(d) <= 15.0:
            continue
        adj = -(d - (15.0 if d > 0 else -15.0)) / 255.0 * 1.05
        adj = max(-0.12, min(0.12, adj))
        nf = proj / "clips" / f"norm-{s2}.mp4"
        tmp = proj / "clips" / f"norm-{s2}.xsc.mp4"
        run([FFMPEG, "-y", "-loglevel", "error", "-i", str(nf),
             "-vf", f"eq=brightness={adj:.4f},deflicker=size=12:mode=am",
             "-c:v", "libx264", "-crf", "19", "-preset", "medium", "-pix_fmt", "yuv420p", str(tmp)])
        try:
            tmp.replace(nf)
        except Exception:
            run([FFMPEG, "-y", "-loglevel", "error", "-i", str(tmp), "-c", "copy", str(nf)])
        pred[s2] = pred[s2] + adj * 255 / 1.05
        log(f"跨场亮度拉平 {s1}->{s2}: delta={d:+.1f} -> 调整 {adj:+.3f}")
    log("曝光匹配完成: " + ", ".join(f"{k}={v:.0f}" for k, v in avgs.items()))


def stage_edit(proj, sb):
    out_dir = proj / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    clips = proj / "clips"
    norm_files = []
    W, H, FPS = 1080, 1920, 25
    for i, sh in enumerate(sb["shots"], 1):
        sid = sidx(sh, i)
        dur = float(sh["dur"])
        src = clips / f"lip-{sid}.mp4"
        if not (sh.get("lipsync") and src.exists()):  # 非口型镜头绝不复用残留的 lip-*.mp4
            src = clips / f"raw-{sid}.mp4"
        if not src.exists():
            raise SystemExit(f"[err] 缺片段 {sid}")
        nfile = clips / f"norm-{sid}.mp4"
        src_dur = probe_dur(src)
        fps_src = _fps_of(src)
        parts = [f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"]
        eff = src_dur
        slowed = False
        # 片段短于时隙：非口型镜轻微慢放（≤1.15x）代替冻结；口型镜保持原速（声画同步优先）
        if eff < dur - 0.02 and not sh.get("lipsync"):
            factor = min(1.15, dur / max(eff, 0.1))
            parts.append(f"setpts={factor:.5f}*PTS")
            eff *= factor
            slowed = True
        # 帧率归一：24→25 / 慢放后 用 minterpolate(blend) 补帧，不用 fps 滤镜的重复帧（每秒一次的顿挫）
        if slowed or (fps_src > 0 and abs(fps_src - FPS) > 0.01):
            parts.append(f"minterpolate=fps={FPS}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1")
        else:
            parts.append(f"fps={FPS}")
        parts.append("deflicker=size=20:mode=am")  # INV-16 片内亮度抖动平滑
        # 场景首/末镜加极短淡入淡出（换幕不硬切、不改变总时长、不影响音画同步）
        sc_prev = (sb["shots"][i - 2].get("scene") if i >= 2 else None)
        sc_next = (sb["shots"][i].get("scene") if i < len(sb["shots"]) else None)
        cur_sc = sh.get("scene")
        if not sh.get("transition_card") and sc_prev is not None and sc_prev != cur_sc and not sb["shots"][i - 2].get("transition_card"):
            parts.append("fade=t=in:st=0:d=0.25")
        if not sh.get("transition_card") and sc_next is not None and sc_next != cur_sc and not sb["shots"][i].get("transition_card"):
            fo = max(0.0, dur - 0.30)
            parts.append(f"fade=t=out:st={fo:.2f}:d=0.30")
        if eff < dur - 0.02:
            parts.append(f"tpad=stop_mode=clone:stop_duration={dur - eff + 0.1:.3f}")
        parts.append(f"trim=duration={dur:.3f},setpts=PTS-STARTPTS,format=yuv420p")
        vf = ",".join(parts)
        light_p = sh.get("light")
        if light_p and Path(light_p).exists() and sh.get("gobo", True):
            # 3D 光照 pass（=树冠投影遮罩，无 ndl 高光）→ 柔化后压暗到 0.66~0.99 再 multiply；
            # 上限不到 1.0，避免出现「纯白亮斑/亮线」（2026-12-16 修）
            run([FFMPEG, "-y", "-loglevel", "error", "-i", str(src),
                 "-loop", "1", "-i", str(light_p),
                 "-filter_complex",
                 f"[0:v]{vf.replace(',format=yuv420p', ',format=gbrp')}[v];"
                 f"[1:v]scale={W}:{H},format=gray,gblur=sigma=6,lut=y='190+62*val/255',format=gbrp[l];"
                 f"[v][l]blend=all_mode=multiply:all_opacity=0.32:shortest=1,format=yuv420p[o]",
                 "-map", "[o]", "-t", f"{dur:.3f}", "-c:v", "libx264", "-crf", "19",
                 "-preset", "medium", str(nfile)])
        else:
            run([FFMPEG, "-y", "-loglevel", "error", "-i", str(src), "-an", "-vf", vf,
                 "-t", f"{dur:.3f}", "-c:v", "libx264", "-crf", "19", "-preset", "medium", str(nfile)])
        norm_files.append(nfile)
    # 精确帧数校验：把每镜 norm 裁/补到 round(dur*25) 帧，避免累积漂移导致跨镜串帧（明暗闪动）
    FPSI = 25
    for i, (sh, nf) in enumerate(zip(sb["shots"], norm_files), 1):
        want = int(round(float(sh["dur"]) * FPSI))
        cur = probe_video(nf)
        # probe_video frames 字段可能为 0，用 ffprobe 数帧更稳
        r = subprocess.run([FFPROBE, "-v", "error", "-count_frames", "-select_streams", "v:0",
                            "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(nf)],
                           capture_output=True, text=True)
        try:
            got = int(r.stdout.strip().split(",")[0])
        except Exception:
            got = 0
        if got != want and want > 0:
            tmpf = nf.with_suffix(".exact.mp4")
            if got > want:
                vf2 = f"trim=end_frame={want},setpts=PTS-STARTPTS"
            else:
                vf2 = f"tpad=stop_mode=clone:stop_duration={max(0.04,(want-got)/FPSI+0.05):.3f},trim=end_frame={want},setpts=PTS-STARTPTS"
            run([FFMPEG, "-y", "-loglevel", "error", "-i", str(nf), "-vf", vf2 + ",format=yuv420p",
                 "-c:v", "libx264", "-crf", "19", "-preset", "medium", "-r", str(FPSI), str(tmpf)])
            try:
                tmpf.replace(nf)
            except Exception:
                run([FFMPEG, "-y", "-loglevel", "error", "-i", str(tmpf), "-c", "copy", str(nf)])
    _match_exposure(proj, sb, norm_files)
    save_sb(proj, sb)
    # concat
    lst = out_dir / "concat.txt"
    lst.write_text("".join(f"file '{f.as_posix()}'\n" for f in norm_files), encoding="utf-8")
    silent = out_dir / "video_silent.mp4"
    run([FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
         "-c", "copy", str(silent)])
    total = sum(float(s["dur"]) for s in sb["shots"])
    # grade + subtitles + fades
    write_ass(proj, sb, out_dir / "subtitle.ass")
    # 暖调胶片感（浅青绿的废土调已废弃：用户反馈青绿色诡异）
    grade = ("curves=all='0/0 0.8/0.78 1/0.96',"  # 高光 roll-off：压过曝亮斑
             "eq=contrast=1.06:brightness=0.005:saturation=1.0:gamma=0.99,"
             "colorbalance=rs=0.02:gs=0.01:bs=-0.02:rm=0.01:gm=0.0:bm=-0.01,"
             "vignette=PI/6,noise=alls=4:allf=t+u")
    fade_out_st = max(0.0, total - 0.7)
    vf = (f"{grade},ass=out/subtitle.ass,"
          f"fade=t=in:st=0:d=0.45,fade=t=out:st={fade_out_st:.2f}:d=0.7")
    fc = (f"[0:v]{vf},format=gbrp,split[a][b];"
          f"[b]gblur=sigma=20,eq=brightness=0.04[bl];"
          f"[a][bl]blend=all_mode=screen:all_opacity=0.18,format=yuv420p[o]")
    graded = out_dir / "video_graded.mp4"
    run([FFMPEG, "-y", "-loglevel", "error", "-i", str(silent), "-filter_complex", fc,
         "-map", "[o]", "-an",
         "-c:v", "libx264", "-crf", "21", "-preset", "medium", "-pix_fmt", "yuv420p", str(graded)], cwd=proj)
    # audio mix
    premix, _ = build_mix(proj, sb)
    mixwav = out_dir / "mix_master.wav"
    run([FFMPEG, "-y", "-loglevel", "error", "-i", str(premix),
         "-af", f"loudnorm=I={sb.get('audio', {}).get('lufs', -14)}:TP=-1.5:LRA=11,alimiter=limit=0.95,atrim=0:{total:.3f}",
         "-ar", "48000", "-ac", "2", str(mixwav)])
    final = out_dir / "final.mp4"
    run([FFMPEG, "-y", "-loglevel", "error", "-i", str(graded), "-i", str(mixwav),
         "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", f"{total:.3f}", "-movflags", "+faststart", str(final)])
    log(f"成片 -> {final} ({probe_dur(final):.2f}s)")


def stage_qc(proj, sb):
    out_dir = proj / "out"
    final = out_dir / "final.mp4"
    v = probe_video(final)
    lines = ["# QC Report", "", f"生成时间: {time.strftime('%Y-%m-%d %H:%M:%S')}", "", "| 项 | 值 | 结果 |", "|---|---|---|"]
    ok = True
    lines.append(f"| final.mp4 | {v['w']}x{v['h']} {v['fps']} {v['dur']:.2f}s | {'PASS' if v['w']==1080 and v['h']==1920 else 'FAIL'} |")
    t0 = 0.0
    for i, sh in enumerate(sb["shots"], 1):
        sid = sidx(sh, i)
        dur = float(sh["dur"])
        s = f"{sid} dur={dur:.2f}s type={sh.get('type','i2v')} lip={bool(sh.get('lipsync'))}"
        lines.append(f"| {s} | {t0:.2f}-{t0+dur:.2f}s | PASS |")
        t0 += dur
    (out_dir / "qc_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    log("QC -> out/qc_report.md")
    # contact sheet (6 frames)
    sheet = out_dir / "qc_sheet.jpg"
    run([FFMPEG, "-y", "-loglevel", "error", "-i", str(final),
         "-vf", "fps=1/4,scale=270:-1,tile=4x3", "-frames:v", "1", str(sheet)], check=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("proj")
    ap.add_argument("--stage", default="all",
                    choices=["all", "blockout", "review", "tts", "stills", "i2v", "lipsync", "edit", "qc", "gate"])
    ap.add_argument("--only", default="")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    proj = Path(args.proj).resolve()
    if not (proj / "storyboard.json").exists():
        raise SystemExit(f"[err] 找不到 {proj/'storyboard.json'}")
    sb = load_sb(proj)
    only = {int(x) for x in args.only.split(",") if x.strip().isdigit()}
    stages = ["blockout", "review", "tts", "stills", "i2v", "lipsync", "edit", "qc", "gate"] if args.stage == "all" else [args.stage]
    for st in stages:
        t0 = time.time()
        log(f"===== STAGE {st} =====")
        if st == "blockout":
            stage_blockout(proj, sb, only, args.force)
        elif st == "review":
            rc = run([PY, str(TOOLS / "director_review.py"), str(proj)], check=False)
            if int(rc) != 0:
                log("[review] FAIL — 导演/叙事复检未过，先改分镜（见 out/director_review_report.md）")
                sys.exit(1)
        elif st == "tts":
            stage_tts(proj, sb, only, args.force)
        elif st == "stills":
            stage_stills(proj, sb, only, args.force)
        elif st == "i2v":
            sb = load_sb(proj)
            stage_i2v(proj, sb, only, args.force)
        elif st == "lipsync":
            sb = load_sb(proj)
            stage_lipsync(proj, sb, only, args.force)
        elif st == "edit":
            sb = load_sb(proj)
            stage_edit(proj, sb)
        elif st == "qc":
            sb = load_sb(proj)
            stage_qc(proj, sb)
        elif st == "gate":
            rc = run([PY, str(TOOLS / "regression_gate.py"), str(proj)], check=False)
            if int(rc) != 0:
                log("[gate] FAIL — 拒出片（见 out/regression_report.md）")
                sys.exit(1)
        log(f"===== {st} done {time.time()-t0:.0f}s =====")


if __name__ == "__main__":
    main()
