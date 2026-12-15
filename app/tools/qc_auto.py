# -*- coding: utf-8 -*-
"""
qc_auto.py — 短剧流水线自动质检 + 自动修复建议（用 D:\\APP\\python312 跑，有 cv2/insightface）

检查项
------
1. 冻帧风险：每个镜头 clip 时长 < 幕槽(台词+gap) → Remotion 会冻末帧卡顿
2. 帧率统一：各 clip fps 是否一致
3. 道具镜误加 FaceID：visual 描述的是道具特写/手部，却 cast 了人物
4. 性别漂移：按 series.json 里角色 appearance 判定的性别 vs 生成静帧识别到的性别
5. 嘴部清晰度：对口型镜头的嘴部区域 Laplacian 方差（低=糊）
6. 声音缺失：final.mp4 音轨 RMS 是否过低 / sfx.json 是否配了 bgm+ambience

用法::
    python312 qc_auto.py <video.json> [--still-dir <dir>] [--fix-dry]
退出码 0=通过(可能带 WARN) 1=有 FAIL
"""
import os
import argparse, json, re, subprocess, sys, tempfile
from pathlib import Path
import numpy as np

PUBLIC = (Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)) / "public"
FFPROBE = os.environ.get("FFPROBE") or "ffprobe"
FFMPEG = os.environ.get("FFMPEG") or "ffmpeg"
PROP_WORDS = re.compile(r"(close[- ]?up of|extreme close|pouch|diamond|hand beside|on (a|the) (metal )?desk|paper file|prop|物件|特写|道具)", re.I)
HUMAN_WORDS = re.compile(r"(man|woman|he |she |police|officer|chief|young man|mustache|face)", re.I)


def _run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def probe_streams(path):
    o = _run([FFPROBE, "-v", "error", "-select_streams", "v:0",
              "-show_entries", "stream=r_frame_rate,nb_frames,width,height,duration",
              "-of", "json", str(path)])
    try:
        s = json.loads(o.stdout)["streams"][0]
        num, den = s.get("r_frame_rate", "30/1").split("/")
        fps = float(num) / float(den or 1)
        nf = int(s["nb_frames"]) if s.get("nb_frames") not in (None, "N/A") else 0
        if not nf and s.get("duration"):
            nf = int(round(float(s["duration"]) * fps))
        return fps, nf, int(s.get("width", 0)), int(s.get("height", 0))
    except Exception:
        return 0.0, 0, 0, 0


def audio_rms(path, start=0, dur=None):
    cmd = [FFMPEG, "-v", "error", "-i", str(path)]
    if dur:
        cmd += ["-ss", str(start), "-t", str(dur)]
    cmd += ["-af", "volumedetect", "-f", "null", "-"]
    o = _run(cmd)
    m = re.search(r"mean_volume:\s*(-?\d+\.?\d*) dB", o.stderr)
    return float(m.group(1)) if m else None


def extract_frame(clip, t, out):
    _run([FFMPEG, "-y", "-v", "error", "-ss", str(t), "-i", str(clip),
          "-frames:v", "1", str(out)])
    return out.exists()


# ---------------- 面部：性别 + 嘴部清晰度 ----------------
_app = None

class _HaarFace:
    __slots__ = ("bbox", "sex", "age")
    def __init__(self, bbox):
        self.bbox = bbox; self.sex = None; self.age = 0

class _HaarApp:
    """insightface 不可用时的兜底：只做检测(bbox)，性别/年龄未知。"""
    def __init__(self):
        import cv2
        self.cv2 = cv2
        p = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
        self.cas = cv2.CascadeClassifier(p)
    def get(self, img):
        g = self.cv2.cvtColor(img, self.cv2.COLOR_BGR2GRAY)
        rects = self.cas.detectMultiScale(g, 1.15, 5, minSize=(40, 40))
        return [_HaarFace((x, y, x + w, y + h)) for (x, y, w, h) in rects]

def get_app():
    global _app
    if _app is None:
        try:
            from insightface.app import FaceAnalysis
            _app = FaceAnalysis(name="buffalo_l", providers=["CPUExecutionProvider"])
            _app.prepare(ctx_id=-1, det_size=(640, 640))
        except Exception as e:
            print(f"[qc] insightface 不可用({e})，改用 Haar 兜底（性别/年龄检测关闭）")
            _app = _HaarApp()
    return _app


