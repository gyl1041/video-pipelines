# -*- coding: utf-8 -*-
"""v6 道具资产图：art.json props -> 纯白底、无人无手、写实产品参考图（krea2 双采，16:9）。

用法: python v6_props.py [P01,P02] [--force]
"""
import json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import h3lib

PROJ = r'E:\AI\projects\h3drama\jiuqu-tequ\ep01_novel'
OUT = os.path.join(PROJ, 'props')
TPL = json.load(open(os.path.join(HERE, 'templates', 'krea2_double_api.json'), encoding='utf-8'))
FORCE = '--force' in sys.argv


def gen(prompt, out_path, seed):
    if os.path.exists(out_path) and os.path.getsize(out_path) > 50000 and not FORCE:
        print('[skip]', out_path, flush=True)
        return out_path
    t = json.loads(json.dumps(TPL))
    t['4']['inputs']['text'] = prompt
    t['6']['inputs']['width'] = 768
    t['6']['inputs']['height'] = 432
    t['7']['inputs']['noise_seed'] = seed
    t['9']['inputs']['noise_seed'] = seed
    t['11']['inputs']['filename_prefix'] = 'v6props/' + os.path.splitext(os.path.basename(out_path))[0]
    t0 = time.time()
    pid = h3lib.submit(t)
    item = h3lib.wait(pid, timeout=2400)
    fs = h3lib.output_files(item)
    if not fs:
        raise RuntimeError('no output ' + out_path)
    p = h3lib.fetch_output(fs[0], OUT, os.path.basename(out_path))
    print('[ok]', round(time.time() - t0, 1), 's ->', p, flush=True)
    return p


if __name__ == '__main__':
    art = json.load(open(os.path.join(PROJ, 'art', '第九特区-art.json'), encoding='utf-8'))
    only = None
    for a in sys.argv[1:]:
        if not a.startswith('--'):
            only = a.split(',')
    os.makedirs(OUT, exist_ok=True)
    for i, pr in enumerate(art['props'], 1):
        if only and pr['id'] not in only:
            continue
        ip = pr.get('image') or {}
        desc = ip.get('prompt') or ip.get('sheet') or pr.get('summary', '')
        anchors = '；'.join('%s（%s）' % (a['name'], a['desc']) for a in pr.get('anchors', []))
        prompt = (
            "写实电影道具资产参考图，产品摄影质感，纯白色背景，柔和均匀布光，可抠图，三视角/四分之三视角，单一物体居中。"
            "画面中没有人物、没有手、没有人体部位、没有地面杂物。不要出现任何文字、字母、数字、水印、logo、字幕。\n"
            "道具：%s（%s）\n细节锚点：%s\n%s"
        ) % (pr['name'], pr.get('scale', ''), anchors, desc)
        seed = 20263800 + i * 17 + 3
        try:
            gen(prompt, os.path.join(OUT, '%s_%s.png' % (pr['id'], pr['name'])), seed)
        except Exception as e:
            print('[FAIL]', pr['id'], repr(e)[:200], flush=True)
    print('done props')
