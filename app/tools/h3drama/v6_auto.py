# -*- coding: utf-8 -*-
"""v6_auto.py — 断点续跑 watchdog：按阶段循环直到产物齐全（单点失败自动重试，不中断）。

用法: python v6_auto.py [--rounds 4] [--from scenes]
"""
import json, os, subprocess, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = r'E:\AI\projects\h3drama\jiuqu-tequ\ep01_novel'
PY = sys.executable
SIDS = ['E01-0%d' % i for i in range(1, 9)]
SCENES = ['S01', 'S02', 'S03', 'S04']


def ok_json_keys(path, ids):
    if not os.path.exists(path):
        return False
    try:
        d = json.load(open(path, encoding='utf-8'))
    except Exception:
        return False
    return all(i in d and d[i] for i in ids)


def ok_files(paths):
    return all(os.path.exists(p) and os.path.getsize(p) > 50000 for p in paths)


def check(stage):
    if stage == 'plan':
        return ok_json_keys(os.path.join(PROJ, 'quads', 'quads_plan.json'), SIDS)
    if stage == 'scenes':
        return ok_files([os.path.join(PROJ, 'sceneviews', '%s_%s.png' % (s, k)) for s in SCENES for k in ('front', 'side', 'far')])
    if stage == 'props':
        return ok_files([os.path.join(PROJ, 'props', f) for f in ('P01_帆布袋.png', 'P02_米袋.png', 'P03_左轮手枪.png')])
    if stage == 'quads':
        return ok_files([os.path.join(PROJ, 'quads_ref', sid + '.png') for sid in SIDS])
    if stage == 'prompts':
        return ok_json_keys(os.path.join(PROJ, 'prompts_v6.json'), SIDS)
    if stage == 'firstframes':
        return ok_files([os.path.join(PROJ, 'firstframes_v6', sid + '.png') for sid in SIDS])
    if stage == 'video':
        return ok_files([os.path.join(PROJ, 'clips_ref2v', sid + '.mp4') for sid in SIDS])
    if stage == 'assemble':
        return os.path.exists(os.path.join(PROJ, 'out', 'final_v6.mp4'))
    return True


def comfy_up():
    try:
        urllib.request.urlopen('http://127.0.0.1:8000/system_stats', timeout=4).read()
        return True
    except Exception:
        return False


def ensure_comfy():
    if comfy_up():
        return
    print('[auto] ComfyUI down -> restarting :8000', flush=True)
    subprocess.Popen([r'D:\ComfyUI\python\python.exe', '-s', 'main.py', '--listen', '127.0.0.1', '--port', '8000',
                      '--disable-pinned-memory', '--enable-assets'], cwd=r'D:\ComfyUI\ComfyUI',
                     stdout=open(r'E:\AI\scratch\comfy8000.log', 'a'), stderr=subprocess.STDOUT)
    for _ in range(40):
        time.sleep(3)
        if comfy_up():
            print('[auto] ComfyUI ready', flush=True)
            return
    print('[auto] ComfyUI restart FAILED', flush=True)


def run(stage):
    print('[auto] >>> stage', stage, flush=True)
    if stage == 'video':
        cmd = [PY, os.path.join(HERE, 'h3_ref2v_run.py')]
    elif stage == 'props':
        cmd = [PY, os.path.join(HERE, 'v6_props.py')]
    elif stage == 'quads':
        cmd = [PY, os.path.join(HERE, 'v6_quad_ref.py')]
    else:
        cmd = [PY, os.path.join(HERE, 'v6_run.py'), stage]
    r = subprocess.run(cmd, cwd=HERE)
    print('[auto] <<< stage', stage, 'rc', r.returncode, flush=True)
    return r.returncode


def main():
    rounds = 4
    start_from = None
    a = sys.argv[1:]
    if '--rounds' in a:
        rounds = int(a[a.index('--rounds') + 1])
    if '--from' in a:
        start_from = a[a.index('--from') + 1]
    stages = ['plan', 'scenes', 'props', 'quads', 'prompts', 'video', 'assemble']
    if start_from and start_from in stages:
        stages = stages[stages.index(start_from):]
    for rnd in range(1, rounds + 1):
        pending = [s for s in stages if not check(s)]
        if not pending:
            print('[auto] all DONE (round %d)' % rnd, flush=True)
            return
        print('[auto] round %d pending: %s' % (rnd, ','.join(pending)), flush=True)
        for st in pending:
            if st in ('scenes', 'props', 'quads', 'video'):
                ensure_comfy()
            rc = run(st)
            if check(st):
                print('[auto] %s OK' % st, flush=True)
            else:
                print('[auto] %s incomplete -> will retry next round' % st, flush=True)
        if all(check(x) for x in stages):
            print('[auto] all DONE', flush=True)
            return
        time.sleep(10)
    print('[auto] FINISHED WITH MISSING:', [s for s in stages if not check(s)], flush=True)


if __name__ == '__main__':
    main()
