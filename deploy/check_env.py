#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""环境自检（DSW / 云上部署后先跑这个）。

    python deploy/check_env.py

检查：Python 依赖、GPU/torch、外部程序与字体、目录与服务、LatentSync、
ComfyUI 模型映射与 BiRefNet_lite 补丁、models.manifest 全量 33 个模型
（只校验软链跟随后的精确大小，不做全量 sha256 以免耗时）、磁盘与 P5/P6 参数。
退出码 0 = 无阻塞项；1 = 有阻塞项（[FAIL]）。
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path.insert(0, str(HERE))

OK, WARN, BAD = "[OK] ", "[WARN] ", "[FAIL] "
fails = 0
warns = 0


def _load_dotenv() -> None:
    """读仓库根的 .env（安装脚本生成），避免裸跑时全用 /opt、/models 默认值。"""
    for cand in (REPO / ".env", REPO / "app" / ".env"):
        if not cand.is_file():
            continue
        for line in cand.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.strip()
            # 去掉未加引号的行尾注释（如 "2.0  # 元/小时"）
            if " #" in v and not (v[:1] in "\"'"):
                v = v.split(" #", 1)[0].strip()
            os.environ.setdefault(k.strip(), v.strip('"').strip("'"))
        break


_load_dotenv()


def row(flag: str, name: str, detail: str = "") -> None:
    global fails, warns
    if flag == BAD:
        fails += 1
    elif flag == WARN:
        warns += 1
    print(f"  {flag}{name:<36} {detail}")


def run(cmd: list[str]) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        return p.returncode, (p.stdout or p.stderr).strip()
    except Exception as e:  # noqa: BLE001
        return 1, str(e)


def _have(mod: str) -> bool:
    try:
        return importlib.util.find_spec(mod) is not None
    except Exception:  # noqa: BLE001
        return False


def _pkg_ver(mod: str) -> str:
    try:
        from importlib import metadata
        return metadata.version(mod)
    except Exception:  # noqa: BLE001
        return ""


def _file_size(p: Path) -> int:
    try:
        return p.stat().st_size  # 会跟随软链
    except OSError:
        return -1


def check_python() -> None:
    print("=== 1. Python 与依赖 ===")
    row(OK, f"python {sys.version.split()[0]}", sys.executable)
    blockers = ["torch", "requests", "PIL", "numpy", "cv2", "soundfile", "yaml", "edge_tts"]
    for mod in blockers:
        ok = _have(mod)
        row(OK if ok else BAD, f"python 包 {mod}", _pkg_ver(mod) if ok else "缺失")
    soft = {
        "librosa": "音频分析/节拍",
        "fastapi": "LLM/回退服务",
        "uvicorn": "LLM/回退服务",
        "multipart": "fastapi 上传",
        "tqdm": "进度条",
        "einops": "LatentSync/Wan 模型",
        "omegaconf": "LatentSync 配置",
        "gfpgan": "修脸（P5/P6）",
        "basicsr": "GFPGAN 依赖",
        "insightface": "FaceID / 身份卡口",
        "onnxruntime": "深度图 / insightface",
        "transformers": "LatentSync 1.6",
        "scipy": "音频处理",
        "av": "LatentSync 视频解码",
    }
    for mod, note in soft.items():
        ok = _have(mod)
        ver = _pkg_ver(mod) if ok else ""
        if ok:
            row(OK, f"python 包 {mod}", f"{ver}  ({note})")
        else:
            row(WARN, f"python 包 {mod}", f"缺失（{note} 相关阶段会不可用）")


