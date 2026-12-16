# -*- coding: utf-8 -*-
"""Runs inside IndexTTS venv. Reads payload JSON, loads IndexTTS2 once, synthesizes items."""
import json
import os
import sys
import time

os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
os.environ.setdefault("MODELSCOPE_CACHE", os.path.join(os.path.dirname(os.path.abspath(__file__)), ".ms_cache"))

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("INDEXTTS_ROOT") or "E:/AI/engines/IndexTTS"
for p in (ROOT, HERE):
    if p not in sys.path:
        sys.path.insert(0, p)

import warnings
warnings.filterwarnings("ignore")


def main():
    payload = json.loads(open(sys.argv[1], encoding="utf-8").read())
    model_dir = payload.get("model_dir") or os.path.join(ROOT, "checkpoints")
    sys.path.insert(0, ROOT)
    from indextts.infer_v2 import IndexTTS2
    t0 = time.time()
    tts = IndexTTS2(cfg_path=os.path.join(model_dir, "config.yaml"), model_dir=model_dir,
                    use_fp16=bool(payload.get("fp16", True)), use_qwen_emo=True)
    print(f"[worker] model loaded in {time.time()-t0:.1f}s", flush=True)
    items = payload.get("items") or [{
        "out": payload.get("out"), "text": payload.get("text"),
        "emo_text": payload.get("emo_text"), "emo_vector": payload.get("emo_vector"),
        "emo_alpha": payload.get("emo_alpha", 1.0),
    }]
    ref = payload["ref"]
    for it in items:
        out = it["out"]
        os.makedirs(os.path.dirname(out), exist_ok=True)
        kw = {"emo_alpha": float(it.get("emo_alpha") or 1.0)}
        if it.get("emo_text"):
            kw.update({"use_emo_text": True, "emo_text": it["emo_text"]})
        else:
            kw.update({"emo_vector": it.get("emo_vector"), "use_emo_text": False})
        t1 = time.time()
        print(f"[worker] synth {os.path.basename(out)} len={len(it.get('text') or '')} emo={it.get('emo_text') or it.get('emo_vector')}", flush=True)
        tts.infer(ref, it["text"], out, **kw)
        print(f"[worker] done {os.path.basename(out)} in {time.time()-t1:.1f}s", flush=True)


if __name__ == "__main__":
    main()
