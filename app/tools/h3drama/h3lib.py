"""Shared ComfyUI API client for the h3drama pipeline (D:\\ComfyUI :8000)."""
import json, os, time, random, urllib.request, urllib.parse, uuid, shutil, sys

BASE = os.environ.get("H3_COMFY", "http://127.0.0.1:8000")


def _req(path, data=None, method=None, timeout=60):
    url = BASE + path
    if data is not None:
        data = json.dumps(data).encode("utf-8")
        headers = {"Content-Type": "application/json"}
    else:
        headers = {}
    r = urllib.request.Request(url, data=data, headers=headers, method=method or ("POST" if data else "GET"))
    with urllib.request.urlopen(r, timeout=timeout) as f:
        return json.loads(f.read().decode("utf-8"))


def _upload(img_path, name=None):
    name = name or os.path.basename(img_path)
    boundary = "----h3" + uuid.uuid4().hex
    with open(img_path, "rb") as f:
        content = f.read()
    body = b""
    body += ("--%s\r\nContent-Disposition: form-data; name=\"image\"; filename=\"%s\"\r\nContent-Type: application/octet-stream\r\n\r\n" % (boundary, name)).encode("utf-8")
    body += content + b"\r\n"
    body += ("--%s\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue\r\n--%s--\r\n" % (boundary, boundary)).encode("utf-8")
    r = urllib.request.Request(BASE + "/upload/image", data=body, headers={"Content-Type": "multipart/form-data; boundary=" + boundary})
    with urllib.request.urlopen(r, timeout=120) as f:
        return json.loads(f.read().decode("utf-8"))["name"]


def submit(prompt_dict, client_id=None):
    client_id = client_id or uuid.uuid4().hex
    res = _req("/prompt", {"prompt": prompt_dict, "client_id": client_id})
    if "error" in res:
        raise RuntimeError("ComfyUI rejected prompt: %s" % json.dumps(res, ensure_ascii=False)[:800])
    return res["prompt_id"]


def wait(prompt_id, timeout=3600, poll=5, on_tick=None):
    t0 = time.time()
    while True:
        h = _req("/history/" + prompt_id)
        if prompt_id in h:
            item = h[prompt_id]
            st = item.get("status", {})
            if st.get("status_str") == "error" or st.get("completed") is False and st.get("status_str") == "error":
                raise RuntimeError("ComfyUI execution error: " + json.dumps(st, ensure_ascii=False)[:1200])
            if st.get("completed"):
                return item
        if time.time() - t0 > timeout:
            raise TimeoutError("ComfyUI job timeout %s" % prompt_id)
        if on_tick:
            on_tick(time.time() - t0)
        time.sleep(poll)


def output_files(item, key="gifs"):
    """Return list of output file dicts (filename/subfolder/type) from a history item."""
    outs = []
    for node_id, o in item.get("outputs", {}).items():
        for k, v in o.items():
            if isinstance(v, list):
                for f in v:
                    if isinstance(f, dict) and "filename" in f:
                        outs.append(f)
    return outs


def fetch_output(f, dest_dir, dest_name=None):
    os.makedirs(dest_dir, exist_ok=True)
    q = urllib.parse.urlencode({"filename": f["filename"], "subfolder": f.get("subfolder", ""), "type": f.get("type", "output")})
    dest = os.path.join(dest_dir, dest_name or f["filename"])
    with urllib.request.urlopen(BASE + "/view?" + q, timeout=600) as r, open(dest, "wb") as w:
        shutil.copyfileobj(r, w)
    return dest


def free_vram():
    try:
        data = json.dumps({"unload_models": True, "free_memory": True}).encode()
        r = urllib.request.Request(BASE + "/free", data=data, headers={"Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(r, timeout=10).read()
    except Exception as e:
        print("[warn] /free failed:", e)


def length_for(seconds):
    """H3 frame length (24fps, step 17, min 5) from target seconds."""
    x = max(5, round(seconds * 24))
    return x + (5 - (x % 17)) % 17


def size_for(megapixels, aspect="9:16", multiple=32):
    ar = {"9:16": 9 / 16, "16:9": 16 / 9, "1:1": 1.0, "4:3": 4 / 3, "3:4": 3 / 4}[aspect]
    w = int(round((megapixels * 1e6 * ar) ** 0.5))
    h = int(round((megapixels * 1e6 / ar) ** 0.5))
    w = max(multiple, w // multiple * multiple)
    h = max(multiple, h // multiple * multiple)
    return w, h