def face_info(img_path):
    import cv2
    img = cv2.imread(str(img_path))
    if img is None:
        return None
    faces = get_app().get(img)
    if not faces:
        return None
    f = max(faces, key=lambda x: (x.bbox[2] - x.bbox[0]) * (x.bbox[3] - x.bbox[1]))
    x1, y1, x2, y2 = [int(v) for v in f.bbox]
    _sraw = getattr(f, "sex", None)
    if _sraw is None:
        sex = "?"
    else:
        sex = "M" if str(_sraw) in ("M", "1") else "F"
    age = int(getattr(f, "age", 0) or 0)
    # 嘴部区域：人脸下半部中间
    fw, fh = x2 - x1, y2 - y1
    mx1 = x1 + int(fw * 0.28); mx2 = x1 + int(fw * 0.72)
    my1 = y1 + int(fh * 0.60); my2 = y1 + int(fh * 0.92)
    mx1, my1 = max(0, mx1), max(0, my1)
    crop = img[my1:my2, mx1:mx2]
    sharp = 0.0
    if crop.size:
        g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        sharp = float(cv2.Laplacian(g, cv2.CV_64F).var())
    return {"sex": sex, "age": age, "sharp": sharp,
            "face_px": (x2 - x1, y2 - y1)}


def expected_gender(appearance: str):
    a = (appearance or "").lower()
    if re.search(r"\b(1boy|1man|male|man)\b", a) or "男" in (appearance or ""):
        return "M"
    if re.search(r"\b(1girl|1woman|female|woman)\b", a) or "女" in (appearance or ""):
        return "F"
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--still-dir", default="")
    ap.add_argument("--fix-dry", action="store_true", help="只打印可自动修复的项")
    args = ap.parse_args()

    cfg_path = Path(args.video).resolve()
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    proj = cfg_path.parent.name
    fps = cfg.get("fps", 30)
    gap = cfg.get("gap_ms", 0)
    cues_p = cfg_path.parent / "out" / "cues.json"
    cues = json.loads(cues_p.read_text(encoding="utf-8-sig")) if cues_p.exists() else []
    still_dir = Path(args.still_dir) if args.still_dir else (cfg_path.parent / "stills")

    # 系列角色表
    series = {}
    sp = cfg_path.parent.parent / "series.json"
    if not sp.exists():
        sp = cfg_path.parent / "series.json"
    if sp.exists():
        series = json.loads(sp.read_text(encoding="utf-8-sig")).get("characters", {})

    fails, warns = [], []
    print(f"=== QC {proj} · {len(cfg.get('scenes', []))} 幕 ===")

    fps_set = set()
    for i, sc in enumerate(cfg["scenes"], 1):
        cul = cfg["scenes"]
        clip_rel = sc.get("clip")
        cue_dur = cues[i - 1]["dur"] / 1000.0 if i - 1 < len(cues) and cues[i - 1].get("dur") else None
        tag = f"[{i:02d}]"

        if not clip_rel:
            warns.append(f"{tag} 无 clip（将用静帧 Ken Burns）")
            continue
        clip = PUBLIC / clip_rel
        if not clip.exists():
            fails.append(f"{tag} clip 缺失: {clip}")
            continue

        cfps, nf, w, h = probe_streams(clip)
        fps_set.add(round(cfps, 2))
        clip_dur = nf / cfps if cfps else 0

        # 1. 冻帧（仅对口型镜 FAIL：说话脸末帧停住=嘴不动但有声；静态空镜/道具镜停留不可见，只提示）
        if cue_dur and cfps:
            slot = cue_dur + (gap / 1000.0 if cfg.get("overlap_ms") is None else 0)
            if clip_dur + 1.0 / cfps < slot - 0.05:
                msg = f"{tag} 冻帧风险: clip {clip_dur:.2f}s < 幕槽 {slot:.2f}s (差 {slot - clip_dur:.2f}s)"
                if sc.get("lip") is True:
                    fails.append(f"{msg} → 末帧冻结卡顿")
                else:
                    warns.append(f"{msg}（静态镜，末帧停留不可见）")

        # 3. 道具镜误加 FaceID（visual 是 close-up 道具/手，却 cast 人物）
        visual = sc.get("visual") or sc.get("i2v_prompt") or ""
        cast = sc.get("cast") or []
        is_closeup = bool(re.match(r"^\s*(extreme[- ])?close[- ]?up\b", visual, re.I))
        person_subject = bool(re.search(
            r"\b(face|portrait|staring|looking|smile|eyes|chief|officer|boy|girl|woman)\b", visual, re.I)
            or re.search(r"\b(young|old|\d+\s*year[- ]old)\s+man\b", visual, re.I))
        if cast and is_closeup and not person_subject:
            fails.append(f"{tag} 道具镜却 cast 了人物 {cast}（FaceID 会把道具画成人脸，应删 cast + lip=false）")

        # 2/4/5. 静帧性别 + 嘴部清晰度（仅人物正脸镜）
        still = still_dir / f"shot-{i:02d}.png"
        if not still.exists():
            still = still_dir / f"scene-{i:02d}.png"
        if still.exists() and cast:
            fi = face_info(still)
            if fi is None:
                warns.append(f"{tag} 静帧未识别到人脸（cast={cast}）")
            else:
                exp = expected_gender(series.get(cast[0], {}).get("appearance", ""))
                if exp and fi["sex"] in ("M", "F") and fi["sex"] != exp:
                    fails.append(f"{tag} 性别漂移: cast「{cast[0]}」应为{exp}，静帧识别={fi['sex']} age={fi['age']}")
                # 5. 嘴部清晰度（对口型镜看 clip 中段帧）
                if sc.get("lip", True) is not False:
                    tmp = Path(tempfile.gettempdir()) / f"qc_mouth_{i}.png"
                    if clip_dur > 0.5 and extract_frame(clip, clip_dur * 0.5, tmp):
                        ci = face_info(tmp)
                        if ci and ci["sharp"] < 60:
                            warns.append(f"{tag} 嘴部偏糊 sharp={ci['sharp']:.0f}(<60) face={ci['face_px']}")
            # 双人镜：clip 里应能同时出现 cast 的所有人
            if len(cast) >= 2:
                import cv2
                tmp2 = Path(tempfile.gettempdir()) / f"qc_faces_{i}.png"
                if clip_dur > 0.5 and extract_frame(clip, clip_dur * 0.55, tmp2):
                    img = cv2.imread(str(tmp2))
                    n_faces = len(get_app().get(img)) if img is not None else 0
                    if n_faces < len(cast):
                        fails.append(f"{tag} 双人镜 cast={cast} 但 clip 只识别到 {n_faces} 张脸（有人物缺失/漂移）")

    # 2. 帧率统一
    if len(fps_set) > 1:
        fails.append(f"帧率不统一: {sorted(fps_set)}（拼接会顿挫，应统一到 {fps}）")

    # 6. 声音
    final = cfg_path.parent / "out" / "final.mp4"
    sfx_json = cfg_path.parent / "sfx.json"
    plan = cfg.get("sfx") or (json.loads(sfx_json.read_text(encoding="utf-8-sig")) if sfx_json.exists() else None)
    if final.exists():
        rms = audio_rms(final)
        if rms is not None and rms < -55:
            fails.append(f"最终音轨几乎静音 mean={rms:.1f}dB（无 BGM/环境音/拟音）")
        elif rms is not None:
            print(f"  音轨 mean={rms:.1f}dB")
    if not plan:
        warns.append("未配 sfx.json / video.json.sfx → 无环境音/BGM/拟音")
    else:
        if not plan.get("bgm"):
            warns.append("sfx 计划无 BGM")
        if not plan.get("ambience"):
            warns.append("sfx 计划无环境音(ambience)")

    print()
    for w in warns:
        print("  WARN ", w)
    for f in fails:
        print("  FAIL ", f)
    print(f"\n结果: {'PASS' if not fails else 'FAIL'}  ({len(fails)} FAIL / {len(warns)} WARN)")
    sys.exit(0 if not fails else 1)


if __name__ == "__main__":
    main()
