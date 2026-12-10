#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
用本地 faster-whisper 做字幕强制对齐：
  逐幕音频 -> 逐词时间戳 -> 把切分后的每条字幕落到对应词边界
用法: <skill venv python> tools\align_srt.py <项目目录> [每条最大字数] [gap_ms] [幕数上限]
      py tools\align_srt.py projects\novel\changye\ep01
      给了 gap_ms 就按 dur+gap 累积换算到视频时间轴（与 make_video 渲染一致）
      幕数上限用于 --limit 试渲染：只看 cues.json 的前 N 幕，避免字幕超出成片
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

MODEL = "small"


def ts(ms):
    h, rem = divmod(int(ms), 3600000)
    m, rem = divmod(rem, 60000)
    s, ms2 = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms2:03d}"


def load_chunks():
    import importlib.util
    spec = importlib.util.spec_from_file_location("mv", Path(__file__).resolve().parent / "make_video.py")
    mv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mv)
    return mv.split_cue


def char_map(words):
    """ASR 词序列 -> 字符区间轴 [(char_from, char_to, start, end)]。"""
    m, pos = [], 0
    for w in words:
        txt = (w.word or "").strip()
        n = len(txt) or 1
        m.append((pos, pos + n, w.start, w.end))
        pos += n
    return m, pos


def time_at(cmap, total, frac, use_end=False):
    """按字符比例 frac (0~1) 落到对应词的时间点。"""
    if not cmap or total <= 0:
        return None
    target = frac * total
    for a, b, s, e in cmap:
        if target < b:
            return e if use_end else s
    return cmap[-1][3] if use_end else cmap[-1][2]


def main():
    ep_dir = Path(sys.argv[1]).resolve()
    max_chars = int(sys.argv[2]) if len(sys.argv) > 2 else 16
    gap_ms = int(sys.argv[3]) if len(sys.argv) > 3 else None
    limit = int(sys.argv[4]) if len(sys.argv) > 4 else 0
    cues = json.loads((ep_dir / "out" / "cues.json").read_text(encoding="utf-8"))
    if limit > 0:
        cues = cues[:limit]

    from faster_whisper import WhisperModel
    model = WhisperModel(MODEL, device="cpu", compute_type="int8")

    split_cue = load_chunks()
    rows, idx, vstart = [], 1, 0
    for c in cues:
        wav = ep_dir / "out" / "audio" / f"cue-{c['i']:02d}.wav"
        chunks = split_cue(c["text"], max_chars)
        cue_dur = c["dur"] / 1000.0
        # gap_ms 给了就换到视频时间轴（与 make_video 渲染的 dur+gap 对齐），否则沿用 TTS 时间轴
        base = vstart if gap_ms is not None else c["start"]
        if gap_ms is not None:
            vstart += c["dur"] + gap_ms
        s0, s1, words = 0.0, cue_dur, []
        if wav.exists():
            try:
                segs, _ = model.transcribe(str(wav), language="zh", vad_filter=True,
                                           word_timestamps=True, beam_size=1)
                words = [w for s in segs for w in (s.words or [])]
                if words:
                    s0 = max(0.0, words[0].start - 0.08)
                    s1 = min(cue_dur, words[-1].end + 0.12)
            except Exception as e:
                print(f"[align] {c['i']:02d} ASR 失败 {e}")
        cmap, nchar = char_map(words) if words else ([], 0)
        total = sum(len(x) for x in chunks) or 1
        span = max(0.4, s1 - s0)
        # 先算出每条字幕的边界时间（优先词边界），再首尾相接，避免相邻两条重叠
        bounds, acc = [s0], 0
        for ch in chunks[:-1]:
            acc += len(ch)
            f = acc / total
            t = time_at(cmap, nchar, f)
            bounds.append(max(s0, t if t is not None else s0 + span * f))
        bounds.append(s1)
        prev_end = s0
        for k, ch in enumerate(chunks):
            t0 = min(max(bounds[k], prev_end), cue_dur)
            t1 = min(max(bounds[k + 1], t0), cue_dur)
            if t1 - t0 < 0.3:
                t1 = min(cue_dur, t0 + 0.3)
            rows.append(f"{idx}\n{ts(base + t0*1000)} --> {ts(base + t1*1000)}\n{ch}")
            idx += 1
            prev_end = t1
        print(f"[align] {c['i']:02d} 语音 {s0:.2f}~{s1:.2f}s / {len(chunks)} 条")

    out = ep_dir / "out" / "subtitle.srt"
    out.write_text("\n\n".join(rows) + "\n", encoding="utf-8-sig")
    print(f"[align] 写出 {out}（{idx-1} 条）")


if __name__ == "__main__":
    main()
