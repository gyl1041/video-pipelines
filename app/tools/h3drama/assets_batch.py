"""h3drama image asset batch runner (krea2 double-pass 2x template)."""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import h3lib

HERE = os.path.dirname(os.path.abspath(__file__))
TPL = json.load(open(os.path.join(HERE, "templates", "krea2_double_api.json"), encoding="utf-8"))

STYLE = ("高品质 2D 国漫风格，Chinese Donghua Style，半写实二次元，clean lineart，clean cel shading，"
         "线稿干净利落，轮廓清晰，光影柔和克制，色彩统一，电影级分镜感，画面干净，细节克制，人物优先。"
         "写实摄影感，3D 渲染，游戏 CG，厚涂，现代元素，文字，水印，Logo，字幕，标签。")


def gen(prompt, out_path, w=1376, h=768, seed=1, prefix="h3drama/img", style=False):
    # NOTE: 文生图.json 的 krea2 双采模块 negative=ConditioningZeroOut(cfg=1)，
    # 所以提示词只能用纯正向描述，禁止追加任何否定词（否则被当正向吃进去）。
    t = json.loads(json.dumps(TPL))
    t["4"]["inputs"]["text"] = prompt + ("\n" + STYLE if style else "")
    t["6"]["inputs"].update({"width": w, "height": h})
    t["7"]["inputs"]["noise_seed"] = seed
    t["9"]["inputs"]["noise_seed"] = seed
    t["11"]["inputs"]["filename_prefix"] = prefix
    t0 = time.time()
    pid = h3lib.submit(t)
    item = h3lib.wait(pid, timeout=2400)
    fs = h3lib.output_files(item)
    p = h3lib.fetch_output(fs[0], os.path.dirname(out_path), os.path.basename(out_path))
    return p, round(time.time() - t0, 1)


if __name__ == "__main__":
    spec_path = sys.argv[1]
    out_root = sys.argv[2]
    spec = json.load(open(spec_path, encoding="utf-8"))
    only = sys.argv[3].split(",") if len(sys.argv) > 3 else None
    for it in spec:
        if only and it["id"] not in only:
            continue
        out = os.path.join(out_root, it["file"])
        if os.path.exists(out) and os.path.getsize(out) > 50000:
            print("[skip]", it["id"], out); continue
        w, h = it.get("wh", [640, 384])
        p, sec = gen(it["prompt"], out, w, h, seed=it.get("seed", 1), prefix="h3drama/" + it["id"])
        print("[ok]", it["id"], sec, "s ->", p, flush=True)
