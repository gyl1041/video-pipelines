# -*- coding: utf-8 -*-
"""h3_ref2v_run.py v2 — 参考生视频(Ref2V)：定妆图 + 场景三视图 + 道具图 + 提示词 -> 分镜视频。

每段 refs 顺序: 出场角色定妆图(≤3) -> 该场景 front/side/far -> 该段相关道具图。
"""
import json, os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import h3lib

PROJ = r'E:\AI\projects\h3drama\jiuqu-tequ\ep01_novel'
HERE = os.path.dirname(os.path.abspath(__file__))
TPL = json.load(open(os.path.join(HERE, 'templates', 'h3_ref2v_api.json'), encoding='utf-8'))
OUT = os.path.join(PROJ, 'clips_ref2v')

NAMES = {'C01': '秦禹', 'C02': '小庄', 'C03': '光头壮汉', 'C04': '乞讨女人', 'C05': '灰袄老人', 'C06': '灰蓝头巾妇女', 'C07': '瘦小孩'}
SHEET = {'C01': 1, 'C02': 2, 'C03': 3, 'C04': 4, 'C05': 5, 'C06': 6, 'C07': 7}
SCENE_VIEW = {'E01-S1': 'S01', 'E01-S2': 'S02', 'E01-S3': 'S03', 'E01-S4': 'S04'}
VIEW_DESC = {'front': '正面主视图', 'side': '侧面视图', 'far': '远景视图'}


def prop_files(art):
    out = {}
    for p in art.get('props', []):
        for f in os.listdir(os.path.join(PROJ, 'props')):
            if f.startswith(p['id'] + '_') and f.endswith('.png'):
                out[p['id']] = (os.path.join(PROJ, 'props', f), p['name'])
    return out


def build_prompt(seg, chars, sv, props, art):
    prom = json.load(open(os.path.join(PROJ, 'prompts_v6.json'), encoding='utf-8'))[seg['id']]['h3_prompt']
    body = prom.split('整体视听描述：', 1)[-1]
    body = re.sub(r'^[\s\S]*?对齐目标视频[^\n]*\n', '', body, count=1) if '对齐目标视频' in body.split('整体视听描述')[0] else body
    lines = []
    idx = 1
    for c in chars:
        lines.append('图 %d 为「%s」的角色定妆图（脸型、发型、服装、体态以该图为准）' % (idx, NAMES.get(c, c)))
        idx += 1
    for v in ('front', 'side', 'far'):
        lines.append('图 %d 为该场戏场景的%s（环境、建筑、材质、色调以这些场景图为准）' % (idx, VIEW_DESC[v]))
        idx += 1
    for pid in props:
        nm = next((p['name'] for p in art.get('props', []) if p['id'] == pid), pid)
        lines.append('图 %d 为道具「%s」的设定图（造型、材质以该图为准）' % (idx, nm))
        idx += 1
    head = ('参考图说明：' + '；'.join(lines) + '。\n'
            '把下面这段剧情拍成 9:16 竖屏写实电影片段：人物相貌以角色定妆图为准，环境以场景图为准，道具造型以道具设定图为准；'
            '画面中只出现剧情里写到的人物和道具，不要出现多余的人，不要出现任何文字、字幕、水印。\n')
    return head + '整体视听描述：' + body


def run_one(seg, force=False):
    art = json.load(open(os.path.join(PROJ, 'art', '第九特区-art.json'), encoding='utf-8'))
    sid = seg['id']
    out = os.path.join(OUT, sid + '.mp4')
    if os.path.exists(out) and os.path.getsize(out) > 100000 and not force:
        print('[skip]', sid, flush=True)
        return
    chars = list(dict.fromkeys(sum([(c.get('characters') or []) for c in seg['cuts']], [])))
    chars = [c for c in chars if c in SHEET][:3] or ['C01']
    scene_key = seg.get('scene') or ('E01-S%d' % seg.get('sceneIndex', 1))
    sv = SCENE_VIEW.get(scene_key, 'S01')
    rel = [p for p in dict.fromkeys(sum([(c.get('props') or []) for c in seg['cuts']], [])) if p in ('P01', 'P02', 'P03')]
    refs = [os.path.join(PROJ, 'charrefs', 'sheet%02d.png' % SHEET[c]) for c in chars]
    refs += [os.path.join(PROJ, 'sceneviews', '%s_%s.png' % (sv, v)) for v in ('front', 'side', 'far')]
    pf = prop_files(art)
    for pid in rel:
        if pid in pf:
            refs.append(pf[pid][0])
    prompt = build_prompt(seg, chars, sv, rel, art)
    length = h3lib.length_for(float(sum(c.get('seconds', 0) for c in seg['cuts'])))
    t = json.loads(json.dumps(TPL))
    ups = [h3lib._upload(p, 'ref2v_%s_%d.png' % (sid, i)) for i, p in enumerate(refs)]
    t['15']['inputs'].update({'prompt': prompt, 'width': 480, 'height': 864, 'length': length})
    t['15']['inputs']['ref_images'] = [['%d' % (20 + i), 0] for i in range(len(refs))]
    for i, u in enumerate(ups):
        t['%d' % (20 + i)] = {'class_type': 'LoadImage', 'inputs': {'image': u}}
    t['34']['inputs']['noise_seed'] = int(seg.get('seed', 880002)) if isinstance(seg.get('seed'), (int, float)) else 880002 + int(sid.split('-')[1])
    pref = 'v6ref2v/' + sid
    t['38']['inputs']['filename_prefix'] = pref
    t0 = time.time()
    pid = h3lib.submit(t)
    item = h3lib.wait(pid, timeout=5400)
    fs = h3lib.output_files(item)
    if not fs:
        raise RuntimeError('no output ' + sid)
    p = h3lib.fetch_output(fs[0], OUT, sid + '.mp4')
    print('[ok]', sid, round(time.time() - t0, 1), 's refs', len(refs), 'len', length, '->', p, flush=True)


if __name__ == '__main__':
    sb = json.load(open(os.path.join(PROJ, 'storyboard', '第九特区-storyboard.json'), encoding='utf-8'))
    segs = sb['episodes'][0]['segments']
    only = sys.argv[1].split(',') if len(sys.argv) > 1 and not sys.argv[1].startswith('--') else None
    force = '--force' in sys.argv
    os.makedirs(OUT, exist_ok=True)
    for seg in segs:
        if only and seg['id'] not in only:
            continue
        try:
            run_one(seg, force)
        except Exception as e:
            print('[FAIL]', seg['id'], repr(e)[:200], flush=True)
    print('done ref2v')
