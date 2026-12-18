# -*- coding: utf-8 -*-
"""v6 step1/2 资产图：场景多角度(正/侧/远，无人) + 四宫格分镜图（写实版母模板）。

用法: python v6_assets.py scene S01 [S02..]
      python v6_assets.py quad E01-02 [E01-04..]
"""
import json, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import h3lib

PROJ = r'E:\AI\projects\h3drama\jiuqu-tequ\ep01_novel'
TPL = json.load(open(os.path.join(HERE, 'templates', 'krea2_double_api.json'), encoding='utf-8'))

STYLE = ("写实电影感，实拍照片质感性，末世废土冷灰调，电影级光影，皮肤与布料纹理清晰。"
         "Photorealistic cinematic film still, wasteland, muted cold palette.")
NEG = "text, letters, watermark, logo, subtitles, cartoon, anime, 3d render, oversaturated, warped perspective, melted geometry"


def gen(prompt, out_path, seed, w=768, h=432):
    if os.path.exists(out_path) and os.path.getsize(out_path) > 100000 and not os.environ.get('V6_FORCE'):
        print('[skip]', out_path, flush=True)
        return out_path
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    t = json.loads(json.dumps(TPL))
    t['4']['inputs']['text'] = prompt + "\n\n不要出现文字、字母、数字、水印、logo、字幕。"
    t['6']['inputs']['width'] = w
    t['6']['inputs']['height'] = h
    t['7']['inputs']['noise_seed'] = seed
    t['9']['inputs']['noise_seed'] = seed
    t['11']['inputs']['filename_prefix'] = 'v6/' + os.path.splitext(os.path.basename(out_path))[0]
    t0 = time.time()
    pid = h3lib.submit(t)
    item = h3lib.wait(pid, timeout=2400)
    fs = h3lib.output_files(item)
    if not fs:
        raise RuntimeError('no output ' + out_path)
    p = h3lib.fetch_output(fs[0], os.path.dirname(out_path), os.path.basename(out_path))
    print('[ok]', round(time.time() - t0, 1), 's ->', p, flush=True)
    return p


def scene_views(sid):
    art = json.load(open(os.path.join(PROJ, 'art', '第九特区-art.json'), encoding='utf-8'))
    sc = next(s for s in art['scenes'] if s['id'] == sid)
    anchors = '；'.join('%s（%s）' % (a['name'], a['desc']) for a in sc['anchors'])
    light = ' '.join(l['prompt'] for l in sc.get('lighting', []))
    base = sc['image']['prompt']
    views = {
        'front': base,
        'side': base + " Camera turned 90 degrees to look along the lane from the side: the wall with the brick ledge on one side, the shuttered shop with the rusted sign on the other, the dark alley mouth at the far end. Same place, same dusk light. " + anchors,
        'far': "Wide establishing shot from a high vantage at the end of the same ruined street at dusk, whole lane visible: narrow muddy road, half-brick ledge along the left wall, rusted sheet-metal shop sign on the right, dark alley mouth, collapsing towers on the horizon. " + anchors,
    }
    out = []
    for i, (k, p) in enumerate(views.items()):
        prompt = (STYLE + ' ' + p + ' ' + light +
                  ' 画面中绝对不能出现任何人：没有行人、没有坐着的人、没有远处人影。招牌和墙面上没有任何文字、字迹、涂鸦、数字。'
                  ' Empty scene, absolutely no people, no figures anywhere. Signs and walls are blank, weathered, no writing or characters.')
        out.append(gen(prompt, os.path.join(PROJ, 'sceneviews', '%s_%s.png' % (sid, k)), 20263600 + hash(sid + k) % 1000 + i))
    return out


