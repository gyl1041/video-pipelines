"""h3drama A-roll runner: MiniMax_H3 I2V (MiniMaxH3ImageToVideo + turbo 8step LoRA)."""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import h3lib
import spec_gate

HERE = os.path.dirname(os.path.abspath(__file__))
TPL_PATH = os.path.join(HERE, "templates", "h3_i2v_api.json")


def run_one(shot, out_dir, tpl=None, prefix="video/h3drama"):
    tpl = tpl or json.load(open(TPL_PATH, encoding="utf-8"))
    t = json.loads(json.dumps(tpl))
    w, h = shot.get("size", [480, 864])
    seconds = shot.get("seconds", 5)
    length = h3lib.length_for(seconds)
    t["15"]["inputs"].update({"prompt": shot["prompt"], "width": w, "height": h, "length": length})
    t["34"]["inputs"]["noise_seed"] = int(shot.get("seed", 123456))
    # first / last frame
    for key, node_id, fname_suffix in (("first", None, "first"), ("last", None, "last")):
        if shot.get(key):
            up = h3lib._upload(shot[key], "h3d_%s_%s.png" % (shot["id"], fname_suffix))
            t["20"]["inputs"]["image"] = up
            if key == "first":
                t["15"]["inputs"]["first_frame"] = ["20", 0]
            else:
                t["21"]["inputs"]["image"] = up
                t["15"]["inputs"]["last_frame"] = ["21", 0]
    t["39"]["inputs"]["filename_prefix"] = prefix + "/" + shot["id"]
    t0 = time.time()
    pid = h3lib.submit(t)
    item = h3lib.wait(pid, timeout=5400)
    fs = h3lib.output_files(item)
    if not fs:
        raise RuntimeError("no output files: " + json.dumps(item)[:500])
    out = h3lib.fetch_output(fs[0], out_dir, shot["id"] + ".mp4")
    return out, round(time.time() - t0, 1), length


if __name__ == "__main__":
    spec = json.load(open(sys.argv[1], encoding="utf-8"))
    out_dir = sys.argv[2]
    # HARD GATE: 分镜不通过硬规则一律不生成（2026-12-18 用户要求固化）
    errs, _ = spec_gate.report(spec)
    if errs:
        if "--skip-gate" in sys.argv:
            print("[WARN] --skip-gate：仍有 %d 条硬规则错误，继续生成（不推荐）" % len(errs))
        else:
            print("[ABORT] 分镜未通过 spec_gate，拒绝生成。修好 shots_spec 后重跑（见 STORYBOARD_RULES.md）。")
            sys.exit(2)

    only = sys.argv[3].split(",") if len(sys.argv) > 3 else None
    for shot in spec:
        if only and shot["id"] not in only:
            continue
        out = os.path.join(out_dir, shot["id"] + ".mp4")
        if os.path.exists(out) and os.path.getsize(out) > 100000 and "--force" not in sys.argv:
            print("[skip]", shot["id"], out, flush=True); continue
        p, sec, length = run_one(shot, out_dir)
        print("[ok]", shot["id"], sec, "s len", length, "->", p, flush=True)
