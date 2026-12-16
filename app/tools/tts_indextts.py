#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""tts_indextts.py — IndexTTS-2.5 情绪配音（走本机已有的 E:\\IndexTTS HTTP 服务 :16861）

复用既有能力（不再另装一套）：
  - 服务：E:\\IndexTTS\\server.py  （IndexTTS-2.5，use_bf16，端口 16861）
  - 接口：GET /health · POST /tts {"ref_wav","text","lang","duration_factor","emo_alpha","emo_vector"}
  - 由 make_whiteboard.ensure_indextts() 同款逻辑拉起 / 复用

情绪：8 维向量 [happy, angry, sad, afraid, disgusted, melancholic, surprised, calm]
      支持 emotion 标签（中英文）/ emo_text（从中文描述里匹配情绪词 → 向量）/ laugh 笑声
后处理：80ms 淡出 + 150ms 静音尾（48k mono），杜绝"突然切断"

CLI:
  python tts_indextts.py --ref refs/voice/qinyu.wav --text "三哥，我心脏不好，熬夜受不了。" --out a.wav --emotion calm
  python tts_indextts.py --ref r.wav --text "这日子没法过了。" --out b.wav --laugh
  python tts_indextts.py --ref r.wav --json lines.json --out-dir audio/
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

INDEX_HOST = os.environ.get("INDEX_HOST", "http://127.0.0.1:16861")
INDEX_HOME = os.environ.get("INDEXTTS_ROOT", r"E:\IndexTTS")
INDEX_PY = os.environ.get("INDEXTTS_PY", str(Path(INDEX_HOME) / ".venv" / "Scripts" / "python.exe"))
FFMPEG = os.environ.get("FFMPEG") or r"E:\ffmpeg-5.1.2-essentials_build\bin\ffmpeg.exe"
if not Path(FFMPEG).is_file():
    FFMPEG = "ffmpeg"

# [happy, angry, sad, afraid, disgusted, melancholic, surprised, calm]
EMO_DIMS = ("happy", "angry", "sad", "afraid", "disgusted", "melancholic", "surprised", "calm")
EMO_VECTORS = {
    "calm": {"calm": 0.6}, "neutral": {"calm": 0.6},
    "happy": {"happy": 0.7, "surprised": 0.1, "calm": 0.1},
    "angry": {"angry": 0.8, "surprised": 0.1, "calm": 0.05},
    "sad": {"sad": 0.75, "melancholic": 0.05, "calm": 0.1},
    "afraid": {"afraid": 0.75, "sad": 0.1, "surprised": 0.1, "calm": 0.05},
    "disgusted": {"disgusted": 0.7, "calm": 0.1},
    "melancholic": {"melancholic": 0.65, "sad": 0.2, "calm": 0.1},
    "surprised": {"surprised": 0.75, "calm": 0.1},
    "平静": "calm", "平静地": "calm", "开心": "happy", "高兴": "happy", "喜悦": "happy", "笑": "happy",
    "生气": "angry", "愤怒": "angry", "怒": "angry", "压着火": "angry", "冷": "angry", "严肃": "angry",
    "悲伤": "sad", "难过": "sad", "哭": "sad", "哽咽": "sad", "害怕": "afraid", "恐惧": "afraid",
    "紧张": "afraid", "厌恶": "disgusted", "恶心": "disgusted", "忧郁": "melancholic", "失落": "melancholic",
    "无奈": "melancholic", "叹气": "melancholic", "惊讶": "surprised", "震惊": "surprised",
}
# 从自由文本 emo_text 里猜情绪（命中即给向量）
TEXT_HINTS = [
    ("angry", ["怒", "压着", "逼", "警告", "质问", "厉", "吼", "咬", "狠", "冷", "压迫"]),
    ("happy", ["笑", "开心", "轻快", "愉快", "高兴", "热", "爽朗"]),
    ("sad", ["悲", "哭", "哽咽", "颤", "低", "失"]),
    ("afraid", ["紧", "颤", "怕", "慌", "屏息"]),
    ("surprised", ["惊讶", "上挑", "脱口", "愣", "意外"]),
    ("melancholic", ["叹", "无奈", "失落", "缓", "沉"]),
    ("calm", ["平静", "自然", "松弛", "生活"]),
]


