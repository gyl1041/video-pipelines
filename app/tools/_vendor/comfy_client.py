# -*- coding: utf-8 -*-
"""
comfy_client.py - minimal, dependency-free ComfyUI API client for local pipelines.

Features
  * ensure_server(): start ComfyUI if not running (optional)
  * txt2img(): single-image generation, returns absolute path of saved PNG
  * supports checkpoint selection, LoRAs, hires-fix (2-pass), and negative prompt
  * SDXL auto-detection by filename/latent size (heuristic) - caller can force

Designed to be a drop-in replacement for A1111 /sdapi calls in the whiteboard
pipeline. No external deps (urllib only).

Usage:
    from comfy_client import ComfyClient
    c = ComfyClient()
    p = c.txt2img("masterpiece, ... ", neg="lowres, text",
                  width=832, height=1216, steps=28, cfg=6.5,
                  ckpt="白老板2.5D - v4.0_V4.0.safetensors", seed=42,
                  loras=[("风格/xxx.safetensors", 0.7)],
                  hires=True, out_prefix="wb/test")
    print(p)
"""
import json, os, time, uuid, urllib.request, urllib.error, subprocess, sys

import paths as _paths
BASE = _paths.COMFY_URL
COMFY_ROOT = str(_paths.COMFY_ROOT)
PYBIN = str(_paths.COMFY_PY)


