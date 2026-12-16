#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""T6 关键帧：SDXL 动漫底模 + 角色 LoRA + 场景板 IP-Adapter Plus + 可选 ControlNet
+ 多角色区域 prompt + img2img（denoise 0.25~0.6）→ shots/sXX/{first.png,last.png,keyframe_meta.json}。

用法:
  python tools/make_keyframes.py <ep_dir_or_storyboard.json> \
      [--bible <bible_dir>] [--lora path:weight ...] [--ref plate_path] \
      [--ref-weight 0.7] [--control depth|openpose <img>] [--neg "extra neg"] \
      [--denoise 0.55] [--only s01,s03] [--force] [--seed N] [--no-gate]
"""
import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import asset_bible as ab  # noqa: E402
import drama_comfy as dc  # noqa: E402
import pro_canvas as pc  # noqa: E402

from PIL import Image, ImageDraw  # noqa: E402

OUT_W, OUT_H = 1280, 720
CLIP_MIN = float(os.environ.get("KEYFRAME_CLIP_MIN", "0.75"))


CN_STRENGTH = float(os.environ.get("KEYFRAME_CN_STRENGTH", "0.5"))  # ControlNet-depth 强度：0.45~0.55（>0.7 人物会变雕塑）


def _log(m):
    print(f"[keyframes {time.strftime('%H:%M:%S')}] {m}", flush=True)


def _apply_canvas(ep_dir, sb):
    """按 project/storyboard 画布切换关键帧分辨率（横屏 1280x720 / 竖屏 720x1280）。"""
    global OUT_W, OUT_H
    c = pc.resolve_canvas(ep_dir, sb)
    OUT_W, OUT_H = int(c["keyframe_width"]), int(c["keyframe_height"])
    return c


def _resolve_ep_and_bible(target, bible_arg=None):
    p = Path(target).resolve()
    if p.is_file():
        ep_dir = p.parent
    else:
        ep_dir = p
    bible_path = Path(bible_arg).resolve() if bible_arg else (ep_dir if (ep_dir / "bible").is_dir() else ep_dir / "bible")
    if not bible_path.exists():
        raise SystemExit(f"[keyframes] 找不到 bible: {bible_path}")
    bible = ab.load_bible(bible_path)
    sb_path = p if p.is_file() else (ep_dir / "storyboard.json")
    if not sb_path.is_file():
        raise SystemExit(f"[keyframes] 找不到 storyboard.json: {sb_path}")
    sb, shots = ab.load_storyboard(sb_path)
    errs = ab.validate_bible(bible) + ab.validate_storyboard(sb, bible)
    if errs:
        raise SystemExit("[keyframes] bible/storyboard 校验失败:\n  - " + "\n  - ".join(errs))
    return ep_dir, sb_path, sb, shots, bible


def _cover_crop(img, w, h, zoom=1.0, ax=None, ay=None):
    """把 img 按 cover 方式缩放到 w×h；zoom>1 表示更近的特写；ax/ay 为 0..1 锚点。"""
    iw, ih = img.size
    ax = 0.5 if ax is None else max(0.0, min(1.0, float(ax)))
    ay = 0.5 if ay is None else max(0.0, min(1.0, float(ay)))
    base_scale = max(w / iw, h / ih)
    scale = base_scale / max(0.2, min(2.0, float(zoom)))
    cw, ch = w / scale, h / scale
    cx = ax * iw
    cy = ay * ih
    x0 = min(max(0.0, cx - cw / 2), max(0.0, iw - cw))
    y0 = min(max(0.0, cy - ch / 2), max(0.0, ih - ch))
    box = (int(round(x0)), int(round(y0)), int(round(x0 + cw)), int(round(y0 + ch)))
    return img.crop(box).resize((w, h), Image.LANCZOS), box


def _plate_init(ep_dir, scene_id, ref_rel, shot):
    """根据 refs 机位底图，从同场 wide.png 取 16:9 起始底图（像素同源）。"""
    plates_meta_p = ep_dir / "scenes" / scene_id / "plates" / "plates.json"
    wide_p = ep_dir / "scenes" / scene_id / "plates" / "wide.png"
    ref_p = (ep_dir / ref_rel).resolve() if not Path(ref_rel).is_absolute() else Path(ref_rel)
    if not ref_p.is_file():
        raise SystemExit(f"[keyframes] refs 底图不存在: {ref_rel}")
    if not wide_p.is_file():
        # 退回 ref 本身（但仍要求 refs 存在）
        wide_p = ref_p
    wide = Image.open(wide_p).convert("RGB")
    name = ref_p.name.lower()
    meta = None
    if plates_meta_p.is_file():
        try:
            meta = json.loads(plates_meta_p.read_text(encoding="utf-8"))
        except Exception:
            meta = None
    work_box = None
    if meta and name in ("wide.png", "a.png", "b.png", "ots.png"):
        key = {"wide.png": "wide", "a.png": "A", "b.png": "B", "ots.png": "OTS"}[name]
        crop = (meta.get("plates") or {}).get(key, {}).get("crop")
        W, H = wide.size
        if key == "wide":
            work_box = (0, 0, W, H)
        elif key in ("A", "B"):
            x0, y0, x1, y1 = crop
            cx = (x0 + x1) / 2
            cw = min(W, int(H * OUT_W / OUT_H))
            wx0 = min(max(0, int(cx - cw / 2)), W - cw)
            work_box = (wx0, 0, wx0 + cw, H)
        elif key == "OTS":
            # crop 是 16:9（1280x720 相对 wide 1920x1080）
            x0, y0, x1, y1 = crop
            work_box = (int(x0 * W / 1920), int(y0 * H / 1080),
                        int(x1 * W / 1920), int(y1 * H / 1080))
    if work_box:
        base = wide.crop(work_box)
        # 把 work_box 坐标换算回 wide 坐标系，记录在 meta
        full_box = list(work_box)
    else:
        base = wide
        full_box = [0, 0, wide.width, wide.height]

    # 景别/构图：特写更靠近主体；可用 shot.ref_crop=[zoom, ax, ay] 覆盖
    zoom_map = {"远": 1.0, "全": 1.0, "中": 0.90, "中近": 0.78, "近": 0.64, "特": 0.50}
    zoom = zoom_map.get(str(shot.get("shot_size")), 1.0)
    ax, ay = 0.5, 0.5
    rc = shot.get("ref_crop")
    if isinstance(rc, (list, tuple)) and len(rc) >= 1:
        zoom = float(rc[0])
        if len(rc) >= 2:
            ax = float(rc[1])
        if len(rc) >= 3:
            ay = float(rc[2])
    else:
        ang = str(shot.get("angle") or "")
        if "画右" in ang or "右侧" in ang:
            ax = 0.56
        elif "画左" in ang or "左侧" in ang:
            ax = 0.44
    init, box = _cover_crop(base, OUT_W, OUT_H, zoom=zoom, ax=ax, ay=ay)
    # 转到 wide 像素坐标（审计用）
    sx = (full_box[2] - full_box[0]) / base.width
    sy = (full_box[3] - full_box[1]) / base.height
    wide_box = [round(full_box[0] + box[0] * sx), round(full_box[1] + box[1] * sy),
                round(full_box[0] + box[2] * sx), round(full_box[1] + box[3] * sy)]
    return init, ref_p, wide_box, wide_p


def _split_prompts(shot, bible, extra_neg="", override_prompt=None, override_neg=None):
    """返回 (global_prompt, char_prompts[list], negative)。多角色时角色描述拆出来做区域 prompt。"""
    style = bible.get("style") or {}
    chars = bible.get("characters") or {}
    scenes = bible.get("scenes") or {}
    cids = [str(c) for c in (shot.get("chars") or [])]
    if override_prompt:
        return override_prompt, [], (override_neg or style.get("negative", ""))
    glob_parts = [str(style.get("style") or "")]
    sc = scenes.get(str(shot.get("scene") or ""))
    if sc:
        if str(sc.get("prompt_en") or "").strip():
            glob_parts.append(str(sc["prompt_en"]).strip())
        else:
            loc_bits = [str(sc.get(k) or "").strip() for k in ("location", "time", "weather")]
            glob_parts.append(", ".join(x for x in loc_bits if x))
            props = sc.get("props") or []
            if isinstance(props, list) and props:
                glob_parts.append("props: " + ", ".join(str(x) for x in props if str(x).strip()))
            if sc.get("light"):
                glob_parts.append("lighting: " + str(sc["light"]).strip())
    glob_parts.append(str(shot.get("first_prompt") or "").strip())
    if len(cids) <= 1:
        # 单角色/无角色：角色描述并入全局 prompt
        for cid in cids:
            c = chars.get(cid) or {}
            lab = " ".join(x for x in (str(c.get("trigger") or "").strip(),
                                       str(c.get("name") or "").strip()) if x)
            if lab:
                glob_parts.append(lab)
            if c.get("appearance_en") or c.get("appearance"):
                glob_parts.append(str(c.get("appearance_en") or c.get("appearance")))
            if c.get("wardrobe_en") or c.get("wardrobe"):
                glob_parts.append("wearing " + str(c.get("wardrobe_en") or c.get("wardrobe")))
        char_prompts = []
    else:
        char_prompts = []
        for cid in cids:
            c = chars.get(cid) or {}
            bits = []
            lab = " ".join(x for x in (str(c.get("trigger") or "").strip(),
                                       str(c.get("name") or "").strip()) if x)
            if lab:
                bits.append(lab)
            if c.get("appearance_en") or c.get("appearance"):
                bits.append(str(c.get("appearance_en") or c.get("appearance")))
            if c.get("wardrobe_en") or c.get("wardrobe"):
                bits.append("wearing " + str(c.get("wardrobe_en") or c.get("wardrobe")))
            char_prompts.append(", ".join(bits))
    global_prompt = ", ".join(x.strip(" ,") for x in glob_parts if x and str(x).strip(" ,"))
    neg_bits = [str(style.get("negative") or ""), str(shot.get("negative") or ""), str(extra_neg or "")]
    if override_neg:
        neg_bits.append(override_neg)
    negative = ", ".join(x.strip(" ,") for x in neg_bits if x and str(x).strip(" ,"))
    return global_prompt, char_prompts, negative


def _resolve_char_loras(bible, shots_subset, cli_loras, ep_dir):
    """收集要加载的 LoRA：style + 角色（bible chars[].lora / CLI --lora）。返回 [(comfy_name, weight)]。"""
    style = bible.get("style") or {}
    loras = []
    seen = {}

    def add(name_or_path, weight):
        if not name_or_path:
            return
        nm = str(name_or_path)
        if (not Path(nm).is_absolute()) and (not (ep_dir / nm).exists()) \
                and (nm.lower() not in dc.STYLE_LORA_MAP) and ("/" in nm) \
                and (not (Path(dc.COMFY_ROOT) / "models" / "loras" / nm).exists()):
            raise FileNotFoundError(f"LoRA 文件不存在: {nm}")
        if Path(nm).is_absolute() or (ep_dir / nm).exists():
            p = Path(nm) if Path(nm).is_absolute() else (ep_dir / nm)
            comfy = dc.ensure_lora_visible(str(p))
        else:
            # 已在 ComfyUI loras 内或别名
            if nm.lower() in dc.STYLE_LORA_MAP:
                comfy = dc.resolve_style_lora(nm)
            else:
                comfy = dc.ensure_lora_visible(nm)
        if comfy in seen:
            loras[seen[comfy]][1] = max(loras[seen[comfy]][1], float(weight))
        else:
            seen[comfy] = len(loras)
            loras.append([comfy, float(weight)])

    sl = style.get("lora") or ""
    if sl:
        # style lora 既可能是风格 LoRA 也可能是 bible 内相对路径
        try:
            add(sl, float(style.get("lora_weight", 0.7)))
        except Exception as e:
            _log(f"[warn] style.lora 跳过: {e}")
    used_cids = []
    for sh in shots_subset:
        for cid in (sh.get("chars") or []):
            if cid not in used_cids:
                used_cids.append(cid)
    chars = bible.get("characters") or {}
    for cid in used_cids:
        c = chars.get(str(cid)) or {}
        lp = c.get("lora")
        if lp:
            try:
                add(lp, float(c.get("lora_weight", 0.8)))
            except Exception as e:
                _log(f"[warn] 角色 {cid} lora 跳过: {e}")
    for spec in (cli_loras or []):
        if ":" in spec and not Path(spec).exists():
            p, w = spec.rsplit(":", 1)
            try:
                add(p, float(w))
            except ValueError:
                add(spec, 0.8)
        else:
            add(spec, 0.8)
    return [(a, b) for a, b in loras]


def _upload(path, prefix):
    p = Path(path)
    dest_name = f"{prefix}_{hashlib.sha1(str(p).encode()).hexdigest()[:8]}{p.suffix}"
    # 避免覆盖同名不同内容：先复制为唯一名字再上传
    import tempfile, shutil
    tmpdir = Path(tempfile.mkdtemp(prefix="kf_up_"))
    tmp = tmpdir / dest_name
    shutil.copyfile(p, tmp)
    try:
        return dc.upload_image(tmp, name=dest_name)
    finally:
        try:
            tmp.unlink(); tmpdir.rmdir()
        except Exception:
            pass


def build_keyframe_workflow(shot, bible, ep_dir, loras, ref_path, ref_weight,
                            init_img_path, seed, denoise, steps, cfg,
                            extra_neg="", control=None, regional_ipa=True,
                            prompt_override=None, neg_override=None, prefix="drama/kf"):
    ckpt = dc.resolve_checkpoint()
    global_prompt, char_prompts, negative = _split_prompts(
        shot, bible, extra_neg=extra_neg, override_prompt=prompt_override, override_neg=neg_override)
    wf = {}
    c = [0]

    def nid():
        c[0] += 1
        return str(c[0])

    ck = nid()
    wf[ck] = {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ckpt}}
    model, clip, vae = [ck, 0], [ck, 1], [ck, 2]
    for lname, lw in loras:
        lo = nid()
        wf[lo] = {"class_type": "LoraLoader",
                  "inputs": {"lora_name": lname, "strength_model": float(lw),
                             "strength_clip": float(lw), "model": model, "clip": clip}}
        model, clip = [lo, 0], [lo, 1]

    # --- IP-Adapter Plus 场景板（0.6~0.8）---
    ipa_name = dc.resolve_ipadapter()
    ipa = nid()
    wf[ipa] = {"class_type": "IPAdapterModelLoader", "inputs": {"ipadapter_file": ipa_name}}
    cv_name = dc.resolve_clip_vision(wan=False)
    cvn = nid()
    wf[cvn] = {"class_type": "CLIPVisionLoader", "inputs": {"clip_name": cv_name}}
    ref_upload = _upload(ref_path, "refplate")
    ref_li = nid()
    wf[ref_li] = {"class_type": "LoadImage", "inputs": {"image": ref_upload}}
    ipadv = nid()
    wf[ipadv] = {"class_type": "IPAdapterAdvanced",
                 "inputs": {"model": model, "ipadapter": [ipa, 0], "image": [ref_li, 0],
                            "weight": float(ref_weight), "weight_type": "linear",
                            "combine_embeds": "concat", "start_at": 0.0,
                            "end_at": float(os.environ.get("IPADAPTER_END", "0.5")),
                            "embeds_scaling": os.environ.get("IPADAPTER_EMBEDS", "K+V"),
                            "clip_vision": [cvn, 0]}}
    model = [ipadv, 0]

    # --- 多角色区域 prompt（区域 attention；等价 Attention Couple 的区域约束）---
    chars = bible.get("characters") or {}
    cids = [str(x) for x in (shot.get("chars") or [])]
    global_pos = nid()
    wf[global_pos] = {"class_type": "CLIPTextEncode", "inputs": {"text": global_prompt, "clip": clip}}
    pos_ref = [global_pos, 0]
    regional_meta = {"mode": "none", "regions": [], "ipa_regions": []}
    if char_prompts:
        regional_meta["mode"] = "ConditioningSetAreaPercentage"
        n = len(char_prompts)
        for i, cp in enumerate(char_prompts):
            ce = nid()
            wf[ce] = {"class_type": "CLIPTextEncode", "inputs": {"text": cp, "clip": clip}}
            ar = nid()
            wf[ar] = {"class_type": "ConditioningSetAreaPercentage",
                      "inputs": {"conditioning": [ce, 0], "width": 1.0 / n, "height": 1.0,
                                 "x": i / n, "y": 0.0, "strength": 0.9}}
            comb = nid()
            wf[comb] = {"class_type": "ConditioningCombine",
                        "inputs": {"conditioning_1": pos_ref, "conditioning_2": [ar, 0]}}
            pos_ref = [comb, 0]
            regional_meta["regions"].append({"char": cids[i], "x": i / n, "width": 1.0 / n,
                                              "prompt": cp})

    # --- 区域 IP-Adapter（每个角色自己的参考图 + mask）---
    if regional_ipa and len(cids) >= 2:
        param_nodes = []
        W, H = OUT_W, OUT_H
        for i, cid in enumerate(cids):
            ch = chars.get(cid) or {}
            refs = []
            if ch.get("ref"):
                refs = [ch["ref"]]
            elif ch.get("ref_images"):
                refs = list(ch["ref_images"])
            cref = None
            for r in refs:
                rp = Path(r) if Path(r).is_absolute() else (ep_dir / r)
                if rp.is_file():
                    cref = rp
                    break
            if not cref:
                continue
            up = _upload(cref, f"ch_{cid}")
            li = nid()
            wf[li] = {"class_type": "LoadImage", "inputs": {"image": up}}
            # mask: 第 i 个角色 region
            base = nid()
            wf[base] = {"class_type": "SolidMask", "inputs": {"value": 0.0, "width": W, "height": H}}
            reg_w = int(W / len(cids))
            src = nid()
            wf[src] = {"class_type": "SolidMask",
                       "inputs": {"value": 1.0, "width": reg_w, "height": H}}
            mc = nid()
            wf[mc] = {"class_type": "MaskComposite",
                      "inputs": {"destination": [base, 0], "source": [src, 0],
                                 "x": int(i * W / len(cids)), "y": 0, "operation": "add"}}
            reg = nid()
            wf[reg] = {"class_type": "IPAdapterRegionalConditioning",
                       "inputs": {"image": [li, 0], "image_weight": float(ref_weight),
                                  "prompt_weight": 1.0, "weight_type": "linear",
                                  "start_at": 0.0, "end_at": float(os.environ.get("IPADAPTER_END", "0.5")), "mask": [mc, 0]}}
            param_nodes.append(reg)
            regional_meta["ipa_regions"].append({"char": cid, "ref": str(cref), "x": i / len(cids)})
        if param_nodes:
            pnode = param_nodes[0]
            for extra in param_nodes[1:]:
                combp = nid()
                wf[combp] = {"class_type": "IPAdapterCombineParams",
                             "inputs": {"params_1": [pnode, 0], "params_2": [extra, 0]}}
                pnode = combp
            frm = nid()
            wf[frm] = {"class_type": "IPAdapterFromParams",
                       "inputs": {"model": model, "ipadapter": [ipa, 0],
                                  "ipadapter_params": [pnode, 0],
                                  "combine_embeds": "concat",
                                  "embeds_scaling": os.environ.get("IPADAPTER_EMBEDS", "K+V"),
                                  "clip_vision": [cvn, 0]}}
            model = [frm, 0]
            regional_meta["mode"] += "+IPAdapterRegionalConditioning"

    negn = nid()
    wf[negn] = {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": clip}}
    neg_ref = [negn, 0]

    # --- 可选 ControlNet ---
    control_meta = None
    if control:
        ctype, cpath = control[0], control[1]
        cstr = float(control[2]) if len(control) > 2 else CN_STRENGTH
        cn_name = dc.resolve_controlnet(ctype)
        cnl = nid()
        wf[cnl] = {"class_type": "ControlNetLoader", "inputs": {"control_net_name": cn_name}}
        ctrl_upload = _upload(cpath, "ctrl")
        cli = nid()
        wf[cli] = {"class_type": "LoadImage", "inputs": {"image": ctrl_upload}}
        cna = nid()
        wf[cna] = {"class_type": "ControlNetApplyAdvanced",
                   "inputs": {"positive": pos_ref, "negative": neg_ref,
                              "control_net": [cnl, 0], "image": [cli, 0],
                              "strength": cstr, "start_percent": 0.0, "end_percent": 0.85,
                              "vae": vae}}
        pos_ref, neg_ref = [cna, 0], [cna, 1]
        control_meta = {"type": ctype, "image": str(cpath), "model": cn_name, "strength": cstr}

    # --- img2img：从场景板裁切的 16:9 底图 + VAEEncode ---
    init_upload = _upload(init_img_path, "init")
    init_li = nid()
    wf[init_li] = {"class_type": "LoadImage", "inputs": {"image": init_upload}}
    enc = nid()
    wf[enc] = {"class_type": "VAEEncode", "inputs": {"pixels": [init_li, 0], "vae": vae}}
    ks = nid()
    wf[ks] = {"class_type": "KSampler",
              "inputs": {"seed": int(seed), "steps": int(steps), "cfg": float(cfg),
                         "sampler_name": "dpmpp_2m", "scheduler": "karras",
                         "denoise": float(denoise), "model": model,
                         "positive": pos_ref, "negative": neg_ref,
                         "latent_image": [enc, 0]}}
    dec = nid()
    wf[dec] = {"class_type": "VAEDecode", "inputs": {"samples": [ks, 0], "vae": vae}}
    sav = nid()
    wf[sav] = {"class_type": "SaveImage",
               "inputs": {"filename_prefix": prefix, "images": [dec, 0]}}
    meta = {
        "prompt": global_prompt, "char_prompts": char_prompts, "negative": negative,
        "regional": regional_meta, "control": control_meta, "ckpt": ckpt,
    }
    return wf, meta


def _shot_seed(base, idx, shot):
    if shot.get("seed") is not None:
        return int(shot["seed"])
    h = hashlib.sha1(str(shot.get("id", idx)).encode()).hexdigest()[:8]
    return (int(base) + int(h, 16) + idx * 97) & 0x7FFFFFFF


def run(target, bible_arg=None, only="", force=False, seed=20261215,
        cli_loras=None, ref_override="", ref_weight=0.28, control=None,
        extra_neg="", denoise=0.55, steps=28, cfg=5.5, no_gate=False,
        keep_comfy=False, regional_ipa=True):
    ep_dir, sb_path, sb, shots, bible = _resolve_ep_and_bible(target, bible_arg)
    canvas = _apply_canvas(ep_dir, sb)
    _log(f"画布 {canvas['aspect']} → 关键帧 {OUT_W}x{OUT_H} @ {canvas['fps']}fps")
    only_set = {x.strip() for x in (only or "").split(",") if x.strip()}
    todo = []
    for idx, sh in enumerate(shots):
        sid = str(sh.get("id") or f"s{idx+1:02d}")
        if only_set and sid not in only_set:
            continue
        # T6 硬性：refs 必填且指向 T4 场景板
        refs = sh.get("refs") or []
        if not refs and not ref_override:
            raise SystemExit(f"[keyframes] {sid} 缺少 refs（必须指向 T4 场景板）")
        if ref_override:
            refs = [ref_override]
        sh = dict(sh)
        sh["refs"] = refs
        todo.append((idx, sid, sh))
    if not todo:
        _log("没有需要生成的关键帧")
        return {}

    loras = _resolve_char_loras(bible, [t[2] for t in todo], cli_loras, ep_dir)
    dc.ensure_server(disable_dynamic_vram=False)
    summary = {}
    elapsed_total = 0.0

    for idx, sid, sh in todo:
        shot_dir = ep_dir / "shots" / sid
        shot_dir.mkdir(parents=True, exist_ok=True)
        first_p = shot_dir / "first.png"
        last_p = shot_dir / "last.png"
        meta_p = shot_dir / "keyframe_meta.json"
        has_last = bool(str(sh.get("last_prompt") or "").strip())
        size_ok = False
        if first_p.is_file():
            try:
                size_ok = Image.open(first_p).size == (OUT_W, OUT_H)
            except Exception:
                size_ok = False
        if not force and size_ok and (not has_last or last_p.is_file()) and meta_p.is_file():
            _log(f"{sid}: 已存在，跳过（--force 重出）")
            try:
                summary[sid] = json.loads(meta_p.read_text(encoding="utf-8"))
            except Exception:
                pass
            continue

        ref_rel = sh["refs"][0]
        init_img, ref_p, wide_box, wide_p = _plate_init(ep_dir, sh["scene"], ref_rel, sh)
        init_tmp = shot_dir / "_init_plate.png"
        init_img.save(init_tmp)
        seed_i = _shot_seed(seed, idx, sh)
        den_i = float(sh.get("denoise", denoise))
        # 无角色（空镜/背影）时用更低 denoise，尽量保住场景
        if not (sh.get("chars") or []):
            den_i = min(den_i, 0.45)
        elif "denoise" not in sh and den_i <= 0.60:
            den_i = float(os.environ.get("KEYFRAME_DENOISE", "0.80"))
        ctrl = control
        if sh.get("control") and isinstance(sh["control"], dict):
            ctype = sh["control"].get("type")
            cpath = sh["control"].get("image") or sh["control"].get("path")
            if ctype and cpath:
                cp = Path(cpath) if Path(cpath).is_absolute() else (ep_dir / cpath)
                ctrl = [ctype, str(cp), float(sh.get("cn_strength", CN_STRENGTH))]
        # 特写镜不上 depth（粗灰模会被 SDXL 当雕塑）；只保留 FaceID/参考图
        if ctrl and ctrl[0] == "depth" and (sh.get("depth_skip") or str(sh.get("shot_size") or "") in ("近", "特")):
            ctrl = None

        t0 = time.time()
        results = {}
        prompts = [("first", str(sh.get("first_prompt") or ""), first_p)]
        if has_last:
            prompts.append(("last", str(sh.get("last_prompt") or ""), last_p))
        meta_all = None
        for tag, prompt_override, outp in prompts:
            # last_prompt 覆盖 first_prompt
            sh2 = dict(sh)
            if tag == "last":
                sh2["first_prompt"] = prompt_override
                po = None
            else:
                po = None
            wf, wfmeta = build_keyframe_workflow(
                sh2, bible, ep_dir, loras, ref_p, ref_weight, init_tmp, seed_i + (0 if tag == "first" else 17),
                den_i, steps, cfg, extra_neg=extra_neg, control=ctrl,
                regional_ipa=regional_ipa,
                prompt_override=None, neg_override=None, prefix=f"drama/kf/{sid}_{tag}")
            # 有脸角色镜：seed 重试直到检测到人脸（最多 KEYFRAME_TRIES 次）
            need_face = False
            if tag == "first" and (sh.get("chars") or []) and not sh.get("no_face"):
                txt = " ".join(str(sh.get(k) or "") for k in ("first_prompt", "action", "angle"))
                need_face = not any(w in txt for w in ("背影", "back view", "背影平视"))
                st = str(sh.get("shot_size") or "")
                if st in ("远", "全景", "远景"):
                    need_face = False
            max_tries = int(os.environ.get("KEYFRAME_TRIES", "8")) if need_face else 1
            wf_last, el_last, seed_used = wf, 0.0, seed_i
            for attempt in range(max_tries):
                seed_try = seed_i + (0 if tag == "first" else 17) + attempt * 7919
                if attempt > 0:
                    wf, wfmeta = build_keyframe_workflow(
                        sh2, bible, ep_dir, loras, ref_p, ref_weight, init_tmp,
                        seed_try, den_i, steps, cfg, extra_neg=extra_neg, control=ctrl,
                        regional_ipa=regional_ipa, prompt_override=None, neg_override=None,
                        prefix=f"drama/kf/{sid}_{tag}")
                raw_p = shot_dir / f"_{tag}_raw.png"
                outs, el = dc.run_workflow(wf, timeout=900, dest=raw_p)
                wf_last, el_last, seed_used = wf, el, seed_try
                im = Image.open(raw_p).convert("RGB")
                if im.size != (OUT_W, OUT_H):
                    im = im.resize((OUT_W, OUT_H), Image.LANCZOS)
                im.save(outp)
                try:
                    raw_p.unlink()
                except Exception:
                    pass
                if not need_face:
                    break
                try:
                    import drama_metrics as dm
                    fe = dm.face_embeds(str(outp))
                    ok_face = False
                    for f in fe:
                        x1, y1, x2, y2 = f["box"]
                        area_r = max(0.0, (x2 - x1) * (y2 - y1)) / float(OUT_W * OUT_H)
                        cx = (x1 + x2) / 2.0 / OUT_W
                        cy = (y1 + y2) / 2.0 / OUT_H
                        if area_r >= 0.008 and 0.12 <= cx <= 0.88 and 0.08 <= cy <= 0.85:
                            ok_face = True
                            break
                except Exception as e:
                    _log(f"[warn] face check failed: {e}")
                    ok_face = True
                if ok_face:
                    if attempt:
                        _log(f"{sid}: 第 {attempt+1} 个 seed 找到人脸 seed={seed_try}")
                    break
                _log(f"[retry] {sid}: seed={seed_try} 无人脸，重试 {attempt+1}/{max_tries}")
            seed_i = seed_used
            results[tag] = str(outp.relative_to(ep_dir))
            if tag == "first":
                meta_all = wfmeta
                elapsed_total += el_last
                _log(f"{sid}: first.png ok {el_last:.1f}s seed={seed_i} denoise={den_i}")
        try:
            init_tmp.unlink()
        except Exception:
            pass
        meta = {
            "shot_id": sid,
            "scene": sh.get("scene"),
            "shot_size": sh.get("shot_size"),
            "mode": sh.get("mode", "i2v"),
            "seed": seed_i,
            "prompt": meta_all["prompt"],
            "char_prompts": meta_all["char_prompts"],
            "negative": meta_all["negative"],
            "denoise": den_i,
            "steps": steps,
            "cfg": cfg,
            "sampler": "dpmpp_2m",
            "scheduler": "karras",
            "ckpt": meta_all["ckpt"],
            "loras": [{"name": a, "weight": b} for a, b in loras],
            "ipadapter": {"name": dc.resolve_ipadapter(), "weight": ref_weight,
                          "clip_vision": dc.resolve_clip_vision(wan=False)},
            "refs": sh["refs"],
            "ref_used": str(ref_p.relative_to(ep_dir)) if str(ref_p).startswith(str(ep_dir)) else str(ref_p),
            "wide_source": str(wide_p.relative_to(ep_dir)) if str(wide_p).startswith(str(ep_dir)) else str(wide_p),
            "plate_wide_box": wide_box,
            "regional": meta_all["regional"],
            "control": meta_all["control"],
            "outputs": results,
            "canvas": {"width": OUT_W, "height": OUT_H, "aspect": canvas["aspect"],
                       "fps": canvas["fps"]},
            "elapsed_s": round(time.time() - t0, 1),
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        meta_p.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        summary[sid] = meta

    # ---- 拼图 + 同场 CLIP 质检 ----
    shots_sorted = [(str(sh.get("id") or f"s{i+1:02d}"), sh) for i, sh in enumerate(shots)]
    firsts = []
    for sid, sh in shots_sorted:
        fp = ep_dir / "shots" / sid / "first.png"
        if fp.is_file():
            firsts.append((sid, sh.get("scene"), fp))
    if firsts:
        cols = min(4 if OUT_H > OUT_W else 3, len(firsts))
        rows = (len(firsts) + cols - 1) // cols
        if OUT_H > OUT_W:
            th = 480
            tw = int(round(th * OUT_W / OUT_H))
        else:
            tw, th = 480, 270
        sheet = Image.new("RGB", (cols * tw, rows * (th + 26)), (14, 14, 14))
        d = ImageDraw.Draw(sheet)
        for i, (sid, sc, fp) in enumerate(firsts):
            im = Image.open(fp).convert("RGB").resize((tw, th), Image.LANCZOS)
            x, y = (i % cols) * tw, (i // cols) * (th + 26)
            sheet.paste(im, (x, y))
            d.text((x + 6, y + th + 4), f"{sid} / {sc}", fill=(230, 230, 230))
        sheet.save(ep_dir / "shots" / "keyframes_sheet.png")

    clip_info = {"threshold": CLIP_MIN, "pairs": [], "min": None, "pass": True}
    same_pairs = []
    for a in range(len(firsts)):
        for b in range(a + 1, len(firsts)):
            if firsts[a][1] == firsts[b][1]:
                same_pairs.append((firsts[a], firsts[b]))
    if same_pairs:
        import drama_metrics as dm
        paths = sorted({str(x[0][2]) for x in same_pairs} | {str(x[1][2]) for x in same_pairs})
        embs = dm.clip_embed_paths(paths)
        import numpy as np
        sims = []
        for (sa, sca, pa), (sb, scb, pb) in same_pairs:
            s = float(np.dot(embs[str(pa)], embs[str(pb)]))
            clip_info["pairs"].append({"a": sa, "b": sb, "scene": sca, "cosine": round(s, 4)})
            sims.append(s)
        clip_info["min"] = round(min(sims), 4)
        clip_info["mean"] = round(float(np.mean(sims)), 4)
        # 相邻同场镜（按 storyboard 顺序），T11 卡口口径
        adj_pairs = []
        for i in range(len(firsts) - 1):
            if firsts[i][1] == firsts[i + 1][1]:
                (sa, _sca, pa), (sb, _scb, pb) = firsts[i], firsts[i + 1]
                s = float(np.dot(embs[str(pa)], embs[str(pb)]))
                adj_pairs.append({"a": sa, "b": sb, "cosine": round(s, 4)})
        clip_info["adjacent"] = adj_pairs
        if adj_pairs:
            clip_info["adjacent_min"] = round(min(x["cosine"] for x in adj_pairs), 4)
            clip_info["pass"] = bool(clip_info["adjacent_min"] >= CLIP_MIN)
        else:
            clip_info["pass"] = bool(min(sims) >= CLIP_MIN)
        clip_info["all_pairs_pass"] = bool(min(sims) >= CLIP_MIN)
        _log(f"同场 CLIP min={clip_info['min']} mean={clip_info['mean']} "
             f"adjacent_min={clip_info.get('adjacent_min')} threshold={CLIP_MIN} "
             f"-> {'PASS' if clip_info['pass'] else 'FAIL'}")
        if not clip_info["pass"] and not no_gate:
            (ep_dir / "shots" / "keyframes_qc.json").write_text(
                json.dumps(clip_info, ensure_ascii=False, indent=2), encoding="utf-8")
            raise SystemExit(f"[keyframes] 同场 CLIP < {CLIP_MIN}，卡口拦截（--no-gate 可跳过）")
    (ep_dir / "shots" / "keyframes_qc.json").write_text(
        json.dumps(clip_info, ensure_ascii=False, indent=2), encoding="utf-8")
    _log(f"完成 {len(summary)} 镜，关键帧耗时 {elapsed_total:.1f}s")
    return {"summary": summary, "clip": clip_info}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("target", help="episode 目录或 storyboard.json")
    ap.add_argument("--bible", default="", help="bible 目录（默认 <ep>/bible）")
    ap.add_argument("--lora", action="append", default=[], help="path:weight（可重复）")
    ap.add_argument("--ref", default="", help="覆盖场景板底图路径（可选）")
    ap.add_argument("--ref-weight", type=float, default=float(os.environ.get("KEYFRAME_REF_WEIGHT", "0.28")), help="IP-Adapter Plus 权重（任务书 0.6~0.8，实测 Illustrious-XL v2.0 需 0.2~0.3 防melting）")
    ap.add_argument("--control", nargs=2, metavar=("TYPE", "IMG"), default=None,
                    help="ControlNet: depth|openpose <control_image>")
    ap.add_argument("--neg", default="", help="附加负向词")
    ap.add_argument("--denoise", type=float, default=0.55)
    ap.add_argument("--steps", type=int, default=28)
    ap.add_argument("--cfg", type=float, default=5.5)
    ap.add_argument("--seed", type=int, default=20261215)
    ap.add_argument("--only", default="")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--no-gate", action="store_true")
    ap.add_argument("--no-regional-ipa", action="store_true")
    ap.add_argument("--keep-comfy", action="store_true")
    a = ap.parse_args()
    ctrl = None
    if a.control:
        ctype, cimg = a.control
        if ctype not in ("depth", "openpose"):
            raise SystemExit("--control type 必须是 depth 或 openpose")
        cp = Path(cimg)
        if not cp.is_file():
            raise SystemExit(f"--control 图片不存在: {cimg}")
        ctrl = [ctype, str(cp.resolve()), CN_STRENGTH]
    try:
        run(a.target, bible_arg=a.bible or None, only=a.only, force=a.force, seed=a.seed,
            cli_loras=a.lora, ref_override=a.ref, ref_weight=a.ref_weight, control=ctrl,
            extra_neg=a.neg, denoise=a.denoise, steps=a.steps, cfg=a.cfg,
            no_gate=a.no_gate, keep_comfy=a.keep_comfy,
            regional_ipa=not a.no_regional_ipa)
    finally:
        if not a.keep_comfy:
            dc.kill_server()


if __name__ == "__main__":
    main()
