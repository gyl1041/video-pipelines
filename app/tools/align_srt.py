#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
用本地 faster-whisper 做字幕强制对齐：
  逐幕音频 -> 逐词时间戳 -> 把切分后的每条字幕落到对应词边界
用法: <skill venv python> tools\align_srt.py <项目目录> [每条最大字数] [gap_ms] [幕数上限]
      py tools\align_srt.py projects\novel\changye\ep01

时间轴只有两个来源，优先级从高到低：
  ① out/props.json 里每一幕的 audioStartFrame（Remotion 实际用的音频起点）—— 唯一真源
  ② 旧模式兜底：按 dur+gap 累积（gap_ms 为 None 时直接用 cues.json 的 TTS 时间轴）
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
    spec = importlib.util.spec_from_file_location("mv", Path(r"E:\AI\engines\autovideo\tools\make_video.py"))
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

    # 视频时间轴：优先读 props.json 的 audioStartFrame —— 那是 Remotion 真正把音频
    # 放上去的位置。旧版在这里用 dur+gap 自己推算，一旦走短剧 J-cut 模式
    # （画面每幕只前进 dur、音频提前 overlap 进入），字幕就会每幕晚 gap+overlap，
    # 第 6 幕偏 1.4s、17 幕偏 4s 以上，末尾几句直接落到成片外面，
    # 表现就是「语音和画面没问题，但字幕对不上、有的台词像没读」。
    starts, fps, total_ms = None, 30.0, 0.0
    props = ep_dir / "out" / "props.json"
    if props.exists():
        try:
            pj = json.loads(props.read_text(encoding="utf-8-sig"))
            fps = float(pj.get("fps") or 30)
            psc = pj.get("scenes") or []
            starts = [int(s.get("audioStartFrame") or 0) / fps * 1000.0 for s in psc]
            total_ms = sum(int(s.get("durationInFrames") or 0) for s in psc) / fps * 1000.0
            print(f"[align] 时间轴取自 props.json（{len(starts)} 幕，{fps:g}fps，"
                  f"跨切点 {pj.get('overlapFrames', 0)/fps*1000:.0f}ms）")
        except Exception as e:
            print(f"[align] props.json 读取失败（{e}），退回 dur+gap 推算")
            starts, total_ms = None, 0.0

    from faster_whisper import WhisperModel
    model = WhisperModel(MODEL, device="cpu", compute_type="int8")

    split_cue = load_chunks()
    rows, idx, vstart = [], 1, 0
    for n, c in enumerate(cues):
        wav = ep_dir / "out" / "audio" / f"cue-{c['i']:02d}.wav"
        chunks = split_cue(c["text"], max_chars)
        cue_dur = c["dur"] / 1000.0
        if starts is not None and n < len(starts):
            base = starts[n]
        elif gap_ms is not None:
            base = vstart
            vstart += c["dur"] + gap_ms
        else:
            base = c["start"]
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
            a, b = base + t0 * 1000, base + t1 * 1000
            # 别让最后一条越过片尾：超出部分观众根本看不到，等于「这句没读」
            if total_ms and a > total_ms - 120:
                a = max(0.0, total_ms - 320)
            if total_ms and b > total_ms - 60:
                b = max(a + 300, total_ms - 60)
            rows.append(f"{idx}\n{ts(a)} --> {ts(b)}\n{ch}")
            idx += 1
            prev_end = t1
        print(f"[align] {c['i']:02d} 语音 {s0:.2f}~{s1:.2f}s / {len(chunks)} 条")

    out = ep_dir / "out" / "subtitle.srt"
    out.write_text("\n\n".join(rows) + "\n", encoding="utf-8-sig")
    print(f"[align] 写出 {out}（{idx-1} 条）")


if __name__ == "__main__":
    main()