def _get(path, timeout=60):
    with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _post(path, payload, timeout=120):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(BASE + path, data=data,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


class ComfyClient:
    def __init__(self, base=None):
        self.base = base or BASE
        self._info = None

    # ---------- server lifecycle ----------
    def is_up(self, timeout=3):
        try:
            with urllib.request.urlopen(self.base + "/system_stats", timeout=timeout):
                return True
        except Exception:
            return False

    def ensure_server(self, wait=180):
        if self.is_up():
            return True
        print("[comfy] starting server ...", flush=True)
        log = open(os.path.join(os.path.dirname(COMFY_ROOT), "comfy-server.log"), "ab")
        subprocess.Popen(
            [PYBIN, "main.py", "--listen", "127.0.0.1", "--port", "8188"],
            cwd=COMFY_ROOT, stdout=log, stderr=subprocess.STDOUT,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            creationflags=0x00000008,  # DETACHED_PROCESS
        )
        t0 = time.time()
        while time.time() - t0 < wait:
            if self.is_up():
                print("[comfy] up after %.1fs" % (time.time() - t0), flush=True)
                return True
            time.sleep(2)
        raise RuntimeError("ComfyUI failed to start within %ss" % wait)

    def info(self):
        if self._info is None:
            self._info = _get("/object_info", timeout=120)
        return self._info

    def list_checkpoints(self):
        return self.info()["CheckpointLoaderSimple"]["input"]["required"]["ckpt_name"][0]

    def list_loras(self):
        return self.info()["LoraLoader"]["input"]["required"]["lora_name"][0]

    def list_unets(self):
        return self.info()["UNETLoader"]["input"]["required"]["unet_name"][0]

    def list_text_encoders(self):
        return self.info()["DualCLIPLoader"]["input"]["required"]["clip_name1"][0]

    def list_vaes(self):
        return self.info()["VAELoader"]["input"]["required"]["vae_name"][0]

    def find_checkpoint(self, name):
        """Fuzzy match a checkpoint filename (supports partial names / subfolders)."""
        cps = self.list_checkpoints()
        if name in cps:
            return name
        key = os.path.basename(name).lower()
        cands = [c for c in cps if key == os.path.basename(c).lower()]
        if cands:
            return cands[0]
        cands = [c for c in cps if key in c.lower()]
        if cands:
            return cands[0]
        stem = os.path.splitext(key)[0].split(" - ")[0]
        cands = [c for c in cps if stem in c.lower()]
        if cands:
            return cands[0]
        raise KeyError("checkpoint not found: %s (have %d)" % (name, len(cps)))

    # ---------- Flux.1 (unet + dual clip + own vae) ----------
    def flux_txt2img(self, prompt, neg="", width=1024, height=1024, steps=20,
                     guidance=3.5, seed=-1, unet=None, clip_t5=None, clip_l=None,
                     vae=None, loras=None, out_prefix="comfy/flux", timeout=900):
        if seed is None or seed < 0:
            seed = int.from_bytes(os.urandom(4), "big") & 0x7FFFFFFF
        unet = unet or next(x for x in self.list_unets() if "flux" in x.lower())
        enc = self.list_text_encoders()
        clip_t5 = clip_t5 or next(x for x in enc if "t5" in x.lower())
        clip_l = clip_l or next(x for x in enc if "clip_l" in x.lower())
        vae = vae or next(x for x in self.list_vaes() if x.lower().startswith("ae"))

        g = {"n": 0}

        def nid():
            g["n"] += 1
            return str(g["n"])

        wf = {}
        un = nid()
        wf[un] = {"class_type": "UNETLoader",
                  "inputs": {"unet_name": unet, "weight_dtype": "fp8_e4m3fn"}}
        MODEL = [un, 0]
        cl = nid()
        wf[cl] = {"class_type": "DualCLIPLoader",
                  "inputs": {"clip_name1": clip_t5, "clip_name2": clip_l, "type": "flux"}}
        CLIP = [cl, 0]
        if loras:
            for lname, strength in loras:
                lid = nid()
                wf[lid] = {"class_type": "LoraLoader",
                           "inputs": {"lora_name": lname, "strength_model": float(strength),
                                      "strength_clip": float(strength),
                                      "model": MODEL, "clip": CLIP}}
                MODEL, CLIP = [lid, 0], [lid, 1]
        v = nid(); wf[v] = {"class_type": "VAELoader", "inputs": {"vae_name": vae}}
        pos = nid(); wf[pos] = {"class_type": "CLIPTextEncode",
                                "inputs": {"text": prompt, "clip": CLIP}}
        gu = nid(); wf[gu] = {"class_type": "FluxGuidance",
                              "inputs": {"guidance": float(guidance), "conditioning": [pos, 0]}}
        negn = nid(); wf[negn] = {"class_type": "CLIPTextEncode",
                                  "inputs": {"text": neg or "", "clip": CLIP}}
        lat = nid(); wf[lat] = {"class_type": "EmptySD3LatentImage",
                                "inputs": {"width": int(width), "height": int(height), "batch_size": 1}}
        ks = nid()
        wf[ks] = {"class_type": "KSampler",
                  "inputs": {"seed": int(seed), "steps": int(steps), "cfg": 1.0,
                             "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0,
                             "model": MODEL, "positive": [gu, 0], "negative": [negn, 0],
                             "latent_image": [lat, 0]}}
        dec = nid(); wf[dec] = {"class_type": "VAEDecode",
                                "inputs": {"samples": [ks, 0], "vae": [v, 0]}}
        sav = nid(); wf[sav] = {"class_type": "SaveImage",
                                "inputs": {"filename_prefix": out_prefix, "images": [dec, 0]}}
        return self._run(wf, timeout)

    def _run(self, wf, timeout=600):
        cid = str(uuid.uuid4())
        t0 = time.time()
        res = _post("/prompt", {"prompt": wf, "client_id": cid})
        pid = res["prompt_id"]
        while True:
            time.sleep(1.0)
            h = _get("/history/" + pid)
            if pid in h:
                entry = h[pid]
                st = entry.get("status", {})
                if st.get("status_str") == "error":
                    raise RuntimeError("ComfyUI error: %s" % json.dumps(st, ensure_ascii=False)[:800])
                for node_out in entry.get("outputs", {}).values():
                    for img in node_out.get("images", []):
                        fn = img["filename"]; sub = img.get("subfolder", ""); typ = img.get("type", "output")
                        rootdir = "output" if typ == "output" else "temp"
                        return os.path.join(COMFY_ROOT, rootdir, sub, fn)
                return None
            if time.time() - t0 > timeout:
                raise RuntimeError("generation timeout after %ss" % timeout)

    # ---------- generation ----------
    def txt2img(self, prompt, neg="", width=512, height=512, steps=24, cfg=7.0,
                ckpt=None, seed=-1, sampler="euler", scheduler="normal",
                loras=None, hires=False, hires_scale=1.5, hires_steps=None,
                hires_denoise=0.55, out_prefix="comfy/out", timeout=600):
        """Generate one image. Returns absolute file path of the PNG."""
        if seed is None or seed < 0:
            seed = int.from_bytes(os.urandom(4), "big") & 0x7FFFFFFF
        if ckpt is None:
            ckpt = self.list_checkpoints()[0]
        if hires_steps is None:
            hires_steps = max(10, steps // 2)

        g = {"n": 0}

        def nid(tag="n"):
            g["n"] += 1
            return str(g["n"])

        wf = {}

        ck = nid()
        wf[ck] = {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ckpt}}
        MODEL, CLIP, VAE = [ck, 0], [ck, 1], [ck, 2]

        # LoRA chain
        if loras:
            for lname, strength in loras:
                lid = nid()
                wf[lid] = {"class_type": "LoraLoader",
                           "inputs": {"lora_name": lname, "strength_model": float(strength),
                                      "strength_clip": float(strength),
                                      "model": MODEL, "clip": CLIP}}
                MODEL, CLIP = [lid, 0], [lid, 1]

        pos = nid(); wf[pos] = {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": CLIP}}
        negn = nid(); wf[negn] = {"class_type": "CLIPTextEncode", "inputs": {"text": neg, "clip": CLIP}}
        lat = nid(); wf[lat] = {"class_type": "EmptyLatentImage",
                                "inputs": {"width": int(width), "height": int(height), "batch_size": 1}}

        ks = nid()
        wf[ks] = {"class_type": "KSampler",
                  "inputs": {"seed": int(seed), "steps": int(steps), "cfg": float(cfg),
                             "sampler_name": sampler, "scheduler": scheduler, "denoise": 1.0,
                             "model": MODEL, "positive": [pos, 0], "negative": [negn, 0],
                             "latent_image": [lat, 0]}}
        samples = [ks, 0]

        if hires:
            up = nid()
            wf[up] = {"class_type": "LatentUpscale",
                      "inputs": {"upscale_method": "nearest-exact",
                                 "width": int(width * hires_scale), "height": int(height * hires_scale),
                                 "crop": "disabled", "samples": samples}}
            ks2 = nid()
            wf[ks2] = {"class_type": "KSampler",
                       "inputs": {"seed": int(seed) + 1, "steps": int(hires_steps), "cfg": float(cfg),
                                  "sampler_name": sampler, "scheduler": scheduler,
                                  "denoise": float(hires_denoise),
                                  "model": MODEL, "positive": [pos, 0], "negative": [negn, 0],
                                  "latent_image": [up, 0]}}
            samples = [ks2, 0]

        dec = nid(); wf[dec] = {"class_type": "VAEDecode", "inputs": {"samples": samples, "vae": VAE}}
        sav = nid(); wf[sav] = {"class_type": "SaveImage",
                                "inputs": {"filename_prefix": out_prefix, "images": [dec, 0]}}

        cid = str(uuid.uuid4())
        t0 = time.time()
        res = _post("/prompt", {"prompt": wf, "client_id": cid})
        pid = res["prompt_id"]
        while True:
            time.sleep(1.0)
            h = _get("/history/" + pid)
            if pid in h:
                entry = h[pid]
                st = entry.get("status", {})
                if st.get("status_str") == "error":
                    raise RuntimeError("ComfyUI error: %s" % json.dumps(st, ensure_ascii=False)[:800])
                for node_out in entry.get("outputs", {}).values():
                    for img in node_out.get("images", []):
                        fn = img["filename"]; sub = img.get("subfolder", ""); typ = img.get("type", "output")
                        rootdir = "output" if typ == "output" else "temp"
                        path = os.path.join(COMFY_ROOT, rootdir, sub, fn)
                        return path
                return None
            if time.time() - t0 > timeout:
                raise RuntimeError("generation timeout after %ss" % timeout)


if __name__ == "__main__":
    c = ComfyClient()
    if not c.is_up():
        c.ensure_server()
    print("checkpoints:", len(c.list_checkpoints()), "loras:", len(c.list_loras()))
    p = c.txt2img("masterpiece, best quality, ancient chinese scholar under moonlight, ink wash style",
                  neg="lowres, watermark, text", width=512, height=512, steps=20, out_prefix="comfy/clienttest")
    print("saved:", p)