def check_gpu() -> None:
    print("\n=== 2. CUDA / GPU ===")
    rc, out = run(["nvidia-smi", "--query-gpu=name,memory.total,driver_version",
                   "--format=csv,noheader"])
    if rc == 0 and out:
        vram = 0
        for line in out.splitlines():
            row(OK, "GPU", line.strip())
            try:
                vram = max(vram, int(line.split(",")[1].strip().split()[0]))
            except Exception:  # noqa: BLE001
                pass
        if vram >= 22000:
            row(OK, "显存", f"{vram} MiB（A10 24G: A14B/LatentSync 1.6 可连跑）")
        elif vram >= 18000:
            row(OK, "显存", f"{vram} MiB（>=18G 可跑 LatentSync 1.6）")
        elif vram >= 8000:
            row(WARN, "显存", f"{vram} MiB（P4 8G 流程可用；A14B/1.6 需逐镜重启或降级）")
        else:
            row(WARN, "显存", f"{vram} MiB（可能不足）")
    else:
        row(BAD, "nvidia-smi", out[:100])

    rc, out = run([sys.executable, "-c",
                   "import torch;print(torch.__version__, torch.cuda.is_available(), torch.version.cuda)"])
    if rc == 0:
        parts = out.split()
        tver = parts[0] if parts else "?"
        avail = parts[1] if len(parts) > 1 else "False"
        cuda = parts[2] if len(parts) > 2 else "None"
        row(OK if avail == "True" else BAD, "torch", f"{tver} cuda={cuda} available={avail}")
    else:
        row(BAD, "torch 导入失败", out[:100])


def check_programs() -> None:
    print("\n=== 3. 外部程序与字体 ===")
    for exe in ["ffmpeg", "ffprobe", "node", "npx", "git"]:
        p = os.environ.get(exe.upper(), "") if exe in ("ffmpeg", "ffprobe") else ""
        real = p or shutil.which(exe)
        if not real:
            row(BAD, exe, "未找到")
            continue
        detail = str(real)
        if exe == "ffmpeg":
            rc, out = run([real, "-version"])
            detail = out.splitlines()[0] if rc == 0 and out else detail
        elif exe == "node":
            rc, out = run([real, "-v"])
            detail = f"{real}  {out if rc == 0 else ''}".strip()
        elif exe == "git":
            rc, out = run([real, "--version"])
            detail = out if rc == 0 and out else detail
        row(OK, exe, detail)

    # 字体：古风字幕优先 LXGW WenKai / Noto Serif CJK，缺失回落系统字体
    rc, out = run(["fc-list", ":lang=zh", "family"])
    if rc == 0:
        fams = out
        for want in ["LXGW WenKai", "Noto Serif CJK", "AR PL UKai", "Source Han Serif",
                     "WenQuanYi", "Droid Sans Fallback"]:
            ok = want.lower() in fams.lower()
            if want in ("WenQuanYi", "Droid Sans Fallback"):
                row(OK if ok else WARN, f"中文字体 {want}", "有" if ok else "缺失（字幕可能方块）")
            else:
                row(OK if ok else WARN, f"古风字体 {want}", "有" if ok else "缺失（P6 回退系统字体）")
    else:
        row(WARN, "fc-list", f"无法枚举字体：{out[:60]}")


