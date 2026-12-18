# -*- coding: utf-8 -*-
"""v6_quad_ref.py — 参考图版四宫格：图1=场景图，图2=出场角色定妆图(多角色时横拼)，prompt=四宫格母模板(写实)+plan四格+道具描述。
模板：E:\AI\scratch\api05_double.json（Krea2 双图编辑：image + image_b）。
输出：quads_ref/<sid>.png (16:9)
"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import h3lib

PROJ = r'E:\AI\projects\h3drama\jiuqu-tequ\ep01_novel'
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(PROJ, 'quads_ref')
INPUT_DIR = r'D:\ComfyUI\ComfyUI\input'
TPL = json.load(open(r'E:\AI\scratch\api05_double.json', encoding='utf-8'))
STYLE = ('写实电影感，实拍电影剧照质感，末世废土冷灰调，黄昏昏暗暖橙余晖，电影级光影。'
         'Photorealistic cinematic film still.')
NAMES = {'C01': '秦禹', 'C02': '小庄', 'C03': '光头壮汉', 'C04': '乞讨女人', 'C05': '灰袄老人', 'C06': '灰蓝头巾妇女', 'C07': '瘦小孩'}
SHEET = {'C01': 1, 'C02': 2, 'C03': 3, 'C04': 4, 'C05': 5, 'C06': 6, 'C07': 7}
SCENE_VIEW = {'E01-S1': 'S01', 'E01-S2': 'S02', 'E01-S3': 'S03', 'E01-S4': 'S04'}


def stitch(images, out_path):
    from PIL import Image
    ims = [Image.open(p).convert('RGB') for p in images]
    if len(ims) == 1:
        ims[0].save(out_path)
        return out_path
    h = max(i.height for i in ims)
    ims = [i.resize((int(i.width * h / i.height), h)) for i in ims]
    w = sum(i.width for i in ims)
    canvas = Image.new('RGB', (w, h), (20, 20, 20))
    x = 0
    for i in ims:
        canvas.paste(i, (x, 0))
        x += i.width
    canvas.save(out_path)
    return out_path


def board(rows, out_path, row_h=560):
    """rows: [[img,...],[img,...]] 上排/下排参考板（无文字）"""
    from PIL import Image
    canv_rows = []
    for imgs in rows:
        ims = [Image.open(p).convert('RGB') for p in imgs]
        ims = [i.resize((int(i.width * row_h / i.height), row_h)) for i in ims]
        w = sum(i.width for i in ims)
        row = Image.new('RGB', (w, row_h), (245, 245, 245))
        x = 0
        for i in ims:
            row.paste(i, (x, 0))
            x += i.width
        canv_rows.append(row)
    W = max(r.width for r in canv_rows)
    H = sum(r.height for r in canv_rows)
    canvas = Image.new('RGB', (W, H), (30, 30, 30))
    y = 0
    for r in canv_rows:
        canvas.paste(r, (0, y))
        y += r.height
    canvas.save(out_path)
    return out_path


def build(seg, sb, art, cast):
    sid = seg['id']
    plan = json.load(open(os.path.join(PROJ, 'quads', 'quads_plan.json'), encoding='utf-8'))
    panels = plan.get(sid) or [''] * 4
    chars = list(dict.fromkeys(sum([(c.get('characters') or []) for c in seg['cuts']], [])))
    chars = [c for c in chars if c in SHEET][:2] or ['C01']
    scene_key = seg.get('scene') or ('E01-S%d' % seg.get('sceneIndex', 1))
    sv = SCENE_VIEW.get(scene_key, 'S01')
    sc = next(s for s in art['scenes'] if s['id'] == sv)
    anchors = '；'.join('%s（%s）' % (a['name'], a['desc']) for a in sc.get('anchors', []))
    app = {c['name']: (c.get('persona') or {}).get('appearance', '') for c in cast['characters']}
    prop_ids = list(dict.fromkeys(sum([(c.get('props') or []) for c in seg['cuts']], [])))
    props = [p for p in art.get('props', []) if p['id'] in prop_ids]
    prop_txt = '；'.join('%s（%s）' % (p['name'], '，'.join(a['name'] for a in p.get('anchors', [])[:2])) for p in props)
    if len(chars) == 1:
        char_ref = '图2 上排是「%s」的角色定妆图（脸型、发型、服装、体态以上排为准）' % NAMES[chars[0]]
    else:
        char_ref = '图2 上排是从左到右横排的两位角色定妆图：左半是「%s」，右半是「%s」（各自的脸型、发型、服装以图2上排对应位置为准）' % (NAMES[chars[0]], NAMES[chars[1]])
    prop_imgs = []
    prop_names = []
    pdir = os.path.join(PROJ, 'props')
    if os.path.isdir(pdir):
        for pid in prop_ids:
            for f in sorted(os.listdir(pdir)):
                if f.startswith(pid + '_') and f.endswith('.png'):
                    prop_imgs.append(os.path.join(pdir, f))
                    prop_names.append(next((p['name'] for p in art.get('props', []) if p['id'] == pid), pid))
                    break
    if prop_imgs:
        char_ref += '；图2 下排是道具设定图，从左到右依次为：' + '、'.join(prop_names) + '（造型与材质以下排为准）'
    char_desc = '；'.join('%s：%s' % (NAMES[c], app.get(NAMES[c], '')[:100]) for c in chars)
    prompt = (
        "图1 是场景参考图（%s）。该场景的核心元素：%s。\n"
        "%s。人物特征：%s。\n"
        "请以图1的空间环境与图2的角色形象为准，生成一张 16:9 横版四宫格分镜图：严格 2x2 布局，从左到右、从上到下依次为 P01（左上）→P02（右上）→P03（左下）→P04（右下），四格大小完全一致，格与格之间用细黑线分隔。\n"
        "P01：%s\nP02：%s\nP03：%s\nP04：%s\n"
        "道具：%s。\n"
        "四格必须是 4 个彼此独立的镜头，每格是一幅完整独立的画面：四格里至少出现远景(或全景)、特写、中景三种明显不同的景别，机位与人物朝向各不相同，用景别和机位变化体现运镜与情绪推进（如 拉远显孤立、推近显震惊）。"
        "人物站位必须合理且前后一致：%s。"
        "严禁把同一张画面从中间切开/拼成连续大图当两格用，相邻两格之间不能出现背景或墙面跨格延续；每格四周有清晰黑色分隔线。\n"
        "整体风格统一：%s 全片统一在黄昏昏暗暖橙余晖与冷灰阴影中。主次分明、焦点清晰，背景弱于人物。\n"
        "画面内不要出现任何文字、编号（不要 P01/P02 等字样）、字母、水印、字幕、标签。"
    ) % (sc['name'], anchors, char_ref, char_desc,
         panels[0] if len(panels) > 0 else '', panels[1] if len(panels) > 1 else '',
         panels[2] if len(panels) > 2 else '', panels[3] if len(panels) > 3 else '',
         (prop_txt + '（造型以图2下排设定图为准；剧情没写到的道具不要出现）') if prop_imgs else (prop_txt or '无'),
         seg.get('blocking', '（见各格描述）'), STYLE)
    # 参考图文件
    scene_img = os.path.join(PROJ, 'sceneviews', '%s_front.png' % sv)
    char_imgs = [os.path.join(PROJ, 'charrefs', 'sheet%02d.png' % SHEET[c]) for c in chars]
    os.makedirs(OUT, exist_ok=True)
    tmp_char = os.path.join(OUT, '_%s_board.png' % sid)
    if prop_imgs:
        board([char_imgs, prop_imgs], tmp_char)
    else:
        stitch(char_imgs, tmp_char)
    up1 = h3lib._upload(scene_img, 'qref_%s_scene.png' % sid)
    up2 = h3lib._upload(tmp_char, 'qref_%s_board.png' % sid)
    return prompt, up1, up2


def run(seg, sb, art, cast, force=False):
    sid = seg['id']
    out = os.path.join(OUT, sid + '.png')
    if os.path.exists(out) and os.path.getsize(out) > 100000 and not force:
        print('[skip]', sid, flush=True)
        return
    prompt, up1, up2 = build(seg, sb, art, cast)
    t = json.loads(json.dumps(TPL))
    t['72']['inputs']['image'] = up1
    t['171']['inputs']['image'] = up2
    t['119']['inputs']['prompt'] = prompt
    t['53']['inputs']['seed'] = 930000 + int(sid.split('-')[1]) * 37
    t['167']['inputs']['filename_prefix'] = 'v6quadref/' + sid
    t['177']['inputs']['aspect_ratio'] = '16:9 (Widescreen)'
    t['177']['inputs']['megapixels'] = 1.4
    t0 = time.time()
    pid = h3lib.submit(t)
    item = h3lib.wait(pid, timeout=2400)
    fs = h3lib.output_files(item)
    if not fs:
        raise RuntimeError('no output ' + sid)
    p = h3lib.fetch_output(fs[0], OUT, sid + '.png')
    print('[ok]', sid, round(time.time() - t0, 1), 's ->', p, flush=True)


if __name__ == '__main__':
    sb = json.load(open(os.path.join(PROJ, 'storyboard', '第九特区-storyboard.json'), encoding='utf-8'))
    art = json.load(open(os.path.join(PROJ, 'art', '第九特区-art.json'), encoding='utf-8'))
    cast = json.load(open(os.path.join(PROJ, 'characters', '第九特区-cast.json'), encoding='utf-8'))
    only = None
    force = '--force' in sys.argv
    for a in sys.argv[1:]:
        if not a.startswith('--'):
            only = a.split(',')
    for seg in sb['episodes'][0]['segments']:
        if only and seg['id'] not in only:
            continue
        try:
            run(seg, sb, art, cast, force)
        except Exception as e:
            print('[FAIL]', seg['id'], repr(e)[:200], flush=True)
    print('done quad_ref')
