#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GPU 成本记账：按集记录实际占用时长，月底出账单。

    python deploy/cost_log.py start --episode ep02 --rate 2.0
    python deploy/cost_log.py end   --episode ep02
    python deploy/cost_log.py report [--month 2026-12]

记录写到 $AV_DATA/cost/cost-YYYY-MM.jsonl
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import avconf  # noqa: E402

DATA = Path(os.environ.get("AV_DATA") or avconf.DATA) / "cost"


def _now() -> float:
    return time.time()


def _ts(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _gpu_name() -> str:
    try:
        import subprocess
        out = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=10).stdout.strip()
        return out.splitlines()[0] if out else "unknown"
    except Exception:  # noqa: BLE001
        return "unknown"


def _pending(episode: str) -> Path:
    d = DATA / "open"
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{episode}.json"


def cmd_start(args) -> int:
    p = _pending(args.episode)
    rec = {"episode": args.episode, "rate": args.rate, "gpu": _gpu_name(),
           "start": _now(), "start_h": _ts(_now()), "host": os.uname().nodename if hasattr(os, "uname") else ""}
    p.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    print(f"[cost] start {args.episode} @ {args.rate} 元/h ({rec['gpu']})")
    return 0


def cmd_end(args) -> int:
    p = _pending(args.episode)
    if not p.exists():
        print(f"[cost] 没有 {args.episode} 的 start 记录，跳过")
        return 1
    rec = json.loads(p.read_text(encoding="utf-8"))
    rec["end"] = _now()
    rec["end_h"] = _ts(rec["end"])
    rec["hours"] = round((rec["end"] - rec["start"]) / 3600, 3)
    rec["cost"] = round(rec["hours"] * float(rec.get("rate") or 0), 3)
    rec["status"] = args.status
    month = datetime.fromtimestamp(rec["start"]).strftime("%Y-%m")
    DATA.mkdir(parents=True, exist_ok=True)
    with open(DATA / f"cost-{month}.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    p.unlink(missing_ok=True)
    print(f"[cost] {args.episode} 用时 {rec['hours']} h × ¥{rec.get('rate')}/h = ¥{rec['cost']}"
          f"（{rec['status']}）")
    return 0


def cmd_report(args) -> int:
    month = args.month or datetime.now().strftime("%Y-%m")
    f = DATA / f"cost-{month}.jsonl"
    if not f.exists():
        print(f"[cost] {month} 没有记录")
        return 0
    rows = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
    total_h = sum(r.get("hours", 0) for r in rows)
    total_c = sum(r.get("cost", 0) for r in rows)
    print(f"=== {month} 成本报告（{len(rows)} 集）===")
    print(f"{'集':<12}{'开始':<20}{'用时h':>8}{'单价':>8}{'成本':>9}  状态")
    for r in rows:
        print(f"{r['episode']:<12}{r['start_h']:<20}{r.get('hours', 0):>8.3f}"
              f"{float(r.get('rate') or 0):>8.1f}{r.get('cost', 0):>9.2f}  {r.get('status', '')}")
    print("-" * 66)
    print(f"{'合计':<40}{total_h:>8.2f}{'':>8}{total_c:>9.2f}")
    if rows:
        print(f"单集平均 ¥{total_c / len(rows):.2f}｜单集平均 {total_h / len(rows):.2f} h")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start"); s.add_argument("--episode", required=True)
    s.add_argument("--rate", type=float, default=float(os.environ.get("GPU_RATE", "0")))
    s.set_defaults(func=cmd_start)
    s = sub.add_parser("end"); s.add_argument("--episode", required=True)
    s.add_argument("--status", default="ok")
    s.set_defaults(func=cmd_end)
    s = sub.add_parser("report"); s.add_argument("--month", default="")
    s.set_defaults(func=cmd_report)
    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
