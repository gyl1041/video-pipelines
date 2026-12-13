#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
脸部细节重建：把 MuseTalk 同步后的片段里那张「糊脸」用 SDXL FaceDetailer 重建一遍。

为什么必须加这一步（嘴糊的真正原因）：
  1. i2v 只出 832x480 —— 特写镜里整张脸在源画面里只有 300~400px；
  2. MuseTalk 把脸抠出来缩到 **固定 256x256** 重绘嘴型，再缩放贴回去，
     嘴部区域的高频细节在这一步被彻底抹掉（贴回去的还是 256 的水平）；
  3. RealESRGAN 只是放大重建，不能凭空造出唇纹、皮肤毛孔。
  三步叠加 → 成片里嘴和脸颊都是糊的（实测嘴部 Laplacian 方差 5~23，静帧是 200~380）。

这一步做什么：
  用 Impact Pack 的 FaceDetailer 把每一帧里的人脸框抠出来、放大到 guide_size（默认 1024）
  再用 Juggernaut 写实底模重绘，然后按 SAM 蒙版羽化贴回原帧。

denoise 的取舍（实测，第 06 镜）：
  denoise 0.30 —— 嘴部 Laplacian 12.7/10.9/11.8 → 12.7/11.9/9.9，几乎没动，眼睛还变柔了；
  denoise 0.60 —— 嘴部涨到 31.2/21.0/24.9（约 2 倍），但脸型跑偏，insightface 余弦 0.55 → 0.44。
  所以默认 0.55 + 把 IP-Adapter FaceID 挂到 detailer 的 model 上：
  高 denoise 补唇纹/毛孔，身份用系列参考图（ref_images）锁住。

顺序（不能乱）：
  i2v -> lipsync(MuseTalk) -> **face_restore** -> upscale(RealESRGAN) -> render
  在 upscale 之前做，是因为重建出来的细节要交给 RealESRGAN 一起放大；
  在 lipsync 之后做，是因为 FaceDetailer 会改嘴，必须在嘴型定稿之后再补质感。

用法:
  py tools\\face_restore.py projects\\shortdrama\\<名>\\ep\\video.json
  py tools\\face_restore.py <video.json> --only 2,3,4 --denoise 0.28 --guide 896
  py tools\\face_restore.py <video.json> --only 6 --probe 4      # 只抽 4 帧出对比图，先看效果
  py tools\\face_restore.py <video.json> --dry-run