def check_paths_and_models() -> None:
    print("\n=== 4. 目录 / 模型 / ComfyUI ===")
    try:
        import avconf as c  # noqa: E402
    except Exception as e:  # noqa: BLE001
        row(BAD, "avconf 读取失败", str(e))
        return

    for label, p in [("AUTOVIDEO_ROOT", c.ROOT), ("AV_DATA", c.DATA),
                     ("AV_MODELS", c.MODELS), ("COMFY_DIR", c.COMFY_DIR),
                     ("LAT_ROOT", c.LAT_ROOT)]:
        row(OK if Path(p).exists() else BAD, label, str(p))
    for label, p in [("package.json", Path(c.ROOT) / "package.json"),
                     ("Remotion 渲染入口 src/index.ts", Path(c.ROOT) / "src" / "index.ts"),
                     ("LatentSync 配置", Path(c.LAT_ROOT) / c.LAT_CONFIG),
                     ("LatentSync 权重", Path(c.LAT_ROOT) / c.LAT_CKPT)]:
        row(OK if Path(p).exists() else BAD, label, str(p))

    lat_ckpt = Path(c.LAT_ROOT) / c.LAT_CKPT
    gb = _file_size(lat_ckpt) / 2**30 if lat_ckpt.exists() else -1
    row(OK if gb > 3 else WARN, "LatentSync 权重大小",
        f"{gb:.1f} GB" if gb >= 0 else "缺失")
    lat_vae = os.environ.get("LAT_VAE", "")
    if lat_vae:
        row(OK if Path(lat_vae).exists() else WARN, "LatentSync VAE", lat_vae)
    else:
        row(WARN, "LAT_VAE", "未配置（默认走 /models/LatentSync/sd-vae-ft-mse）")

    # ---- models.manifest 全量校验（存在 + 精确大小；软链跟随） ----
    mf = HERE / "models.manifest"
    if not mf.is_file():
        row(BAD, "models.manifest", str(mf))
    else:
        n = bad = 0
        total = 0
        bad_items: list[str] = []
        for line in mf.read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#"):
                continue
            parts = line.split("|")
            if len(parts) < 5:
                row(WARN, "manifest 行格式", line[:60])
                continue
            rel, size_s, _sha, _url, note = parts[:5]
            n += 1
            exp = int(size_s)
            total += exp
            p = Path(c.MODELS) / rel
            cur = _file_size(p)
            if cur < 0:
                fail_msg = f"缺失 {p}"
            elif cur != exp:
                fail_msg = f"大小不符 {cur} != {exp} {note}"
            else:
                continue
            bad += 1
            bad_items.append(fail_msg)
        row(OK if n > 0 else BAD, "manifest 清单",
            f"{n} 个文件 / {total / 2**30:.1f} GiB（唯一真源 deploy/models.manifest）")
        if bad == 0:
            row(OK, "模型文件（存在+大小）", f"{n}/{n} 全部就位（未做全量 sha256）")
        else:
            row(BAD, "模型文件（存在+大小）", f"{n - bad}/{n} 就位，{bad} 个缺失/大小不符")
            for msg in bad_items[:12]:
                print(f"        - {msg}")
            if len(bad_items) > 12:
                print(f"        ... 另有 {len(bad_items) - 12} 个，见上方清单")
            print("        → 修复：bash deploy/fetch_models_ms.sh（只补缺，带 sha256 校验）")

    # ---- ComfyUI 模型映射与 BiRefNet_lite 补丁 ----
    extra = Path(c.COMFY_DIR) / "extra_model_paths.yaml"
    required = ["checkpoints", "diffusion_models", "text_encoders", "clip_vision",
                "vae", "loras", "controlnet", "upscale_models", "ipadapter",
                "insightface", "background_removal"]
    if not extra.is_file():
        row(BAD, "ComfyUI extra_model_paths.yaml", f"缺失 {extra}")
    else:
        txt = extra.read_text(encoding="utf-8", errors="ignore")
        miss = [k for k in required if f"{k}:" not in txt]
        row(OK if not miss else BAD, "extra_model_paths 键",
            "11 项齐全" if not miss else f"缺 {','.join(miss)}")

    # 补丁标记：只检查源码文本，不导入 ComfyUI
    patches = [
        ("BiRefNet lite 架构", Path(c.COMFY_DIR) / "comfy" / "background_removal" / "birefnet.py",
         "lite=False"),
        ("BiRefNet lite 检测", Path(c.COMFY_DIR) / "comfy" / "bg_removal_model.py",
         'lite = "bb.patch_embed.proj.weight" in sd'),
    ]
    for label, path, marker in patches:
        if not path.is_file():
            row(WARN, label, f"文件不存在（ComfyUI 未装可忽略）: {path}")
            continue
        ok = marker in path.read_text(encoding="utf-8", errors="ignore")
        row(OK if ok else WARN, label,
            "已打补丁" if ok else "未打补丁 → python deploy/patch_comfy_birefnet.py")

    # insightface buffalo_l 位置（ComfyUI / FaceID / check_cast 用）
    buf = Path(c.MODELS) / "insightface" / "buffalo_l"
    if not buf.is_dir():
        row(WARN, "insightface buffalo_l", f"缺失 {buf}（FaceID/身份卡口不可用）")
    else:
        links = [
            Path.home() / ".insightface" / "models" / "buffalo_l",
            Path(c.COMFY_DIR) / "models" / "insightface" / "models" / "buffalo_l",
        ]
        ok_links = [str(p) for p in links if p.exists()]
        row(OK, "insightface buffalo_l", f"{len(ok_links)}/2 软链就位" if len(ok_links) == 2
            else f"模型在 {buf}；软链 {len(ok_links)}/2（可跑 install_cloud_all.sh 修复）")

    # ---- P5 / P6 运行时参数速览 ----
    print("\n=== 5. P5 / P6 配置（avconf 解析值） ===")
    for label, val in [
        ("PIPELINE_MODE", c.PIPELINE_MODE),
        ("SD_CKPT / SD_STYLE_LORA", f"{c.SD_CKPT} / {c.SD_STYLE_LORA or '(空)'}"),
        ("WAN_ENGINE / STEPS / CFG / CANDS",
         f"{c.WAN_ENGINE} / {c.WAN_STEPS} / {c.WAN_CFG} / {c.WAN_CANDIDATES}"),
        ("NARRATION_MAX", f"{c.NARRATION_MAX}"),
        ("PRO_ASPECT / FPS / TARGET / LINE",
         f"{c.PRO_ASPECT} / {c.PRO_FPS} / {c.PRO_TARGET_DURATION}s / <={c.PRO_MAX_LINE_CHARS}字"),
        ("PRO_QC_STAB median/p95", f"{c.PRO_QC_STAB_MEDIAN_MAX} / {c.PRO_QC_STAB_P95_MAX}"),
        ("LAT_CONFIG / RES", f"{c.LAT_CONFIG} / {c.LAT_RESOLUTION}"),
        ("ffmpeg / ffprobe", f"{c.ffmpeg()} / {c.ffprobe()}"),
        ("COMFY_PY / LAT_PY", f"{c.comfy_python()} / {c.lat_python()}"),
    ]:
        row(OK, label, str(val))


