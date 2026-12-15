#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""小说推文配音：按角色分段整体合成 + ASR 词级对齐 -> 精确切镜 + 精确字幕。

和 tts_multi.py 的区别（为什么重写）：
  tts_multi  一句一次 TTS：语气每句重新起头，句间固定 260ms 空档 -> 念稿感
             字幕时间按字数比例硬分 -> 和真实语音错位，逐幕累积
  tts_block  同一角色连续的几句合成一整段：语气连贯，停顿自然
             ASR 拿到词级时间戳，反推每句的真实起止 -> 切镜/字幕都跟语音走

产物:
  out/audio/cue-XX.wav     逐镜音频（切点落在帧边界，保证零漂移）
  out/cues.json            逐镜文本 + dur + frames
  out/subtitle.srt         精确字幕
  video.json               gap_ms=0 / min_frames=0，交给 make_video --no-tts --use-srt

用法:
  py tools\\tts_block.py projects\\novel\\qinzongzui\\ep01v2\\shots.json
"""
import argparse
import json
import os
import re
import subprocess
import sys
import wave
from pathlib import Path

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, os.environ.get("WHITEBOARD_ROOT", "/opt/whiteboard"))
sys.stdout.reconfigure(encoding="utf-8")
import make_whiteboard as wb  # noqa: E402

FPS = 30
MAX_BLOCK_CHARS = 160      # 单段太长 TTS 容易不稳，超了就断开
BLOCK_GAP_MS = 140         # 换角色时的停顿（纯静帧，不影响字幕）
MAX_CHARS = 16             # 单行字幕字数

PUNCT = "，。！？；：、,.!?;:…—~～()（）“”\"' \n\t　"


def split_cue(text: str, max_chars: int):
    """把一句话切成多条单行字幕（标点优先，兜底硬切）。与 make_video 保持一致。"""
    pieces = [x for x in re.split(r"(?<=[，。！？；：、,.!?;:])", text.strip()) if x]
    chunks, cur = [], ""
    for x in pieces:
        while len(x) > max_chars:
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(x[:max_chars])
            x = x[max_chars:]
        if len(cur) + len(x) <= max_chars:
            cur += x
        else:
            if cur:
                chunks.append(cur)
            cur = x
    if cur:
        chunks.append(cur)
    fixed = []
    for c in chunks:
        if fixed and c and c[0] in "，。！？；：、,.!?;:":
            fixed[-1] += c[0]
            c = c[1:]
        if c:
            fixed.append(c)
    return fixed or [text]


def spoken_index(text: str):
    """返回 (原文下标 -> 第几个可发音字符)，标点不计入。"""
    out, n = [], 0
    for ch in text:
        if ch in PUNCT:
            out.append(None)
        else:
            out.append(n)
            n += 1
    return out, n


class CharTimeline:
    """把「第几个字」映射到时间点（基于 ASR 词级时间戳）。"""

    def __init__(self, words, offset=0.0):
        self.spans = []   # (from_char, to_char, start, end)
        pos = 0
        for w in words:
            txt = "".join(c for c in (w.get("w") or "") if c not in PUNCT)
            n = len(txt)
            if n == 0:
                continue
            self.spans.append((pos, pos + n, w["s"] - offset, w["e"] - offset))
            pos += n
        self.total = pos

    def at(self, char_idx, use_end=False):
        """char_idx: 第几个字（可含小数）。返回时间秒。"""
        if not self.spans:
            return None
        char_idx = max(0.0, float(char_idx))
        for a, b, s, e in self.spans:
            if char_idx < b:
                # 落在词内，按词内比例插值，比直接取词首更顺
                f = (char_idx - a) / max(1, b - a)
                return s + (e - s) * f if use_end else s + (e - s) * f
        return self.spans[-1][3] if use_end else self.spans[-1][2]

    def start_of(self, char_idx):
        if not self.spans:
            return None
        for a, b, s, e in self.spans:
            if char_idx < b:
                return s
        return self.spans[-1][2]

    def end_of(self, char_idx):
        if not self.spans:
            return None
        for a, b, s, e in self.spans:
            if char_idx < b:
                return e
        return self.spans[-1][3]


def read_wav(path: Path):
    with wave.open(str(path)) as w:
        p = w.getparams()
        data = w.readframes(w.getnframes())
    return p, data


def write_wav(path: Path, p, data: bytes):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(p.nchannels)
        w.setsampwidth(p.sampwidth)
        w.setframerate(p.framerate)
        w.writeframes(data)


def tts_block_audio(cfg, text, speed, out_path: Path, attempts=3):
    """整段合成，返回时长（秒）。语速异常时重试。"""
    best = None
    for k in range(attempts):
        data = wb.tts_line(cfg, text, speed)
        out_path.write_bytes(data)
        with wave.open(str(out_path)) as w:
            dur = w.getnframes() / w.getframerate()
        rate = len(text) / max(0.2, dur)
        if 1.5 <= rate <= 7.5:
            return dur
        print(f"[tts] 语速异常 {rate:.1f} 字/秒，重试 {k+1}")
        if cfg.get("engine") not in ("edge", "indextts"):
            wb.http_json(wb.TTS_HOST + "/set_model",
                         {"gpt_model_path": cfg["gpt"], "sovits_model_path": cfg["sovits"]})
        best = dur
    return best


def build_blocks(shots):
    """把同一角色连续、且总字数不超限的镜头并成一段。"""
    blocks, cur = [], []
    for i, s in enumerate(shots):
        spk = s.get("speaker", "旁白")
        if cur and (cur[0]["_spk"] != spk or
                    sum(len(x["text"]) for x in cur) + len(s["text"]) > MAX_BLOCK_CHARS):
            blocks.append(cur)
            cur = []
        s = dict(s)
        s["_idx"] = i
        s["_spk"] = spk
        cur.append(s)
    if cur:
        blocks.append(cur)
    return blocks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("shots")
    ap.add_argument("--block-gap", type=int, default=BLOCK_GAP_MS)
    ap.add_argument("--max-chars", type=int, default=MAX_CHARS)
    ap.add_argument("--keep-tts", action="store_true")
    ap.add_argument("--reuse", action="store_true",
                    help="复用 out/blocks 里已有的整段音频和 asr.json（只调切句/字幕逻辑时用）")
    args = ap.parse_args()

    shots_p = Path(args.shots).resolve()
    ep_dir = shots_p.parent
    data = json.loads(shots_p.read_text(encoding="utf-8-sig"))
    series_p = ep_dir.parent / "series.json"
    series = json.loads(series_p.read_text(encoding="utf-8-sig")) if series_p.exists() else {}
    narrator = series.get("narrator_voice", "jingjing")
    chars = series.get("characters", {})
    base_speed = series.get("voice_params", {}).get("speed", 1.0)

    shots = data["shots"]
    for s in shots:
        sp = s.get("speaker", "旁白")
        s["_voice"] = chars.get(sp, {}).get("voice", narrator)
        s["_speed"] = chars.get(sp, {}).get("speed", base_speed)
        if not s.get("text"):
            raise SystemExit(f"[err] shot 缺 text: {s}")

    out_audio = ep_dir / "out" / "audio"
    blk_dir = ep_dir / "out" / "blocks"
    reuse_ok = (args.reuse and blk_dir.exists() and any(blk_dir.glob("*.wav")))
    for d in (out_audio, blk_dir):
        if d.exists() and not (reuse_ok and d == blk_dir):
            for f in d.glob("*.wav"):
                f.unlink()
        d.mkdir(parents=True, exist_ok=True)

    blocks = build_blocks(shots)
    print(f"[tts] {len(shots)} 镜 -> {len(blocks)} 段（同角色连续台词整段合成）")

    # ---- 1) 整段合成 ----
    engines = set()
    if not reuse_ok:
        for s in shots:
            v = str(s["_voice"])
            engines.add(v.split(":")[0] if ":" in v else wb.load_voice(v).get("engine", "gsv"))

    pid_i = started_i = pid_g = started_g = None
    if "indextts" in engines:
        pid_i, started_i = wb.ensure_indextts()
    if any(e not in ("edge", "indextts") for e in engines):
        pid_g, started_g = wb.ensure_tts(needs_gsv=True)

    try:
        for bi, blk in enumerate(blocks, 1):
            if reuse_ok:
                p = blk_dir / f"block-{bi:02d}.wav"
                if not p.exists():
                    raise SystemExit(f"[err] --reuse 但缺少 {p}，去掉 --reuse 重新合成")
                blk[0]["_block"] = p
                for x in blk:
                    x["_block_i"] = bi
                print(f"[tts] 段{bi:02d} 复用 {p.name}")
                continue
            voice = blk[0]["_voice"]
            cfg = wb.load_voice(voice)
            if cfg.get("engine") not in ("edge", "indextts"):
                wb.http_json(wb.TTS_HOST + "/set_model",
                             {"gpt_model_path": cfg["gpt"], "sovits_model_path": cfg["sovits"]})
            text = "".join(x["text"] for x in blk)
            p = blk_dir / f"block-{bi:02d}.wav"
            dur = tts_block_audio(cfg, text, blk[0].get("_speed", base_speed), p)
            print(f"[tts] 段{bi:02d} {voice} {len(blk)}镜 {len(text)}字 {dur:.2f}s")
            blk[0]["_block"] = p
            for x in blk:
                x["_block_i"] = bi
    finally:
        if started_i and not args.keep_tts and pid_i:
            wb.kill_tree(pid_i)
        if started_g and not args.keep_tts and pid_g:
            wb.kill_tree(pid_g)

    # ---- 2) ASR 词级时间戳 ----
    asr_json = ep_dir / "out" / "asr.json"
    # ASR Python：Linux 用 ASR_PY 指定；Windows 兼容旧的 skill venv 路径
    _asr = os.environ.get("ASR_PY")
    _up = os.environ.get("USERPROFILE")
    AWSPY = Path(_asr) if _asr else (
        Path(_up) / ".openclaw/workspace/skills/skill-video-subtitles"
        "/.venv/Scripts/python.exe" if _up else None)
    if not AWSPY or not AWSPY.exists():
        raise SystemExit(f"[err] 找不到 ASR/whisper 环境: {AWSPY or '(未配置)'}；"
                         "请设置 ASR_PY=/path/to/python（需能 import whisper 或 faster_whisper）")
    if reuse_ok and asr_json.exists():
        print("[asr] --reuse 复用已有词级时间戳")
    else:
        print("[asr] 词级对齐中 ...")
        subprocess.run([str(AWSPY), str(ROOT / "tools" / "asr_words.py"), str(blk_dir), str(asr_json)],
                       check=True)
    asr = json.loads(asr_json.read_text(encoding="utf-8"))

    # ---- 3) 按词级时间戳切镜，切点吸附到帧边界 ----
    fps = FPS
    cues, scenes, srt_rows = [], [], []
    srt_idx = 1
    abs_frame = 0

    for bi, blk in enumerate(blocks, 1):
        p = blk[0]["_block"]
        params, pcm = read_wav(p)
        sr = params.framerate
        byte_per = params.nchannels * params.sampwidth
        total_dur = len(pcm) / byte_per / sr

        words = asr.get(f"block-{bi:02d}", [])
        # 掐掉段首段尾的空白（保留少量余韵），节奏更紧
        if words:
            trim_s = max(0.0, words[0]["s"] - 0.06)
            trim_e = min(total_dur, words[-1]["e"] + 0.18)
        else:
            trim_s, trim_e = 0.0, total_dur
        a_byte = int(round(trim_s * sr)) * byte_per
        b_byte = int(round(trim_e * sr)) * byte_per
        pcm = pcm[a_byte:b_byte]
        total_dur = len(pcm) / byte_per / sr

        # 段内文本与镜头字符区间（只数可发音字）
        cum, acc = {}, 0
        for x in blk:
            _, n = spoken_index(x["text"])
            cum[x["_idx"]] = (acc, acc + n)
            acc += n

        tl = CharTimeline(words, offset=trim_s) if words else None

        # 镜头间切点：前一句词尾与后一句词首的中点
        cuts = [0.0]
        for k in range(1, len(blk)):
            prev_i = blk[k - 1]["_idx"]
            nxt_i = blk[k]["_idx"]
            end_c = cum[prev_i][1]
            start_c = cum[nxt_i][0]
            if tl and tl.spans:
                e = tl.end_of(max(0, end_c - 1)) or 0.0
                s2 = tl.start_of(start_c) or total_dur
                mid = (e + s2) / 2 if s2 > e else e + 0.05
            else:
                mid = total_dur * end_c / max(1, acc)
            cuts.append(min(max(mid, cuts[-1] + 0.2), total_dur - 0.2))
        cuts.append(total_dur)

        # 吸附到帧边界：每镜帧数取整，切点按帧数反算，保证音频和画面严格同长
        frame_bounds = [0]
        for k in range(1, len(cuts) - 1):
            frame_bounds.append(max(frame_bounds[-1] + 1, int(round(cuts[k] * fps))))
        block_frames = max(frame_bounds[-1] + 1, int(round(total_dur * fps)))
        frame_bounds.append(block_frames)

        # 字幕时间轴的基准：必须是「本段起点」，不能用逐镜推进的 abs_frame，
        # 否则段内第 2 个镜头起会把段内偏移和已走过的时间叠加两次。
        block_start_frame = abs_frame

        for k, x in enumerate(blk):
            f0, f1 = frame_bounds[k], frame_bounds[k + 1]
            sa = int(round(f0 / fps * sr)) * byte_per
            sb = int(round(f1 / fps * sr)) * byte_per
            if k == len(blk) - 1:
                sb = len(pcm)
            seg = pcm[sa:sb]
            if not seg:
                seg = b"\x00" * max(byte_per, int(round((f1 - f0) / fps * sr)) * byte_per)
            cue_no = x["_idx"] + 1
            write_wav(out_audio / f"cue-{cue_no:02d}.wav", params, seg)

            frames = f1 - f0
            start_ms = int(round(abs_frame / fps * 1000))
            cues.append({
                "i": cue_no, "text": x["text"], "speaker": x.get("speaker", "旁白"),
                "start": start_ms, "end": int(round((abs_frame + frames) / fps * 1000)),
                "dur": int(round(frames / fps * 1000)), "frames": frames,
            })

            # 字幕：本镜内按标点切行，时间取自同一套词级时间轴（段内时间 + 段起点）
            chunks = split_cue(x["text"], args.max_chars)
            c0, c1 = cum[x["_idx"]]
            offs, nchar = spoken_index(x["text"])
            pos = 0
            for ch in chunks:
                ch_n = sum(1 for c in ch if c not in PUNCT)
                if tl and tl.spans:
                    t0 = tl.at(c0 + pos) if pos > 0 else 0.0
                    t1 = tl.at(c0 + pos + ch_n, use_end=True) if (pos + ch_n) < (c1 - c0) else total_dur
                    t0 = min(max(t0 or 0.0, 0.0), total_dur)
                    t1 = min(max(t1 or total_dur, t0 + 0.2), total_dur)
                else:
                    t0 = f0 / fps
                    t1 = f1 / fps
                g0 = block_start_frame / fps + max(t0, f0 / fps)
                g1 = block_start_frame / fps + min(max(t1, t0 + 0.2), f1 / fps)
                srt_rows.append(
                    f"{srt_idx}\n{wb.ts(g0*1000)} --> {wb.ts(g1*1000)}\n{ch}")
                srt_idx += 1
                pos += ch_n

            scenes.append({
                "type": "shot",
                "narration": x["text"],
                "src": x.get("src") or f"images/{ep_dir.parent.name}-ep{data.get('episode',1):02d}v2/shot-{cue_no:02d}.png",
                "visual": x.get("visual", ""),
                "speaker": x.get("speaker", "旁白"),
                "camera": x.get("camera", "zoomIn"),
                "elements": x.get("elements", []),
                "on_screen": x.get("on_screen"),
                "seed": chars.get(x.get("on_screen") or x.get("speaker", ""), {}).get("seed"),
                "lora": chars.get(x.get("on_screen") or x.get("speaker", ""), {}).get("lora"),
            })
            abs_frame += frames

        # 换角色留一个小停顿（纯静帧）
        gap_frames = int(round(args.block_gap / 1000 * fps))
        if bi < len(blocks) and gap_frames > 0:
            cues[-1]["frames"] += gap_frames
            cues[-1]["dur"] = int(round(cues[-1]["frames"] / fps * 1000))
            cues[-1]["end"] = int(round((abs_frame + gap_frames) / fps * 1000))
            scenes[-1]["durationInFrames"] = cues[-1]["frames"]
            abs_frame += gap_frames

    # ---- 4) 落盘 ----
    out = ep_dir / "out"
    (out / "cues.json").write_text(json.dumps(cues, ensure_ascii=False, indent=1), encoding="utf-8")

    srt_p = out / "subtitle.srt"
    srt_p.write_text("\n\n".join(srt_rows) + "\n", encoding="utf-8-sig")

    proj = f"{ep_dir.parent.name}-ep{data.get('episode', 1):02d}v2"
    video = {
        "title": series.get("series", ep_dir.parent.name),
        "pipeline": "novel",
        "voice": narrator,
        "fps": fps,
        "gap_ms": 0,
        "min_frames": 0,
        "subtitle": {"font_size": 18, "margin_v": 42, "box": True,
                     "max_chars": args.max_chars},
        "scenes": scenes,
    }
    # 出图参数（分辨率 / hires fix）跟着系列走，sd_gen 直接读顶层字段
    video.update(series.get("render", {}))
    (ep_dir / "video.json").write_text(json.dumps(video, ensure_ascii=False, indent=2), encoding="utf-8")

    total_s = abs_frame / fps
    print(f"[ok] {len(cues)} 镜 {len(srt_rows)} 条字幕 总长 {total_s:.1f}s")
    print(f"[ok] 图像将输出到 public/images/{proj}/")


if __name__ == "__main__":
    main()
