#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""用 faster-whisper 拿到词级时间戳，供 tts_block.py 切句。

必须在装了 faster-whisper 的 venv 里跑（见 make_video.py 的 AWSPY）：
  <AWSPY> tools\\asr_words.py <wav目录> <out.json>
输出: { "block-01": [{"w": "灾变", "s": 0.12, "e": 0.51}, ...], ... }
"""
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

MODEL = "small"


def main():
    src = Path(sys.argv[1])
    out = Path(sys.argv[2])
    wavs = sorted(src.glob("*.wav")) if src.is_dir() else [src]

    from faster_whisper import WhisperModel
    model = WhisperModel(MODEL, device="cpu", compute_type="int8")

    res = {}
    for w in wavs:
        segs, _ = model.transcribe(
            str(w), language="zh", vad_filter=False,
            word_timestamps=True, beam_size=1,
        )
        words = [{"w": x.word, "s": round(x.start, 3), "e": round(x.end, 3)}
                 for s in segs for x in (s.words or [])]
        res[w.stem] = words
        span = f"{words[0]['s']:.2f}~{words[-1]['e']:.2f}s" if words else "无词"
        print(f"[asr] {w.name} {len(words)} 词 {span}")

    out.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    print(f"[asr] 写出 {out}")


if __name__ == "__main__":
    main()
