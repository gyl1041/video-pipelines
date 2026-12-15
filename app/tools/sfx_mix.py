#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
环境音 / 拟音 / BGM 混音（P0~P4 通用，纯本地、无 GPU、无可商用素材依赖）

设计
----
1) 声音床（ambience）：雨、风、城市、室内、环境垫底，循环铺满全片，首尾淡入淡出。
2) 事件音（events）：脚步、枪声、开门、挥动/闪避、心跳，按时间点叠加。
3) BGM：可选，循环 + 音量 + 对白自动闪避（sidechaincompress）。
4) 所有程序化音效由本脚本用 Python 合成 WAV 并缓存，第一次跑自动生成；
   如有真实素材，放到 assets/library/<类型>.wav|mp3 会优先使用。

用法
----
    # 预置音效库（首次运行会自动生成，手动也可）
    D:\\APP\\python\\python.exe tools\\sfx_mix.py --gen
    D:\\APP\\python\\python.exe tools\\sfx_mix.py --list

    # 直接混一个成片（默认输出 final-sfx.mp4）
    ... sfx_mix.py projects\\shortdrama\\<项目>\\ep01\\out\\final.mp4 --plan sfx.json

    # 也可以传 video.json：自动找 out/final.mp4 和同级 sfx.json
    ... sfx_mix.py projects\\shortdrama\\<项目>\\ep01\\video.json

    # 没有 sfx.json 时，按台词/场景关键词自动生成一版（--auto），再混
    ... sfx_mix.py <video.json> --auto --dry-run
    ... sfx_mix.py <video.json> --auto

    # 原地替换（流水线用）
    ... sfx_mix.py <video.json> --in-place

sfx.json 结构
--------------
{
  "ambience": [
    {"type": "rain",   "gain_db": -24, "fade_ms": 1500},
    {"type": "wind",   "gain_db": -27}
  ],
  "events": [
    {"type": "footsteps", "start": 3.2, "gain_db": -14},
    {"type": "gunshot",   "start": 12.5, "gain_db": -8}
  ],
  "bgm": {"file": "bgm/tense.mp3", "gain_db": -26, "duck": true, "loop": true, "fade_ms": 800}
}

