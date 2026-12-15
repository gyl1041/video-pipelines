#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
科普/推文流水线出图：读 video.json（每幕含 visual 提示词）→ SD 批量出图 → public/images/<项目>/
支持 LoRA 与风格模型，按模型分组执行以减少切换。

用法:
  py tools\sd_gen.py projects\science\<项目>\video.json [--keep] [--only 1,3,5] [--seed 12345]
"""
import os
import argparse
import base64
import json
import re
import sys
from pathlib import Path

ROOT = Path(os.environ.get("AUTOVIDEO_ROOT") or Path(__file__).resolve().parent.parent)
sys.path.insert(0, os.environ.get("WHITEBOARD_ROOT", "/opt/whiteboard"))
sys.path.insert(0, os.environ.get("AI_TOOLS", str(Path(__file__).resolve().parent)))
sys.path.insert(0, str(Path(__file__).resolve().parent / "_vendor"))
from asset_route import ensure_link  # noqa: E402  (产物落项目目录，public 用 junction)
sys.stdout.reconfigure(encoding="utf-8")

import sd_lineart as sl  # noqa: E402
import camera_moves as cam  # noqa: E402  (运镜/构图：静帧按这一镜后面怎么动来留余地)

# 科学/推文风格 -> 模型
STYLE_MODEL = {
    "2.5d": sl.MODEL_25D,
    "gufeng": "niji-v5-古风_v1.safetensors",
    "realistic": "majicMIX realistic 麦橘写实_v7.safetensors",
    "anime": "anything-v5-PrtRE.safetensors",
}

NEG = ("text, words, letters, chinese characters, watermark, signature, seal, stamp, logo, "
       "frame, border, blurry, lowres, extra limbs, deformed, bad anatomy, jpeg artifacts")

# ---- SDXL 混合引擎（推文 P3 用）----
# 2026-12-10 定稿：animagine（纯动漫线稿，用户嫌"粗糙线条"）换成写实底模 Juggernaut-XL-v9。
# 环境/空镜走 plain txt2img；人物镜头走 IP-Adapter FaceID(锁脸+构图自由, 权重 0.62)，不用 InstantID（会强行怼脸特写）。
SDXL_CKPT = "Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors"
SDXL_FACEID_WEIGHT = 0.68      # FaceID 主权重（写实底模主导；低于 0.6 时同角色各镜脸会跑）
SDXL_FACEIDV2_WEIGHT = 0.85    # plusv2 权重
_PROP_KW = ("knife", "gun", "revolver", "pistol", "hand", "hands", "finger", "crowd", "children",
            "child", "bowl", "bag", "rice", "staircase", "stairs", "muzzle", "silhouette")
_ENV_KW = ("no people", "establishing", "landscape", "silhouette", "wasteland", "empty", "door",
           "building", "stairwell", "room", "street", "wall", "desert", "corridor", "floor")

def classify_shot(visual: str, who: str) -> str:
    """返回 'instantid'（纯人脸特写，适合锁脸）或 'plain'（其余：全景/中景/动作/手/群像/环境）。"""
    v = visual.lower()
    close = ("close up" in v) or ("closeup" in v) or ("portrait" in v) or ("face" in v and "close" in v)
    has_prop = any(k in v for k in _PROP_KW)
    env_only = (who in ("", "旁白", "narrator", "narration")) and any(k in v for k in _ENV_KW) and not any(k in v for k in ("man", "woman", "people", "child"))
    has_char = bool(who) and who not in ("旁白", "narrator", "narration")
    facey = ("young man" in v) or ("young woman" in v) or ("man face" in v) or ("woman face" in v) or has_char
    if close and not has_prop and not env_only and facey:
        return "instantid"
    return "plain"


def lora_tag(name: str, weight: float = 0.8) -> str:
    return f"<lora:{name}:{weight}>"


def pick_upscaler() -> str:
    """从 WebUI 实际装了的放大算法里挑一个，避免写死名字导致报错。"""
    import urllib.request
    try:
        with urllib.request.urlopen(sl.SD_HOST + "/sdapi/v1/upscalers", timeout=20) as r:
            names = [u.get("name", "") for u in json.loads(r.read().decode("utf-8"))]
    except Exception as e:
        print(f"[sd] 读不到放大算法列表（{e}），退回 Latent")
        return "Latent"
    for want in ("R-ESRGAN 4x+ Anime6B", "R-ESRGAN 4x+", "4x-UltraSharp", "ESRGAN_4x"):
        if want in names:
            return want
    print(f"[sd] 没找到 ESRGAN 系放大算法，可用：{names[:6]}，退回 Latent")
    return "Latent"


def build_prompt(p: str, style: str, loras) -> str:
    if isinstance(loras, str):
        loras = [{"name": loras, "weight": 0.8}]
    elif isinstance(loras, dict):
        loras = [loras]
    loras = loras or []
    style_word = {
        "2.5d": "cinematic illustration, soft light, detailed",
        "gufeng": "chinese guofeng illustration, ink wash atmosphere",
        # 写实档：不要写成 "semi-realistic 2.5d / smooth / polished"，那套词会出日系 2.5D 偶像脸
        "realistic": ("photorealistic cinematic film still, shot on 35mm, natural imperfect skin with "
                      "visible pores, no makeup, no beauty retouching, hard cold overcast daylight, "
                      "muted cold color grade, subtle film grain"),
        "anime": "flat anime illustration, clean lines, cel shading",
    }.get(style, "illustration")
    tags = " ".join(lora_tag(l["name"], l.get("weight", 0.8)) for l in (loras or []))
    return f"{p}, {style_word}, 16:9 composition, no text {tags}".strip()


def shot_cast(sc, chars):
    """这一镜真正在画面里的人。
    显式 cast（含 []）优先于 on_screen/speaker：shots.json 写 "cast": null 的空镜/远景
    不能因为 on_screen 写了人名就套 FaceID 生成大特写（第九特区 ep01 镜08 的根因）。"""
    if "cast" in sc:
        return [c for c in (sc.get("cast") or []) if c in chars]
    who = sc.get("on_screen") or sc.get("speaker", "")
    return [who] if who in chars else []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--seed", type=int, default=-1)
    ap.add_argument("--backend", choices=["auto", "comfy", "a1111"], default="auto",
                    help="出图后端：auto=ComfyUI 在线就用它否则回退 a1111（默认），comfy=强制 ComfyUI，a1111=强制 SD WebUI")
    ap.add_argument("--engine", choices=["sd15", "sdxl"], default="sd15",
                    help="出图引擎：sd15=旧 SD1.5+FaceID；sdxl=SDXL 混合（特写 InstantID / 其余纯 SDXL，推荐）")
    ap.add_argument("--plan", action="store_true", help="只打印每镜的分流方案（instantid/plain）不出图")
    ap.add_argument("--skip-existing", action="store_true",
                    help="已有图就跳过（几百张要跑很久，崩了能接着跑）")
    args = ap.parse_args()

    cfg_path = Path(args.config).resolve()
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    proj = cfg_path.parent.name
    # 规范化：真实文件在项目目录 stills/，public/images/<proj> 用 junction 指过来（Remotion 照旧可用）
    out_dir = cfg_path.parent / "stills"
    ensure_link(ROOT / "public" / "images" / proj, out_dir)
    # 若场景已指定 src（推文 pipeline），按其路径落盘

    # 系列配置（角色参考图 / LoRA）
    series_p = cfg_path.parent.parent / "series.json"
    series = json.loads(series_p.read_text(encoding="utf-8-sig")) if series_p.exists() else {}
    chars = series.get("characters", {})

    def target_of(i: int, sc: dict) -> Path:
        """这张图落盘的路径：有 src 就跟 src 走，否则按 scene-XX.png。"""
        if sc.get("src"):
            return ROOT / "public" / str(sc["src"]).replace("\\", "/")
        return out_dir / f"scene-{i:02d}.png"

    # 整集一起算运镜决策（带上下文：前后镜、情绪、是否换场），
    # 静帧构图要按「这一镜后面怎么动」留余地
    moves = cam.plan(cfg["scenes"])
    move_keys = {i: k for i, (k, _why) in enumerate(moves, 1)}

    only = {int(x) for x in args.only.split(",") if x.strip().isdigit()}
    todo = []
    for i, sc in enumerate(cfg["scenes"], 1):
        if sc.get("visual") and (not only or i in only):
            todo.append((i, sc))
    if args.skip_existing:
        before = len(todo)
        todo = [(i, sc) for i, sc in todo if not target_of(i, sc).exists()]
        print(f"[sd] --skip-existing：已有 {before - len(todo)} 张，待出 {len(todo)} 张")
    if not todo:
        print("[sd] 没有需要出图的场景（缺 visual 字段 / 或已全部存在）")
        return

    # --plan：打印每镜分流，不出图
    if args.plan:
        print(f"[plan] engine={args.engine}  共 {len(todo)} 镜")
        ni = 0
        for i, sc in todo:
            cast = shot_cast(sc, chars)
            who = cast[0] if cast else "(none)"
            kind = classify_shot(sc.get("visual", ""), "" if not cast else who) if args.engine == "sdxl" else "sd15faceid"
            if kind == "instantid":
                ni += 1
            print(f"  {i:02d} [{who}] -> {kind}  | {sc.get('visual','')[:70]}")
        print(f"[plan] InstantID 特写 {ni} 镜 / 其余 {len(todo)-ni} 镜")
        return

    # 按模型分组
    groups = {}
    for i, sc in todo:
        style = sc.get("style") or cfg.get("style", "2.5d")
        groups.setdefault(STYLE_MODEL.get(style, sl.MODEL_25D), []).append((i, sc, style))

    # 出图分辨率与放大参数（写在 video.json / series.json 里可覆盖）
    base_w = int(cfg.get("width", 896))
    base_h = int(cfg.get("height", 504))
    hires_scale = float(cfg.get("hires_scale", 2.0))
    hires_denoise = float(cfg.get("hires_denoise", 0.35))
    if args.engine == "sdxl":
        base_w = int(cfg.get("sdxl_width", 1216))
        base_h = int(cfg.get("sdxl_height", 704))
        hires_scale = float(cfg.get("sdxl_hires_scale", 1.5))
        hires_denoise = float(cfg.get("sdxl_hires_denoise", 0.45))

    backend = args.backend
    if backend == "auto":
        try:
            use_comfy = sl._comfy().is_up()
        except Exception:
            use_comfy = False
    else:
        use_comfy = (backend == "comfy")
    if use_comfy:
        sl.ensure_comfy()
        pid, started = None, False
    else:
        pid, started = sl.ensure_sd()
    try:
        upscaler = None if use_comfy else pick_upscaler()
        if not use_comfy:
            print(f"[sd] 基础 {base_w}x{base_h} · hires x{hires_scale} · 重绘 {hires_denoise} · 放大算法 {upscaler}")
        else:
            print(f"[sd] 后端=ComfyUI · 基础 {base_w}x{base_h} · hires x{hires_scale} · 重绘 {hires_denoise}")
        for model, items in groups.items():
            print(f"[sd] 模型 {model} · {len(items)} 张")
            if not use_comfy:
                sl.set_model(model)
            for i, sc, style in items:
                lora_cfg = sc.get("lora") or cfg.get("loras", [])
                if isinstance(lora_cfg, str):
                    lora_cfg = [{"name": lora_cfg, "weight": 0.8}]
                # 谁在画面上：显式 cast 优先；cast=[] 的空镜不做 FaceID、不加角色外观
                cast = shot_cast(sc, chars)
                who = cast[0] if cast else ""
                face = chars.get(who, {})
                vis = sc["visual"]
                # 场景光位/色调/环境前缀：写一次、逐镜继承（Bible 第二节）
                loc = series.get("locations", {}).get(sc.get("scene")) if sc.get("scene") else None
                if loc:
                    for part in (loc.get("env"), loc.get("light"), loc.get("palette")):
                        part = (part or "").strip()
                        if part and part not in vis:
                            vis = f"{part}, {vis}"
                if face.get("appearance"):
                    vis = f"{face['appearance']}, {vis}"
                # 服装锁死：同一角色每镜都用同一句服装描述，且位置固定紧跟外形，
                # 否则 SDXL 会按每镜不同构图把外套"重新随机"一遍（全片衣服颜色不一致）
                if face.get("wardrobe"):
                    vis = f"{vis}, {face['wardrobe']}"
                # 双人同框：第二角色也要锁外观/服装，否则会被画成路人
                for other in cast[1:]:
                    oc = chars.get(other, {})
                    for part in (oc.get("appearance"), oc.get("wardrobe")):
                        part = (part or "").strip()
                        if part and part not in vis:
                            vis = f"{vis}, {part}"
                # 构图留余地：这一镜后面要推/要横摇，静帧就得先留出空间，
                # 否则 i2v 一动主体就出画或被裁掉（运镜与静帧必须成对设计）
                vis = f"{vis}, {cam.framing(sc, move_keys.get(i))}"
                prompt = build_prompt(vis, style, lora_cfg)
                seed = sc.get("seed")
                if seed is None:
                    seed = face.get("seed")
                if seed is None:
                    seed = args.seed
                ref = None
                for r in (face.get("ref_images") or []):
                    rp = (series_p.parent / r) if not Path(r).is_absolute() else Path(r)
                    if rp.exists():
                        ref = rp
                        break
                script_args = []
                if ref is not None:
                    b64 = base64.b64encode(ref.read_bytes()).decode()
                    prompt = prompt + f" <lora:ip-adapter-faceid-plusv2_sd15_lora:0.6>"
                    script_args = [{
                        "enabled": True, "image": b64,
                        "module": "ip-adapter_face_id_plus",
                        "model": "ip-adapter-faceid-plusv2_sd15",
                        "weight": float(face.get("faceid_weight", 0.85)),
                        "resize_mode": "Crop and Resize", "control_mode": "Balanced",
                        "guidance_start": 0.0, "guidance_end": 1.0,
                        "pixel_perfect": True, "low_vram": False,
                    }]
                    print(f"[sd] {i:02d} FaceID ref={ref.name}")
                steps = sc.get("steps", cfg.get("steps", 26))
                if use_comfy:
                    neg_txt = sc.get("negative", cfg.get("negative", NEG))
                    cc = sl._comfy()
                    if args.engine == "sdxl":
                        kind = classify_shot(sc.get("visual", ""), who)
                        cfgv = float(sc.get("cfg", cfg.get("sdxl_cfg", 5.0)))
                        prompt_x = build_prompt(vis, style, [])  # SDXL: 去掉 <lora:> 标签，避免污染
                        steps_x = int(sc.get("steps", cfg.get("sdxl_steps", 40)))
                        if ref is not None:
                            # 有人物参考图 → IP-Adapter FaceID 锁脸 + 构图完全自由（环境/中景/持械都好用）
                            outp = cc.faceid_sdxl(
                                prompt_x, ref_path=str(ref), neg=neg_txt, ckpt=SDXL_CKPT,
                                width=base_w, height=base_h, steps=steps_x, cfg=cfgv, seed=seed,
                                sampler="dpmpp_2m", scheduler="karras",
                                weight=float(face.get("faceid_weight", SDXL_FACEID_WEIGHT)),
                                weight_faceidv2=float(face.get("faceidv2_weight", SDXL_FACEIDV2_WEIGHT)),
                                hires=True, hires_scale=hires_scale, hires_denoise=hires_denoise,
                                out_prefix=f"comfy/{proj}/{i:02d}",
                            )
                        else:
                            # 空镜/无人 → plain txt2img（写实底模直接出细腻环境）
                            outp = cc.txt2img(
                                prompt_x, neg=neg_txt, width=base_w, height=base_h, steps=steps_x,
                                cfg=cfgv, ckpt=SDXL_CKPT, seed=seed,
                                sampler="dpmpp_2m", scheduler="karras", loras=[],
                                hires=True, hires_scale=hires_scale, hires_denoise=hires_denoise,
                                out_prefix=f"comfy/{proj}/{i:02d}",
                            )
                        print(f"[sd] {i:02d} [sdxl/{kind}] -> {Path(outp).name}  {sc['visual'][:36]}")
                        img = sl.Image.open(outp).convert("RGB")
                        if img.size != (1920, 1080):
                            img = img.resize((1920, 1080), sl.Image.LANCZOS)
                        p = target_of(i, sc)
                        p.parent.mkdir(parents=True, exist_ok=True)
                        if not sc.get("src"):
                            sc["src"] = f"images/{proj}/scene-{i:02d}.png"
                        img.save(p)
                        continue
                    if ref is not None:
                        outp = cc.faceid_txt2img(
                            prompt, ref_path=str(ref), neg=neg_txt, ckpt=model, seed=seed,
                            width=base_w, height=base_h, steps=steps,
                            cfg=float(sc.get("cfg", cfg.get("cfg", 6.5))),
                            sampler="dpmpp_2m", scheduler="karras",
                            weight=float(face.get("faceid_weight", 0.85)),
                            detailer=bool(face.get("detailer", True)),
                            out_prefix=f"comfy/{proj}/{i:02d}",
                        )
                        print(f"[sd] {i:02d} [comfy+FaceID] ref={ref.name}")
                    else:
                        loras_list = [(l["name"], float(l.get("weight", 0.8))) for l in (lora_cfg if isinstance(lora_cfg, list) else [])]
                        outp = cc.txt2img(
                            prompt, neg=neg_txt, width=base_w, height=base_h, steps=steps,
                            cfg=float(sc.get("cfg", cfg.get("cfg", 6.5))), ckpt=model, seed=seed,
                            sampler="dpmpp_2m", scheduler="karras", loras=loras_list,
                            hires=True, hires_scale=hires_scale, hires_denoise=hires_denoise,
                            out_prefix=f"comfy/{proj}/{i:02d}",
                        )
                    img = sl.Image.open(outp).convert("RGB")
                    if img.size != (1920, 1080):
                        img = img.resize((1920, 1080), sl.Image.LANCZOS)
                    p = target_of(i, sc)
                    p.parent.mkdir(parents=True, exist_ok=True)
                    if not sc.get("src"):
                        sc["src"] = f"images/{proj}/scene-{i:02d}.png"
                    img.save(p)
                    print(f"[sd] {i:02d} [comfy] -> {p.name}  {sc['visual'][:40]}")
                    continue
                payload = {
                    "prompt": prompt,
                    "negative_prompt": sc.get("negative", cfg.get("negative", NEG)),
                    "steps": steps,
                    "cfg_scale": sc.get("cfg", cfg.get("cfg", 6.5)),
                    "sampler_name": sc.get("sampler", cfg.get("sampler", "DPM++ 2M Karras")),
                    "width": base_w, "height": base_h, "seed": seed,
                    "batch_size": 1, "restore_faces": False,
                }
                # hires fix：低分辨率出图 -> 放大 -> 以低重绘幅度再过一遍。
                # 关键是第二遍「重绘」会把细节画出来，最后放大到 1920x1080 只剩 1.07 倍，
                # 而不是旧版那种画 896x504 再整张拉伸 2.14 倍（细节从来没存在过）。
                if hires_scale > 1.0 and upscaler:
                    payload.update({
                        "enable_hr": True,
                        "hr_scale": hires_scale,
                        "hr_upscaler": upscaler,
                        "denoising_strength": hires_denoise,
                        "hr_second_pass_steps": max(8, int(steps * 0.6)),
                    })
                if script_args:
                    payload["alwayson_scripts"] = {"controlnet": {"args": script_args}}
                res = sl._post(sl.SD_HOST + "/sdapi/v1/txt2img", payload, timeout=900)
                img = sl.b64_to_img(res["images"][0])
                if img is None:
                    print(f"[sd] {i:02d} 失败")
                    continue
                img = img.convert("RGB")
                if img.size != (1920, 1080):
                    img = img.resize((1920, 1080), sl.Image.LANCZOS)
                p = target_of(i, sc)
                p.parent.mkdir(parents=True, exist_ok=True)
                if not sc.get("src"):
                    sc["src"] = f"images/{proj}/scene-{i:02d}.png"
                img.save(p)
                print(f"[sd] {i:02d} -> {p.name}  {sc['visual'][:40]}")
    finally:
        if started and not args.keep:
            sl.stop_sd(pid)

    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    print("[sd] 完成，已回写 src 字段")


if __name__ == "__main__":
    main()