def quad(seg_id):
    sb = json.load(open(os.path.join(PROJ, 'storyboard', '第九特区-storyboard.json'), encoding='utf-8'))
    cast = json.load(open(os.path.join(PROJ, 'characters', '第九特区-cast.json'), encoding='utf-8'))
    art = json.load(open(os.path.join(PROJ, 'art', '第九特区-art.json'), encoding='utf-8'))
    seg = next(s for s in sb['episodes'][0]['segments'] if s['id'] == seg_id)
    cuts = seg['cuts']
    app = {c['name']: (c.get('persona') or {}).get('appearance', '') for c in cast['characters']}
    names = {'C01': '秦禹', 'C02': '小庄', 'C03': '光头壮汉', 'C04': '乞讨女人', 'C05': '灰袄老人', 'C06': '灰蓝头巾妇女', 'C07': '瘦小孩'}
    sc = art['scenes'][0]
    anchors = '；'.join('%s（%s）' % (a['name'], a['desc']) for a in sc['anchors'])

    # 4 格 = 每切取起/止两个钉点
    panels = []
    for c in cuts:
        fr = c['frame']
        size_cn = {'close': '特写', 'medium': '中景', 'wide': '全景', 'near': '近景'}.get(c.get('size', ''), c.get('size', ''))
        cs = c.get('characters') or []
        chars = '、'.join(names.get(x, x) for x in cs)
        panels.append('[%s] %s，人物：%s。%s（%s，%s）' % (size_cn, c.get('shot', fr), chars, fr, c.get('lens', ''), c.get('composition', '')))
    # 4 格 = 该段 4 个关键帧。1 切 → 起/推/峰/落；2 切 → 每切起+落；≥3 切 → 取前 4
    if len(panels) == 1:
        b = panels[0]
        panels = [b + '（起幅）', b + '（动作推进到一半）', b + '（情绪/动作峰值）', b + '（落幅）']
    elif len(panels) == 2:
        p0, p1 = panels
        panels = [p0 + '（起幅）', p0 + '（表情/动作达到峰值）', p1 + '（起幅，转入下一动作）', p1 + '（落幅，动作与情绪定格）']
    panels = panels[:4]
    # 手工精修的四格（逐段补，保证四格各有推进、不重复）
    OVERRIDE = {
        'E01-02': [
            '特写/近景：黄昏暗光下，乞讨女人蹲在左侧红砖墙根，低头死死盯着画面右下角递到面前的一小袋白米，眼睛猛地睁大，呼吸急促。',
            '特写：女人的脸占满画面，昏黄余光打在脸上，瞳孔收缩、嘴唇微张、呼吸急促，脸上是被震住的狂喜。',
            '中景：女人猛地转头朝向画面左后方巷口，张大嘴撕心裂肺地喊，脖子青筋暴起；画面右侧边缘可见递米的年轻人半身。',
            '中景略后拉：女人在画面中偏右，侧身朝左后方的巷口大喊，手臂抬起指向巷口；远处左后方昏暗巷口探出两个模糊的人影。',
        ],
    }
    plan_path = os.path.join(PROJ, 'quads', 'quads_plan.json')
    if os.path.exists(plan_path):
        plan = json.load(open(plan_path, encoding='utf-8'))
        if seg_id in plan:
            panels = plan[seg_id]
    if seg_id in OVERRIDE:
        panels = OVERRIDE[seg_id]

    ref_chars = '；'.join('%s：%s' % (names[c], app.get(names[c], '')[:120]) for c in dict.fromkeys(sum([(x.get('characters') or []) for x in cuts], [])))
    prompt = (
        "16:9 横版四宫格分镜图，严格 2x2 布局，从左到右、从上到下阅读，顺序为 P01（左上）→P02（右上）→P03（左下）→P04（右下）。"
        "四格大小完全一致，格与格之间超细 3px 黑色分隔线，无圆角，无装饰边框，无文字、无字幕、无标签。\n"
        "参考场景：%s 待规划区街道·黄昏。环境元素：%s。\n"
        "参考角色：%s。\n"
        "四宫格内容如下：\n"
        "P01：%s\nP02：%s\nP03：%s\nP04：%s\n"
        "四宫格之间用清晰的细黑线分隔，四格边界分明。全片统一在黄昏时分的昏暗暖橙余晖与冷灰阴影中，光线偏暗、氛围压抑。\n"
        "禁止在任何一格内出现 P01/P02/P03/P04 等编号、文字、字幕或标签，画面内不要任何文字。\n"
        "整体风格统一：%s 实拍电影剧照质感，写实质感，光影柔和，色彩统一，适合 AI 漫剧分镜与后续图生视频参考。\n"
        "重点控制：主次分明，焦点清晰，配角弱于主角，背景弱于人物；人物服装以大块面为主，不要密集细碎褶皱，不要高频纹理；背景只保留必要识别信息。"
        "不要文字、不要水印、不要标签。"
    ) % (sc['name'], anchors, ref_chars, panels[0], panels[1], panels[2], panels[3], STYLE)
    out = os.path.join(PROJ, 'quads', '%s.png' % seg_id)
    return gen(prompt, out, 20263700 + int(seg_id.split('-')[1]))


if __name__ == '__main__':
    mode = sys.argv[1]
    ids = sys.argv[2].split(',')
    for i in ids:
        if mode == 'scene':
            scene_views(i)
        elif mode == 'quad':
            quad(i)
    print('done', mode, ids)