def _log(m):
    print(f"[indextts {time.strftime('%H:%M:%S')}] {m}", flush=True)


def _health():
    try:
        with urllib.request.urlopen(INDEX_HOST + "/health", timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def ensure_server(timeout=360):
    """复用已运行的 IndexTTS-2.5 服务；没跑就拉起 E:\\IndexTTS\\server.py。"""
    if _health():
        return False
    if not Path(INDEX_HOME, "server.py").is_file():
        raise RuntimeError(f"找不到 {INDEX_HOME}\\server.py（IndexTTS-2.5 既有安装）")
    _log(f"启动 IndexTTS 服务 {INDEX_HOME} ...")
    subprocess.Popen([INDEX_PY, "server.py", "--port", "16861"], cwd=INDEX_HOME,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    t0 = time.time()
    while time.time() - t0 < timeout:
        time.sleep(2)
        if _health():
            _log(f"IndexTTS 就绪（{time.time()-t0:.0f}s）")
            return True
    raise RuntimeError("IndexTTS 服务启动超时")


def _vec_dict(emotion=None, emo_text=None):
    """emotion 标签优先 → 否则从 emo_text 猜 → 都没有返回 None（沿用参考音情绪）。"""
    key = str(emotion or "").strip()
    if key:
        if key in EMO_VECTORS:
            v = EMO_VECTORS[key]
            if isinstance(v, str):
                v = EMO_VECTORS[v]
            return dict(v)
        low = key.lower()
        for k, v in EMO_VECTORS.items():
            if isinstance(v, dict) and k in low:
                return dict(v)
        for k, v in EMO_VECTORS.items():
            if isinstance(v, str) and k in key:
                return dict(EMO_VECTORS[v])
    if emo_text:
        t = str(emo_text)
        for name, kws in TEXT_HINTS:
            if any(k in t for k in kws):
                return dict(EMO_VECTORS[name])
    return None


def _vec_list(d):
    if not d:
        return None
    return [float(d.get(k, 0.0)) for k in EMO_DIMS]


def _probe_dur(path):
    fp = str(Path(FFMPEG).with_name("ffprobe.exe")) if FFMPEG != "ffmpeg" else "ffprobe"
    if not Path(fp).is_file():
        fp = "ffprobe"
    try:
        r = subprocess.run([fp, "-v", "error", "-show_entries", "format=duration",
                            "-of", "default=nw=1:nk=1", str(path)], capture_output=True, text=True, timeout=20)
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def _finalize(raw, out):
    dur = _probe_dur(raw) or 1.0
    fade = min(0.08, max(0.02, dur * 0.2))
    st = max(0.0, dur - fade)
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", str(raw),
                    "-af", f"afade=t=out:st={st:.3f}:d={fade:.3f},apad=pad_dur=0.15",
                    "-ar", "48000", "-ac", "1", str(out)], check=True)
    try:
        Path(raw).unlink()
    except Exception:
        pass


def _post(ref, text, emo_vector, emo_alpha=1.0, duration_factor=1.0, lang="zh"):
    obj = {"ref_wav": str(ref), "text": text, "lang": lang,
           "duration_factor": float(duration_factor), "emo_alpha": float(emo_alpha),
           "emo_vector": emo_vector}
    req = urllib.request.Request(INDEX_HOST + "/tts", data=json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=3600) as r:
        return r.read()


def prep_item(text, emotion=None, emo_text=None, laugh=False, alpha=1.0, speed=1.0):
    """把文本 + 情绪标签/描述 + 笑声 转成需要发给服务的字段。
    speed>1 = 更快（duration_factor = 1/speed，IndexTTS-2.5 语义：>1 更慢）。"""
    vd = _vec_dict(emotion, emo_text)
    text2 = str(text or "")
    if laugh and ("哈" not in text2) and ("笑" not in text2):
        text2 = text2.rstrip("。.!！?？") + "，哈哈哈。"
        if not vd:
            vd = dict(EMO_VECTORS["happy"])
        alpha = max(float(alpha or 1.0), 0.9)
    return {"text": text2, "emo_vector": _vec_list(vd), "alpha": float(alpha or 1.0),
            "duration_factor": 1.0 / max(0.5, float(speed or 1.0))}