"""
import os
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import urllib.request
from pathlib import Path

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
PUBLIC = ROOT / "public"
COMFY_ROOT = Path(os.environ.get("COMFY_DIR", "/opt/ComfyUI/ComfyUI"))
COMFY_URL = "http://127.0.0.1:8188"
FFMPEG = os.environ.get("FFMPEG") or "ffmpeg"
WORK = Path(tempfile.gettempdir()) / "autovideo_facerestore"
PROBE_DIR = ROOT / "_chk" / "probe"

FACE_MODEL = "bbox/face_yolov8m.pt"
SAM_MODEL = "sam_vit_b_01ec64.pth"

# 只描述脸，不描述衣服场景：FaceDetailer 只重绘脸框，写衣服进去会污染。
FACE_POS_TAIL = ("photorealistic cinematic film still, head and shoulders close up, "
                 "natural skin texture with visible pores, fine lip texture, sharp focus on eyes and mouth, "
                 "hard cold north-asian overcast daylight, no beauty retouching, no makeup, subtle film grain")
FACE_NEG_TAIL = ("blurry, soft focus, lowres, jpeg artifacts, plastic skin, waxy skin, airbrushed, "
                 "beauty filter, makeup, lipstick, anime, manga, illustration, painting, cg render, "
                 "oversized round eyes, doll-like, deformed face, extra teeth")


def log(m):
    print(f"[face {time.strftime('%H:%M:%S')}] {m}", flush=True)


def ffmpeg():
    return FFMPEG if Path(FFMPEG).exists() else "ffmpeg"


def probe(path, entries):
    fp = str(Path(ffmpeg()).with_name("ffprobe.exe"))
    if not Path(fp).exists():
        fp = "ffprobe"
    out = subprocess.check_output(
        [fp, "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=" + entries, "-of", "csv=p=0", str(path)], text=True)
    return [x.strip() for x in out.strip().split(",") if x.strip()]


def extract_frames(src, dst: Path):
    w, h = probe(src, "width,height")[:2]
    rate = probe(src, "r_frame_rate")[0]
    num, den = rate.split("/")
    fps = float(num) / float(den or 1)
    dst.mkdir(parents=True, exist_ok=True)
    subprocess.run([ffmpeg(), "-y", "-v", "error", "-i", str(src),
                    "-vsync", "passthrough", str(dst / "%05d.png")], check=True)
    return fps, int(w), int(h), len(list(dst.glob("*.png")))


class Comfy:
    def __init__(self, base=COMFY_URL):
        self.base = base.rstrip("/")

    def up(self, timeout=3):
        try:
            urllib.request.urlopen(self.base + "/system_stats", timeout=timeout).read()
            return True
        except Exception:
            return False

    def post(self, path, payload):
        req = urllib.request.Request(
            self.base + path, data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode())

    def get(self, path, timeout=60):
        with urllib.request.urlopen(self.base + path, timeout=timeout) as r:
            return json.loads(r.read().decode())

    def upload(self, path: Path, name: str):
        boundary = "----Comfy" + uuid.uuid4().hex
        body = b""
        body += f"--{boundary}\r\n".encode()
        body += f'Content-Disposition: form-data; name="image"; filename="{name}"\r\n'.encode()
        body += b"Content-Type: image/png\r\n\r\n" + path.read_bytes() + b"\r\n"
        body += f"--{boundary}\r\n".encode()
        body += b'Content-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n'
        body += f"--{boundary}--\r\n".encode()
        req = urllib.request.Request(
            self.base + "/upload/image", data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read().decode()).get("name", name)

    def checkpoints(self):
        info = self.get("/object_info/CheckpointLoaderSimple")
        spec = info["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"]
        first = spec[0] if isinstance(spec, list) else None
        if isinstance(first, list):
            return first
        if isinstance(first, str) and first == "COMBO" and len(spec) > 1:
            return (spec[1] or {}).get("options", [])
        return []


def build_wf(img_name, ckpt, pos, neg, out_prefix, guide, denoise, steps, cfg,
             seed, crop_factor, dilation, feather, ref_name=None,
             faceid_weight=0.0, faceidv2_weight=0.0, faceid_lora=0.6):
    wf = {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ckpt}},
        "2": {"class_type": "LoadImage", "inputs": {"image": img_name}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": pos, "clip": ["1", 1]}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": ["1", 1]}},
        "5": {"class_type": "UltralyticsDetectorProvider", "inputs": {"model_name": FACE_MODEL}},
        "6": {"class_type": "SAMLoader", "inputs": {"model_name": SAM_MODEL, "device_mode": "AUTO"}},
    }
    # denoise 拉到 0.5+ 才能真的补出唇纹/毛孔，但会掉脸型；
    # 所以把 IP-Adapter FaceID 接到 detailer 的 model 上，重绘时把身份按参考图锁住。
    model_ref = ["1", 0]
    if ref_name and faceid_weight > 0:
        wf["10"] = {"class_type": "LoadImage", "inputs": {"image": ref_name}}
        wf["11"] = {"class_type": "IPAdapterUnifiedLoaderFaceID",
                    "inputs": {"model": ["1", 0], "preset": "FACEID PLUS V2",
                               "lora_strength": float(faceid_lora), "provider": "CUDA"}}
        wf["12"] = {"class_type": "IPAdapterFaceID", "inputs": {
            "model": ["11", 0], "ipadapter": ["11", 1], "image": ["10", 0],
            "weight": float(faceid_weight), "weight_faceidv2": float(faceidv2_weight),
            "weight_type": "linear", "combine_embeds": "concat",
            "start_at": 0.0, "end_at": 1.0, "embeds_scaling": "V only"}}
        model_ref = ["12", 0]
    wf["7"] = {"class_type": "FaceDetailer", "inputs": {
            "image": ["2", 0], "model": model_ref, "clip": ["1", 1], "vae": ["1", 2],
            "guide_size": float(guide), "guide_size_for": True,
            "max_size": float(max(1024, guide)),
            "seed": int(seed), "steps": int(steps), "cfg": float(cfg),
            "sampler_name": "dpmpp_2m", "scheduler": "karras",
            "positive": ["3", 0], "negative": ["4", 0], "denoise": float(denoise),
            "feather": int(feather), "noise_mask": True, "force_inpaint": True,
            "bbox_threshold": 0.5, "bbox_dilation": int(dilation),
            "bbox_crop_factor": float(crop_factor),
            "sam_detection_hint": "center-1", "sam_dilation": 0, "sam_threshold": 0.93,
            "sam_bbox_expansion": 0, "sam_mask_hint_threshold": 0.7,
            "sam_mask_hint_use_negative": "False", "drop_size": 10,
            "bbox_detector": ["5", 0], "wildcard": "", "cycle": 1,
            "sam_model_opt": ["6", 0], "segm_detector_opt": ["5", 1],
    }}
    wf["8"] = {"class_type": "SaveImage",
               "inputs": {"images": ["7", 0], "filename_prefix": out_prefix}}
    return wf


def run_frames(c: Comfy, frames, opts):
    """全部提交再统一轮询，返回 {原帧名: 输出路径}。"""
    pids = {}
    t0 = time.time()
    for f in frames:
        name = c.upload(f, f.name)
        wf = build_wf(name, opts["ckpt"], opts["pos"], opts["neg"],
                      f"{opts['prefix']}_p{f.stem}", opts["guide"], opts["denoise"],
                      opts["steps"], opts["cfg"], opts["seed"], opts["crop_factor"],
                      opts["dilation"], opts["feather"], opts.get("ref_name"),
                      opts.get("faceid_weight", 0.0), opts.get("faceidv2_weight", 0.0),
                      opts.get("faceid_lora", 0.6))
        try:
            r = c.post("/prompt", {"prompt": wf, "client_id": str(uuid.uuid4())})
        except Exception as e:
            raise RuntimeError(f"提交失败 {f.name}: {e}")
        pids[r["prompt_id"]] = f

    got = {}
    remain = dict(pids)
    last = 0
    while remain:
        time.sleep(1.5)
        for pid in list(remain):
            try:
                h = c.get("/history/" + pid, timeout=30)
            except Exception:
                continue
            if pid not in h:
                continue
            entry = h[pid]
            st = entry.get("status", {})
            if st.get("status_str") == "error":
                raise RuntimeError("ComfyUI: " + json.dumps(st, ensure_ascii=False)[:600])
            for node_out in entry.get("outputs", {}).values():
                for img in node_out.get("images", []):
                    got[remain[pid].name] = (COMFY_ROOT / "output"
                                             / img.get("subfolder", "") / img["filename"])
                    break
            remain.pop(pid)
        done = len(pids) - len(remain)
        if done and done != last:
            el = time.time() - t0
            eta = el / done * (len(pids) - done)
            log(f"  {done}/{len(pids)} 帧  已用 {el/60:.1f}min  ETA {eta/60:.1f}min")
            last = done
        if time.time() - t0 > 7200:
            raise RuntimeError(f"超时，还剩 {len(remain)} 帧")
    return got


def series_info(cfg_path: Path):
    """读 series.json：底模、角色脸描述、风格、负面词。"""
    sp = cfg_path.parent.parent / "series.json"
    if not sp.exists():
        return {}, {}, {}, ""
    sj = json.loads(sp.read_text(encoding="utf-8-sig"))
    return (sj.get("characters", {}) or {},
            sj.get("style", {}) or {},
            sj.get("locations", {}) or {},
            (sj.get("negative_extra") or "").strip())


def scene_prompt(sc, characters, style, extra_neg):
    """只能写脸：cast 里第一个角色的 appearance，不带 wardrobe。"""
    cast = sc.get("cast") or ([sc.get("speaker")] if sc.get("speaker") else [])
    who = sc.get("on_screen") or (cast[0] if cast else "")
    face = characters.get(who, {}) if who else {}
    parts = [face.get("appearance", "")]
    photo = style.get("photo", "")
    if photo and "no makeup" in face.get("appearance", ""):
        # appearance 已经自带 "no makeup"，photo 里重复的部分去掉也能跑，留着更稳
        pass
    parts += [photo, FACE_POS_TAIL]
    pos = ", ".join(x for x in parts if x)
    neg = ", ".join(x for x in (extra_neg, FACE_NEG_TAIL) if x)
    return who, pos, neg


def ref_path(cfg_path: Path, characters, who):
    """角色参考图路径（series.json 里 ref_images[0]，相对系列目录）。"""
    face = characters.get(who, {}) or {}
    refs = face.get("ref_images") or []
    if not refs:
        return None
    p = cfg_path.parent.parent / refs[0]
    return p if p.exists() else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config", help="projects/xxx/video.json")
    ap.add_argument("--only", default="", help="逗号分隔场号")
    ap.add_argument("--force", action="store_true", help="已重建过也重做")
    ap.add_argument("--denoise", type=float, default=0.55,
                    help="低 denoise 保不住嘴型，高 denoise 才补得出唇纹；靠 FaceID 锁身份")
    ap.add_argument("--guide", type=float, default=1024, help="脸框重建目标尺寸")
    ap.add_argument("--steps", type=int, default=18)
    ap.add_argument("--cfg", type=float, default=4.5)
    ap.add_argument("--crop-factor", type=float, default=1.8, help="越小脸占比越大、越清晰")
    ap.add_argument("--dilation", type=int, default=16)
    ap.add_argument("--feather", type=int, default=10)
    ap.add_argument("--no-faceid", action="store_true",
                    help="不挂 IP-Adapter FaceID（denoise 高时会明显换脸）")
    ap.add_argument("--faceid-weight", type=float, default=None,
                    help="覆盖 series.json 的 faceid_weight（默认 0.55）")
    ap.add_argument("--faceidv2-weight", type=float, default=None,
                    help="覆盖 series.json 的 faceidv2_weight（默认 0.8）")
    ap.add_argument("--faceid-lora", type=float, default=0.6, help="FaceID 自带 LoRA 强度")
    ap.add_argument("--probe", type=int, default=0, help="只处理 N 张均匀抽帧，出对比图")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    cfg_path = Path(args.config).resolve()
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    only = {int(x) for x in args.only.split(",") if x.strip().isdigit()}
    characters, style, _locs, extra_neg = series_info(cfg_path)
    ckpt = style.get("base_model")

    jobs = []
    for i, sc in enumerate(cfg.get("scenes", []), 1):
        if only and i not in only:
            continue
        if not sc.get("clip"):
            continue
        if sc.get("faceRestored") and not args.force:
            log(f"{i:02d} 已重建过，跳过（--force 重做）")
            continue
        who, pos, neg = scene_prompt(sc, characters, style, extra_neg)
        if not who:
            log(f"{i:02d} 无出镜角色（空镜/旁白），跳过")
            continue
        face = characters.get(who, {}) or {}
        fid_w = (args.faceid_weight if args.faceid_weight is not None
                 else float(face.get("faceid_weight", 0.55)))
        fidv2_w = (args.faceidv2_weight if args.faceidv2_weight is not None
                   else float(face.get("faceidv2_weight", 0.8)))
        if args.no_faceid:
            fid_w = 0.0
        refp = ref_path(cfg_path, characters, who)
        if fid_w > 0 and not refp:
            log(f"{i:02d} {who} 没有参考图，退回无 FaceID 重建（身份可能漂）")
        jobs.append(dict(idx=i, sc=sc, clip=PUBLIC / sc["clip"], who=who,
                         pos=pos, neg=neg, refp=refp,
                         fid_w=fid_w, fidv2_w=fidv2_w))

    if not jobs:
        log("没有需要重建细节的镜头")
        return
    log(f"待重建 {len(jobs)} 镜: " + ", ".join(f"{j['idx']:02d}({j['who']})" for j in jobs))
    for j in jobs:
        log(f"  {j['idx']:02d} {j['clip'].name} {probe(j['clip'], 'width,height')} "
            f"{j['who']} faceid={j['fid_w']:g}/{j['fidv2_w']:g}"
            f"{'' if j['refp'] else ' (无参考图)'}")
    if args.dry_run:
        return

    sys.path.insert(0, str(ROOT / "tools"))
    import short_drama as sd  # 复用启停 ComfyUI（SDXL 要关 aimdo）

    c = Comfy()
    started = False
    if not c.up():
        sd.start_comfy(disable_dynamic_vram=True)
        started = True
    try:
        cks = c.checkpoints()
        if not ckpt:
            ckpt = next((x for x in cks if "uggernaut" in x), cks[0])
        if ckpt not in cks:
            raise SystemExit(f"[err] ComfyUI 读不到底模 {ckpt}，现有：{cks}")

        # 参考图先传一次：ComfyUI 侧的 LoadImage 只认它自己 input 目录里的文件名
        ref_names = {}
        for jb in jobs:
            if jb["refp"] and jb["fid_w"] > 0 and jb["refp"] not in ref_names:
                ref_names[jb["refp"]] = c.upload(jb["refp"], jb["refp"].name)
                log(f"上传参考图 {jb['refp'].name} -> {ref_names[jb['refp']]}")

        for jb in jobs:
            i, sc, clip = jb["idx"], jb["sc"], jb["clip"]
            who, pos, neg = jb["who"], jb["pos"], jb["neg"]

            def make_opts(prefix):
                return dict(ckpt=ckpt, pos=pos, neg=neg, prefix=prefix,
                            guide=args.guide, denoise=args.denoise, steps=args.steps,
                            cfg=args.cfg, seed=sc.get("seed") or 12345,
                            crop_factor=args.crop_factor, dilation=args.dilation,
                            feather=args.feather,
                            ref_name=ref_names.get(jb["refp"]) if jb["fid_w"] > 0 else None,
                            faceid_weight=jb["fid_w"], faceidv2_weight=jb["fidv2_w"],
                            faceid_lora=args.faceid_lora)

            if args.probe and args.probe > 0:
                # 探针模式：只抽几帧，输出 原帧 / 重建帧 并排对比，人工先看
                d = PROBE_DIR / f"fr{i:02d}"
                shutil.rmtree(d, ignore_errors=True)
                d.mkdir(parents=True, exist_ok=True)
                frames_dir = d / "in"
                fps, w, h, n = extract_frames(clip, frames_dir)
                frames = sorted(frames_dir.glob("*.png"))
                idx = [int(round(k * (len(frames) - 1) / max(1, args.probe - 1)))
                       for k in range(args.probe)] if len(frames) > 1 else [0]
                picked = [frames[k] for k in sorted(set(idx))]
                log(f"{i:02d} 探针 {len(picked)}/{n} 帧 {w}x{h} denoise={args.denoise} "
                    f"faceid={jb['fid_w']:g}")
                got = run_frames(c, picked, make_opts(f"facerest/probe/{i:02d}"))
                for f in picked:
                    if f.name not in got:
                        raise RuntimeError(f"{f.name} 无输出")
                    # 并排对比，放大 2 倍看清嘴部
                    subprocess.run([ffmpeg(), "-y", "-v", "error",
                                    "-i", str(f), "-i", str(got[f.name]),
                                    "-filter_complex",
                                    "[0:v][1:v]hstack=inputs=2,scale=iw*2:ih*2:flags=neighbor",
                                    str(d / f"cmp_{f.stem}.png")], check=True)
                log(f"{i:02d} 对比图 -> {d}")
                continue

            d = cfg_path.parent / "_tmp" / "facerestore" / f"{i:02d}"
            shutil.rmtree(d, ignore_errors=True)
            d.mkdir(parents=True, exist_ok=True)
            frames_dir = d / "in"
            fps, w, h, n = extract_frames(clip, frames_dir)
            log(f"{i:02d} 拆帧 {n} 帧 @{fps:g}fps {w}x{h}"
                f"（{who} denoise={args.denoise} guide={args.guide:g} faceid={jb['fid_w']:g}）")

            frames = sorted(frames_dir.glob("*.png"))
            got = run_frames(c, frames, make_opts(f"facerest/{cfg_path.parent.name}/{i:02d}"))
            miss = [f.name for f in frames if f.name not in got]
            if miss:
                raise RuntimeError(f"{i:02d} 缺 {len(miss)} 帧：{miss[:3]}")

            seq = d / "seq"
            seq.mkdir(exist_ok=True)
            for k, f in enumerate(frames, 1):
                shutil.copyfile(got[f.name], seq / f"{k:05d}.png")
            tmp_out = d / "restored.mp4"
            subprocess.run([ffmpeg(), "-y", "-v", "error", "-framerate", f"{fps:g}",
                            "-i", str(seq / "%05d.png"),
                            "-c:v", "libx264", "-preset", "medium", "-crf", "14",
                            "-pix_fmt", "yuv420p", str(tmp_out)], check=True)
            shutil.copyfile(tmp_out, clip)
            sc["faceRestored"] = True
            sc["faceRestoreDenoise"] = args.denoise
            cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            log(f"{i:02d} OK -> {clip.name} {probe(clip, 'width,height')}")
            shutil.rmtree(d, ignore_errors=True)
        if not args.probe:
            log(f"完成 {len(jobs)} 镜")
    finally:
        if started:
            sd.kill_comfy()


if __name__ == "__main__":
    main()