def check_services() -> None:
    print("\n=== 6. 服务连通 ===")
    try:
        import avconf as c  # noqa: E402
        import urllib.request
        for label, url in [("ComfyUI", c.COMFY_URL + "/system_stats"),
                           ("vLLM", c.LLM_BASE.rstrip("/") + "/models")]:
            try:
                with urllib.request.urlopen(url, timeout=5) as r:
                    row(OK if r.status == 200 else WARN, label, f"{url} -> {r.status}")
            except Exception as e:  # noqa: BLE001
                row(WARN, label, f"{url} 未就绪（按需启动可忽略）: {type(e).__name__}")
    except Exception:  # noqa: BLE001
        pass


def check_disk() -> None:
    print("\n=== 7. 磁盘 ===")
    try:
        import avconf as c  # noqa: E402
        targets = [("/", Path("/")), ("AV_DATA", Path(c.DATA)), ("AV_MODELS", Path(c.MODELS))]
    except Exception:  # noqa: BLE001
        targets = [("/", Path("/")), ("/data", Path("/data")), ("/models", Path("/models"))]
    seen: set[str] = set()
    for label, p in targets:
        if not p.exists():
            continue
        rp = str(p.resolve()) if label != "AV_DATA" else str(p)
        if rp in seen:
            continue
        seen.add(rp)
        u = shutil.disk_usage(p)
        free = u.free / 2**30
        row(OK if free > 30 else WARN, f"{label} {p} 剩余", f"{free:.0f} GB / 总 {u.total / 2**30:.0f} GB")


def main() -> int:
    check_python()
    check_gpu()
    check_programs()
    check_paths_and_models()
    check_services()
    check_disk()
    print()
    if fails:
        print(f"❌ 有 {fails} 项阻塞（[FAIL]），{warns} 项提醒；按上面逐项修。")
        return 1
    print(f"✅ 环境检查通过（{warns} 项非阻塞提醒 [WARN]）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