class Runner:
    """HTTP 客户端（服务端已加载模型，逐句调用即可）。"""
    def synth(self, ref, text, out, emo_text=None, emo_vector=None, emo_alpha=1.0,
              duration_factor=1.0, verbose=False):
        ensure_server()
        out = Path(out)
        out.parent.mkdir(parents=True, exist_ok=True)
        raw = out.with_suffix(".raw.wav")
        data = _post(ref, text, emo_vector, emo_alpha, duration_factor)
        raw.write_bytes(data)
        _finalize(raw, out)
        return out

    def synth_batch(self, ref, items, out_dir, verbose=False):
        ensure_server()
        od = Path(out_dir)
        od.mkdir(parents=True, exist_ok=True)
        outs = []
        for it in items:
            rid = str(it.get("id") or f"s{len(outs)+1:02d}")
            out = od / f"{rid}.wav"
            raw = od / f"{rid}.raw.wav"
            _log(f"合成 {rid}: {str(it.get('text'))[:26]}")
            data = _post(ref, it["text"], it.get("emo_vector"), float(it.get("alpha") or 1.0),
                         float(it.get("duration_factor") or 1.0))
            raw.write_bytes(data)
            _finalize(raw, out)
            outs.append(out)
        return outs


_RUNNER = None


def get_runner(model_dir=None):
    global _RUNNER
    if _RUNNER is None:
        _RUNNER = Runner()
    return _RUNNER


def synth(ref, text, out, emotion=None, emo_text=None, emo_alpha=1.0, laugh=False,
          speed=1.0, verbose=False):
    it = prep_item(text, emotion, emo_text, laugh, emo_alpha, speed)
    return get_runner().synth(ref, it["text"], out, emo_text=None,
                              emo_vector=it["emo_vector"], emo_alpha=it["alpha"],
                              duration_factor=it["duration_factor"], verbose=verbose)


def main():
    ap = argparse.ArgumentParser(description="IndexTTS-2.5 情绪配音（E:\\IndexTTS 服务 :16861）")
    ap.add_argument("--ref", required=True)
    ap.add_argument("--text")
    ap.add_argument("--out")
    ap.add_argument("--emotion", default=None)
    ap.add_argument("--emo-text", default=None)
    ap.add_argument("--alpha", type=float, default=1.0)
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--laugh", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--json", default=None)
    ap.add_argument("--out-dir", default=None)
    a = ap.parse_args()
    if a.json:
        items = json.loads(Path(a.json).read_text(encoding="utf-8"))
        wit = []
        for i, it in enumerate(items, 1):
            it = dict(it)
            it["id"] = it.get("id") or f"s{i:02d}"
            p = prep_item(it.get("text", ""), it.get("emotion"), it.get("emo_text"),
                          bool(it.get("laugh")), float(it.get("alpha", 1.0)), float(it.get("speed", 1.0)))
            it.update(p)
            wit.append(it)
        _log(f"批量合成 {len(wit)} 句 → {a.out_dir}")
        outs = get_runner().synth_batch(a.ref, wit, a.out_dir or ".", verbose=a.verbose)
        for o in outs:
            _log(f"  {o} ({_probe_dur(o):.2f}s)")
    else:
        if not a.text or not a.out:
            raise SystemExit("需要 --text/--out 或 --json/--out-dir")
        synth(a.ref, a.text, a.out, emotion=a.emotion, emo_text=a.emo_text,
              emo_alpha=a.alpha, laugh=a.laugh, speed=a.speed, verbose=a.verbose)
        _log(f"完成 {a.out} ({_probe_dur(a.out):.2f}s)")


if __name__ == "__main__":
    main()
