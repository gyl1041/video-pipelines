# -*- coding: utf-8 -*-
import sys
sys.path.insert(0, r"E:\ComfyUI")
from comfy_client import ComfyClient

c = ComfyClient()
c.ensure_server()
prompt = ("extreme close-up product shot, a small black cloth pouch opened on a cold metal desk, "
          "a raw rough diamond glinting inside, a man's thick fingers resting beside the pouch, "
          "cold grey overcast window light, shallow depth of field, photorealistic, cinematic, "
          "semi-realistic 2.5d render, film grain")
neg = ("person, face, portrait, woman, man's face, mustache, officer, uniform, "
       "text, words, watermark, cartoon, anime, lowres, blurry, deformed, extra limbs")
out = c.txt2img(
    prompt, neg=neg, width=1216, height=704, steps=32, cfg=5.0,
    ckpt="Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors",
    hires=True, seed=20261213, sampler="dpmpp_2m", scheduler="karras",
)
print("OUT", out)
dst = r"E:\AI\engines\autovideo\public\images\jiuqu-tequ-ep01\shot-04.png"
import shutil
shutil.copyfile(out, dst)
print("copied ->", dst)