约定
----
- gain_db 相对人声轨（人声不动）；一般 ambience -22~-28，事件 -8~-16，BGM -24~-30。
- events.start 单位秒；type 也可直接写 "file": "<相对项目/绝对路径>"。
- 最终音轨 loudnorm 到 -14 LUFS，峰值 -1.5 dBTP，成片响度统一（短剧平台基线）。
"""
import argparse
import json
import math
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT", "/opt/autovideo"))
ASSETS = Path(os.environ.get("SFX_ASSETS", "/opt/assets/sfx"))
FFMPEG = os.environ.get("FFMPEG", (os.environ.get("FFMPEG") or "ffmpeg"))
SR = 48000

TYPES = {
    "rain":      "雨（密集+低频雨幕）",
    "wind":      "风（低频呼啸+阵风起伏）",
    "city":      "城市底噪（远处车流/嗡鸣）",
    "room":      "室内底噪（空调/空间感）",
    "street":    "街道（城市+零星脚步）",
    "footsteps": "脚步（连续行走，0.55s 一步）",
    "gunshot":   "枪声（单发，含低频冲击）",
    "door":      "开门/关门（两下闷响）",
    "whoosh":    "挥动/闪避/转场风声",
    "heartbeat": "心跳（紧张双跳）",
    "pad":       "氛围垫（低频和弦，适合悬疑/抒情）",
}

# 自动配乐关键词
KW = {
    "rain":      ["雨", "rain", "wet asphalt", "湿", "暴雨", "小雨", "细雨", "storm"],
    "wind":      ["风", "wind", "gale", "寒风", "狂风", "snow", "雪原", "飞雪"],
    "city":      ["城市", "city", "street", "街", "neon", "霓虹", "车流", "traffic", "都市", "downtown"],
    "room":      ["室内", "room", "office", "办公", "indoor", "客厅", "房间"],
    "footsteps": ["脚步", "脚步声", "走进", "走来", "跑", "冲向", "footstep", "footsteps"],
    "gunshot":   ["枪声", "枪响", "开枪", "开火", "射击", "gunshot", "fires a gun", "fire a gun"],
    # 只认明确动作；裸英文 "door" 会让每条 visual 里的 doorway/door 都配一次开关门
    "door":      ["推门", "开门", "关门", "敲门", "门被", "踹门", "砸门", "door slams", "door opens"],
    "whoosh":    ["转身", "挥", "闪避", "躲", "冲刺", "掠过", "拔刀", "whoosh"],
    "heartbeat": ["心跳", "heartbeat", "紧张", "panic"],
}



# ---------------------------------------------------------------- 合成

def _lp(x, fc):
    a = 1.0 - math.exp(-2.0 * math.pi * fc / SR)
    y = 0.0
    out = []
    for v in x:
        y += a * (v - y)
        out.append(y)
    return out


def _hp(x, fc):
    l = _lp(x, fc)
    return [a - b for a, b in zip(x, l)]


def _noise(n, seed=0):
    r = random.Random(seed)
    return [r.uniform(-1, 1) for _ in range(n)]


def _brown(n, seed=0, leak=0.995):
    r = random.Random(seed)
    y, out = 0.0, []
    for _ in range(n):
        y = y * leak + r.uniform(-1, 1) * 0.02
        out.append(y)
    return out


def _env_ad(n, attack_ms, decay_ms):
    a = max(1, int(SR * attack_ms / 1000))
    d = max(1, int(SR * decay_ms / 1000))
    out = []
    for i in range(n):
        if i < a:
            out.append(i / a)
        elif i > n - d:
            out.append(max(0.0, (n - i) / d))
        else:
            out.append(1.0)
    return out


def _norm(x, peak=0.9):
    m = max(1e-9, max(abs(v) for v in x))
    return [v * peak / m for v in x]


def _write_wav(path: Path, x):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        frames = bytearray()
        for v in x:
            s = int(max(-1.0, min(1.0, v)) * 32767)
            frames += struct.pack("<h", s)
        w.writeframes(bytes(frames))


def synth(kind: str, seconds: float = 10.0) -> list:
    n = int(SR * seconds)
    if kind == "rain":
        base = _hp(_noise(n, 11), 800)
        base = _lp(base, 9500)
        # 雨幕起伏
        mod = [0.75 + 0.25 * math.sin(2 * math.pi * 0.13 * i / SR) for i in range(n)]
        x = [b * m for b, m in zip(base, mod)]
        # 零星大雨滴
        r = random.Random(3)
        for _ in range(n // (SR // 6)):
            p = r.randrange(0, max(1, n - 2000))
            ln = r.randrange(300, 1200)
            amp = r.uniform(0.2, 0.6)
            for j in range(ln):
                x[p + j] += amp * math.exp(-j / 250.0) * r.uniform(-1, 1)
        return _norm(x, 0.55)
    if kind == "wind":
        base = _lp(_brown(n, 7), 420)
        lfo = [0.35 + 0.65 * (0.5 + 0.5 * math.sin(2 * math.pi * 0.07 * i / SR)) for i in range(n)]
        x = [b * l * 2.2 for b, l in zip(base, lfo)]
        hiss = _hp(_noise(n, 5), 1200)
        x = [a + 0.05 * b for a, b in zip(x, hiss)]
        return _norm(x, 0.5)
    if kind == "city":
        base = _lp(_brown(n, 21), 900)
        hum = [0.08 * math.sin(2 * math.pi * 55 * i / SR) for i in range(n)]
        x = [b * 1.6 + h for b, h in zip(base, hum)]
        return _norm(x, 0.45)
    if kind == "room":
        base = _lp(_noise(n, 31), 700)
        x = [b * 0.35 for b in base]
        return _norm(x, 0.35)
    if kind == "street":
        x = synth("city", seconds)
        step = synth("footsteps", seconds)
        return _norm([a + 0.35 * b for a, b in zip(x, step)], 0.5)
    if kind == "footsteps":
        x = [0.0] * n
        r = random.Random(9)
        t = 0.0
        while t < seconds - 0.4:
            p = int(t * SR)
            ln = int(0.16 * SR)
            amp = r.uniform(0.7, 1.0)
            for j in range(ln):
                e = math.exp(-j / (0.045 * SR))
                thump = math.sin(2 * math.pi * (75 + 25 * math.exp(-j / (0.02 * SR))) * j / SR)
                click = r.uniform(-1, 1) * math.exp(-j / (0.01 * SR)) * 0.5
                x[p + j] += amp * e * (0.8 * thump + 0.35 * click)
            t += 0.55
        return _norm(x, 0.8)
    if kind == "gunshot":
        dur = 1.2
        n2 = int(SR * dur)
        x = [0.0] * n2
        r = random.Random(13)
        # 爆裂
        for j in range(int(0.22 * SR)):
            e = math.exp(-j / (0.03 * SR))
            x[j] += e * (r.uniform(-1, 1) * 0.9 + 0.4 * math.sin(2 * math.pi * 90 * j / SR))
        # 尾部低频
        for j in range(int(0.5 * SR)):
            e = math.exp(-j / (0.18 * SR))
            x[j] += 0.25 * e * math.sin(2 * math.pi * 60 * j / SR)
        return _norm(x, 0.95)
    if kind == "door":
        dur = 1.6
        x = [0.0] * int(SR * dur)
        r = random.Random(17)
        for start in (0.0, 0.55):
            p = int(start * SR)
            for j in range(int(0.25 * SR)):
                e = math.exp(-j / (0.05 * SR))
                x[p + j] += e * (0.7 * math.sin(2 * math.pi * 95 * j / SR) + 0.25 * r.uniform(-1, 1))
        return _norm(x, 0.8)
    if kind == "whoosh":
        dur = 0.9
        n2 = int(SR * dur)
        base = _noise(n2, 23)
        x = []
        for i in range(n2):
            t = i / n2
            env = math.sin(math.pi * t) ** 2
            x.append(base[i] * env)
        x = _hp(_lp(x, 2500), 250)
        return _norm(x, 0.7)
    if kind == "heartbeat":
        dur = 2.0
        x = [0.0] * int(SR * dur)
        for start, amp in ((0.0, 1.0), (0.22, 0.7), (1.0, 0.95), (1.22, 0.65)):
            p = int(start * SR)
            for j in range(min(int(0.28 * SR), len(x) - p)):
                e = math.exp(-j / (0.06 * SR))
                x[p + j] += amp * e * math.sin(2 * math.pi * 52 * j / SR)
        return _norm(x, 0.85)
    if kind == "pad":
        dur = 20.0
        n2 = int(SR * dur)
        chords = [110.0, 164.81, 220.0, 329.63]
        x = []
        for i in range(n2):
            t = i / SR
            v = sum(0.25 * math.sin(2 * math.pi * f * t) for f in chords)
            v *= 0.6 + 0.4 * math.sin(2 * math.pi * 0.05 * t)
            x.append(v)
        x = _lp(x, 900)
        return _norm(x, 0.4)
    raise ValueError(f"未知音效类型: {kind}")


def ensure_assets(kinds, assets: Path, quiet=False):
    gen = assets / "generated"
    gen.mkdir(parents=True, exist_ok=True)
    out = {}
    for k in kinds:
        p = gen / f"{k}.wav"
        if not p.exists():
            secs = 20.0 if k == "pad" else (1.2 if k in ("gunshot", "door") else (2.0 if k == "heartbeat" else 10.0))
            _write_wav(p, synth(k, secs))
            if not quiet:
                print(f"[gen] {p}")
        out[k] = p
    return out


def resolve_asset(item, assets: Path, project_dir: Path = None):
    if item.get("file"):
        f = Path(item["file"])
        if not f.is_absolute() and project_dir:
            f = project_dir / f
        if not f.exists():
            raise SystemExit(f"[err] 找不到音频: {f}")
        return f
    kind = item.get("type")
    if not kind:
        raise SystemExit("[err] ambience/events 项必须含 type 或 file")
    lib = assets / "library"
    for ext in (".wav", ".mp3", ".m4a", ".flac"):
        p = lib / f"{kind}{ext}"
        if p.exists():
            return p
    return ensure_assets([kind], assets, quiet=True)[kind]


# ---------------------------------------------------------------- 混音

def ffmpeg() -> str:
    if Path(FFMPEG).exists():
        return FFMPEG
    w = shutil.which("ffmpeg")
    if w:
        return w
    raise SystemExit("[err] 找不到 ffmpeg")


def probe_duration(video: Path) -> float:
    ff = ffmpeg()
    fp = str(Path(ff).with_name("ffprobe.exe"))
    if not Path(fp).exists():
        fp = "ffprobe"
    out = subprocess.run([fp, "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", str(video)],
                         capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except ValueError:
        raise SystemExit(f"[err] 探测时长失败: {video}\n{out.stderr}")


def _db(gain_db: float) -> str:
    return f"volume={gain_db}dB"


def mix_file(target, plan=None, out_path=None, in_place=False, assets: Path = ASSETS,
             keep_bed=False, dry_run=False):
    """target: mp4 或 video.json；plan: dict/Path/None；返回输出路径"""
    target = Path(target)
    project_dir = target.parent
    if target.suffix.lower() == ".json":
        video_json = json.loads(target.read_text(encoding="utf-8-sig"))
        ep_dir = target.parent
        video = ep_dir / "out" / "final.mp4"
        project_dir = ep_dir
        if plan is None:
            p = ep_dir / "sfx.json"
            if p.exists():
                plan = p
    else:
        video = target
        video_json = None

    if not video.exists():
        raise SystemExit(f"[err] 成片不存在: {video}")

    if isinstance(plan, (str, Path)):
        plan = json.loads(Path(plan).read_text(encoding="utf-8-sig"))
    plan = plan or {}

    amb = plan.get("ambience") or []
    evs = plan.get("events") or []
    bgm = plan.get("bgm") or None
    if not amb and not evs and not bgm:
        print("[sfx] 计划为空，跳过")
        return video

    dur = probe_duration(video)
    if dry_run:
        print(f"[sfx] 视频 {video.name} · {dur:.2f}s")
        for a in amb:
            print(f"  ambience {a.get('type') or a.get('file')} {a.get('gain_db', -24)}dB")
        for e in evs:
            print(f"  event    {e.get('type') or e.get('file')} @ {e.get('start', 0):.2f}s {e.get('gain_db', -12)}dB")
        if bgm:
            print(f"  bgm      {bgm.get('file')} {bgm.get('gain_db', -26)}dB duck={bgm.get('duck', True)}")
        return video

    inputs = ["-i", str(video)]
    filters = []
    mix_labels = ["[0:a]"]  # 人声
    idx = 1
    # 各支路采样率/声道/采样格式可能不同（AAC fltp vs WAV s16、单声道 vs 立体声），
    # sidechaincompress 和 amix 都要求一致，统一成 48k/stereo/fltp。
    afmt = "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"

    # 人声轨拆侧链：环境床与 BGM 都随人声闪避，句间才干净
    amb_duck = [bool(a.get("duck", True)) for a in amb]
    bgm_duck = bool(bgm and bgm.get("duck", True))
    n_sc = sum(1 for d in amb_duck if d) + (1 if bgm_duck else 0)
    sc_i = 0
    if n_sc:
        filters.append("[0:a]asplit=2[voice0][scraw]")
        filters.append(f"[voice0]{afmt}[voice]")
        if n_sc == 1:
            filters.append(f"[scraw]{afmt}[vsc0]")
        else:
            filters.append(f"[scraw]{afmt},asplit={n_sc}" +
                           "".join(f"[vsc{j}]" for j in range(n_sc)))
        mix_labels = ["[voice]"]
    else:
        filters.append(f"[0:a]{afmt}[voice]")
        mix_labels = ["[voice]"]

    for i, a in enumerate(amb):
        f = resolve_asset(a, assets, project_dir)
        inputs += ["-stream_loop", "-1", "-i", str(f)]
        fade = float(a.get("fade_ms", 1200)) / 1000.0
        fade = min(fade, max(0.5, dur / 4))
        base = (
            f"[{idx}:a]atrim=0:{dur:.3f},asetpts=N/SR/TB,{_db(float(a.get('gain_db', -24)))},"
            f"afade=t=in:st=0:d={fade:.2f},afade=t=out:st={max(0.0, dur - fade):.2f}:d={fade:.2f},"
        )
        if amb_duck[i]:
            filters.append(base + f"{afmt}[ambraw{i}]")
            filters.append(
                f"[ambraw{i}][vsc{sc_i}]sidechaincompress=threshold=0.03:ratio=6:attack=30:release=450,"
                f"{afmt}[amb{i}]"
            )
            sc_i += 1
        else:
            filters.append(base + f"{afmt}[amb{i}]")
        mix_labels.append(f"[amb{i}]")
        idx += 1

    for i, e in enumerate(evs):
        start_s = float(e.get("start", 0))
        if start_s >= dur - 0.05:
            print(f"[sfx] 跳过越界事件 {e.get('type') or e.get('file')} @ {start_s:.2f}s")
            continue
        f = resolve_asset(e, assets, project_dir)
        inputs += ["-i", str(f)]
        start_ms = int(start_s * 1000)
        filters.append(
            f"[{idx}:a]adelay={start_ms}|{start_ms},{_db(float(e.get('gain_db', -12)))},{afmt}[ev{i}]"
        )
        mix_labels.append(f"[ev{i}]")
        idx += 1

    if bgm:
        f = resolve_asset(bgm, assets, project_dir)
        loop = ["-stream_loop", "-1"] if bgm.get("loop", True) else []
        inputs += loop + ["-i", str(f)]
        fade = float(bgm.get("fade_ms", 800)) / 1000.0
        filters.append(
            f"[{idx}:a]atrim=0:{dur:.3f},asetpts=N/SR/TB,{_db(float(bgm.get('gain_db', -26)))},"
            f"afade=t=in:st=0:d={fade:.2f},afade=t=out:st={max(0.0, dur - fade - 1):.2f}:d={fade:.2f},"
            f"{afmt}[bed]"
        )
        if bgm_duck:
            filters.append(f"[bed][vsc{sc_i}]sidechaincompress=threshold=0.02:ratio=8:attack=30:release=400,"
                           f"{afmt}[bgmd]")
            sc_i += 1
            mix_labels.append("[bgmd]")
        else:
            mix_labels.append("[bed]")
        idx += 1

    mix = "".join(mix_labels)
    # 短剧平台响度基线 -14 LUFS（参考红果漫剧实测 -13.2 LUFS）；旧 -16 偏轻
    filters.append(f"{mix}amix=inputs={len(mix_labels)}:duration=first:normalize=0,"
                   f"loudnorm=I=-14:TP=-1.5:LRA=11,alimiter=limit=0.95,{afmt}[aout]")

    if out_path is None:
        out_path = video if in_place else video.with_name(video.stem + "-sfx.mp4")
    out_path = Path(out_path)
    tmp = out_path.with_name(out_path.stem + ".tmp" + out_path.suffix)

    cmd = [ffmpeg(), "-y", "-v", "error", *inputs,
           "-filter_complex", ";".join(filters),
           "-map", "0:v", "-map", "[aout]",
           "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
           "-movflags", "+faststart", "-shortest", str(tmp)]
    print("[sfx] ffmpeg 混音中 …")
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        if tmp.exists():
            tmp.unlink()
        raise SystemExit(f"[err] ffmpeg 失败:\n{r.stderr[-2000:]}")
    os.replace(tmp, out_path)
    print(f"[sfx] 完成: {out_path}")
    return out_path


# ---------------------------------------------------------------- 自动计划

def _match(text: str, keys):
    t = (text or "").lower()
    return any(k.lower() in t for k in keys)


def build_auto_plan(video_json_path: Path):
    video_json_path = Path(video_json_path)
    ep = video_json_path.parent
    cfg = json.loads(video_json_path.read_text(encoding="utf-8-sig"))
    scenes = cfg.get("scenes") or []
    cues = []
    cp = ep / "out" / "cues.json"
    if cp.exists():
        cues = json.loads(cp.read_text(encoding="utf-8-sig"))
    # 优先用 props.json 的实际音频起点（retime/overlap 后的唯一真值）
    starts_ms = None
    pp = ep / "out" / "props.json"
    if pp.exists():
        try:
            pr = json.loads(pp.read_text(encoding="utf-8-sig"))
            fps = float(pr.get("fps", 30))
            starts_ms = [int(s.get("audioStartFrame") or 0) / fps * 1000.0
                         for s in (pr.get("scenes") or [])]
        except Exception:
            starts_ms = None

    # 系列/地点信息
    env_text = ""
    series_kind = ""
    for p in (ep / "series.json", ep.parent / "series.json"):
        if p.exists():
            try:
                s = json.loads(p.read_text(encoding="utf-8-sig"))
                env_text = " ".join(str(v.get("env", "")) for v in (s.get("locations") or {}).values())
                series_kind = str(s.get("kind") or "")
            except Exception:
                pass
            break
    all_visual = " ".join((sc.get("visual") or "") for sc in scenes)
    combined = f"{env_text} {all_visual} {cfg.get('title','')}"

    amb = []
    # 声音床压到 -32~-36dB 并对人声侧链闪避（红果短剧对白干净，句间不能是持续噪声底）
    if _match(combined, KW["rain"]):
        amb.append({"type": "rain", "gain_db": -28, "fade_ms": 1500, "duck": True})
    if _match(combined, KW["wind"]):
        amb.append({"type": "wind", "gain_db": -33, "fade_ms": 2000, "duck": True})
    if _match(combined, KW["city"]) and len(amb) < 2:
        amb.append({"type": "city", "gain_db": -34, "fade_ms": 1200, "duck": True})
    if not amb and _match(combined, KW["room"]):
        amb.append({"type": "room", "gain_db": -36, "fade_ms": 800, "duck": True})
    amb = amb[:2]

    events = []
    seen = 0
    for i, sc in enumerate(scenes):
        # 只用台词判事件；visual/i2v_prompt 是给画图模型看的英文场景描述，
        # 拿它匹配关键词会在每个切点都误加 door/footsteps 音效。
        text = " ".join(str(sc.get(k, "")) for k in ("narration", "text"))
        start = None
        if starts_ms is not None:
            if i < len(starts_ms):
                start = starts_ms[i] / 1000.0
        elif i < len(cues):
            start = float(cues[i].get("start", 0)) / 1000.0
        if start is None:
            continue
        if _match(text, KW["gunshot"]):
            events.append({"type": "gunshot", "start": round(start, 2), "gain_db": -8})
        elif _match(text, KW["door"]):
            events.append({"type": "door", "start": round(start, 2), "gain_db": -12})
        elif _match(text, KW["footsteps"]):
            events.append({"type": "footsteps", "start": round(start, 2), "gain_db": -16})
        elif _match(text, KW["whoosh"]):
            events.append({"type": "whoosh", "start": round(start, 2), "gain_db": -14})
        elif _match(text, KW["heartbeat"]):
            events.append({"type": "heartbeat", "start": round(start, 2), "gain_db": -14})
        seen += 1
        if len(events) >= 10:
            break

    plan = {"ambience": amb, "events": events}
    # 有成品就按时长裁掉越界事件（cues 可能来自更长的一版）
    v = ep / "out" / "final.mp4"
    if v.exists():
        try:
            d = probe_duration(v)
            plan["events"] = [e for e in events if float(e.get("start", 0)) < d - 0.2]
        except SystemExit:
            pass
    # 悬疑/紧张题材、以及所有短剧：给一条低音量氛围垫（人声侧链闪避）
    if series_kind == "shortdrama" or _match(combined, ["悬疑", "惊悚", "紧张", "恐怖", "night", "雨夜"]):
        plan["bgm"] = {"file": str(assets_default() / "generated" / "pad.wav"),
                       "gain_db": -31, "duck": True, "loop": True, "fade_ms": 1500}
    return plan


def assets_default() -> Path:
    return ASSETS


# ---------------------------------------------------------------- CLI

def main():
    ap = argparse.ArgumentParser(description="环境音/拟音/BGM 混音")
    ap.add_argument("target", nargs="?", help="final.mp4 或 video.json")
    ap.add_argument("--plan", help="sfx.json 路径")
    ap.add_argument("--out", help="输出文件")
    ap.add_argument("--in-place", action="store_true", help="原地替换（流水线用）")
    ap.add_argument("--auto", action="store_true", help="没有计划时按台词/场景自动生成")
    ap.add_argument("--dry-run", action="store_true", help="只打印计划")
    ap.add_argument("--gen", action="store_true", help="生成程序化音效库")
    ap.add_argument("--list", action="store_true", help="列出可用音效类型")
    ap.add_argument("--assets", default=str(ASSETS), help="音效库目录")
    args = ap.parse_args()

    assets = Path(args.assets)
    if args.list:
        for k, d in TYPES.items():
            print(f"  {k:<10} {d}")
        return
    if args.gen:
        ensure_assets(list(TYPES.keys()), assets)
        print(f"[ok] 已生成到 {assets / 'generated'}")
        return
    if not args.target:
        ap.print_help()
        return

    target = Path(args.target)
    plan = args.plan
    if target.suffix.lower() == ".json":
        ep = target.parent
        plan_path = Path(plan) if plan else ep / "sfx.json"
        if not plan_path.exists() and args.auto:
            built = build_auto_plan(target)
            plan_path.parent.mkdir(parents=True, exist_ok=True)
            plan_path.write_text(json.dumps(built, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"[auto] 已生成 {plan_path}")
            kinds = [a.get("type") for a in built.get("ambience", [])]
            kinds += [e.get("type") for e in built.get("events", [])]
            if built.get("bgm"):
                kinds.append("pad")
            kinds = [k for k in kinds if k]
            if kinds:
                ensure_assets(sorted(set(kinds)), assets, quiet=True)
        if not plan_path.exists():
            print(f"[sfx] 没有 {plan_path.name}，跳过")
            return
        mix_file(target, plan_path, args.out, args.in_place, assets, dry_run=args.dry_run)
    else:
        mix_file(target, plan, args.out, args.in_place, assets, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
