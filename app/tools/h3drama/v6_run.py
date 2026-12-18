# -*- coding: utf-8 -*-
"""v6 流水线（写实漫剧·专业流程版）

步骤:
  plan        LLM: 每段分镜 -> 四宫格 4 格钉点描述 (quads_plan.json)
  scenes      krea2 双采: 每场景 正/侧/远 三张无人空镜 (sceneviews/)
  quads       krea2 双采: 四宫格分镜图 (quads/<sid>.png)
  prompts     LLM: 四宫格+剧情 -> H3 图生视频提示词 + 首帧描述 (prompts_v6.json)
  firstframes 05 单图编辑(定妆图参考): 段首帧 9:16 (firstframes_v6/)
  spec        生成 h3 段 spec (segments/v6_segments_spec.json)
  video       H3 I2V -> clips_v6/
  assemble    clips_v6 -> out/final_v6.mp4

用法: python v6_run.py <stage> [ids] [--force]    (stage=all 顺序全跑)
"""
import json, os, re, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import h3lib
import v6_assets

PROJ = r'E:\AI\projects\h3drama\jiuqu-tequ\ep01_novel'
LLM = 'http://127.0.0.1:4000/v1/chat/completions'
LLM_KEY = 'sk-local-4000'
STYLE_TXT = '写实电影感，实拍电影剧照质感，末世废土冷灰调，黄昏昏暗暖橙余晖，电影级光影'
FORCE = '--force' in sys.argv


def llm(messages, model='pipe-brain', max_tokens=6000, temperature=0.5):
    chain = [model, model, 'pipe-fast', 'mm-m4', 'pipe-fast', 'mm-deepseek']
    for attempt in range(len(chain)):
        m = chain[attempt]
        body = json.dumps({'model': m, 'messages': messages, 'max_tokens': max_tokens, 'temperature': temperature}, ensure_ascii=False).encode()
        req = urllib.request.Request(LLM, data=body, headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + LLM_KEY})
        try:
            r = json.loads(urllib.request.urlopen(req, timeout=600).read().decode())
            c = r['choices'][0]['message'].get('content') or ''
            fin = r['choices'][0].get('finish_reason')
            if c.strip() and '{' in c:
                return c
            print('[warn] %s bad content len=%d finish=%s head=%r' % (m, len(c), fin, c[:160]), flush=True)
            last = c
        except Exception as e:
            print('[warn] llm err', e, flush=True)
            time.sleep(3)
    raise RuntimeError('llm failed')


def parse_json_block(text):
    m = re.search(r'```(?:json)?\s*(.*?)```', text, re.S)
    s = m.group(1) if m else text
    i, j = s.find('{'), s.rfind('}')
    frag = s[i:j + 1]
    try:
        return json.loads(frag)
    except Exception:
        frag2 = frag.replace('\u3000', ' ').replace('\n', ' ')
        try:
            return json.loads(frag2)
        except Exception:
            raise RuntimeError('bad json: ' + frag[:600])


def load_sb():
    return json.load(open(os.path.join(PROJ, 'storyboard', '第九特区-storyboard.json'), encoding='utf-8'))


def segs(sb):
    return sb['episodes'][0]['segments']


def stage_plan(only=None):
    sb = load_sb()
    out_path = os.path.join(PROJ, 'quads', 'quads_plan.json')
    plan = json.load(open(out_path, encoding='utf-8')) if os.path.exists(out_path) else {}
    cast = json.load(open(os.path.join(PROJ, 'characters', '第九特区-cast.json'), encoding='utf-8'))
    app = {c['name']: (c.get('persona') or {}).get('appearance', '') for c in cast['characters']}
    names = {'C01': '秦禹', 'C02': '小庄', 'C03': '光头壮汉', 'C04': '乞讨女人', 'C05': '灰袄老人', 'C06': '灰蓝头巾妇女', 'C07': '瘦小孩'}
    for seg in segs(sb):
        sid = seg['id']
        if only and sid not in only:
            continue
        if sid in plan and not FORCE:
            continue
        cuts_txt = '\n'.join('[%s|%ss|%s|%s] %s / 画面: %s / 机位: %s / 构图: %s / 视线: %s' % (
            c.get('size'), c.get('seconds'), c.get('camera'), ','.join(names.get(x, x) for x in (c.get('characters') or [])),
            c.get('shot'), c.get('frame'), c.get('cameraPosition'), c.get('composition'), c.get('eyeline')) for c in seg['cuts'])
        chars = ','.join(names.get(x, x) for x in dict.fromkeys(sum([(c.get('characters') or []) for c in seg['cuts']], [])))
        msg = [{'role': 'system', 'content': '你是漫剧分镜导演。只输出 JSON。'},
               {'role': 'user', 'content': (
                   '把下面这一段分镜剧情拆成「四宫格分镜图」的 4 格关键帧。四格 = 这一段图生视频(约 %s 秒)的 4 个关键时刻：'
                   'P01 起幅、P02 推进、P03 转折/峰值、P04 落幅。每格必须：一句具体可见的画面描述（景别+机位+主体动作+表情+人物在画面中的位置+环境）。'
                   '四格是同一段分镜的 4 个关键帧：景别要有明显变化（至少出现远景/全景、特写、中景三种），机位和人物朝向也要变；'
                   '人物站位前后一致、合理（按下方站位描述）；用景别/机位变化表达运镜与情绪推进；角色相貌服装全程一致。'
                   '不要两格构图雷同。风格：%s。人物：%s。\n'
                   '分镜：\n%s\n'
                   '段落站位：%s\n'
                   '输出 JSON: {"sid":"%s","panels":["P01:...","P02:...","P03:...","P04:..."]}\n'
                   '注意：不要在描述里写“P01”这样的标号（标号只作字段顺序），也不要写任何画面文字。'
               ) % (seg.get('seconds', sum(c.get('seconds', 0) for c in seg['cuts'])), STYLE_TXT, chars, cuts_txt, seg.get('blocking', ''), sid)}]
        try:
            r = parse_json_block(llm(msg, max_tokens=4000))
            panels = r['panels']
            assert len(panels) == 4, panels
            plan[sid] = [p.split(':', 1)[-1].strip() if p.startswith('P0') else p for p in panels]
            print('[plan]', sid, 'ok', flush=True)
            json.dump(plan, open(out_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        except Exception as e:
            print('[FAIL] plan', sid, repr(e)[:200], flush=True)
    json.dump(plan, open(out_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('plan ->', out_path)


def stage_scenes(only=None):
    art = json.load(open(os.path.join(PROJ, 'art', '第九特区-art.json'), encoding='utf-8'))
    for sc in art['scenes']:
        sid = sc['id']
        if only and sid not in only:
            continue
        try:
            v6_assets.scene_views(sid)
        except Exception as e:
            print('[FAIL] scene', sid, repr(e)[:200], flush=True)


def stage_quads(only=None):
    sb = load_sb()
    for seg in segs(sb):
        if only and seg['id'] not in only:
            continue
        try:
            v6_assets.quad(seg['id'])
        except Exception as e:
            print('[FAIL] quad', seg['id'], repr(e)[:200], flush=True)


def stage_prompts(only=None):
    sb = load_sb()
    out_path = os.path.join(PROJ, 'prompts_v6.json')
    res = json.load(open(out_path, encoding='utf-8')) if os.path.exists(out_path) else {}
    plan = json.load(open(os.path.join(PROJ, 'quads', 'quads_plan.json'), encoding='utf-8'))
    for seg in segs(sb):
        sid = seg['id']
        if only and sid not in only:
            continue
        if sid in res and not FORCE:
            continue
        panels = plan.get(sid, [])
        dur = sum(c.get('seconds', 0) for c in seg['cuts'])
        msg = [{'role': 'system', 'content': '你是 AI 漫剧的图生视频(t2v/i2v)提示词导演，只输出 JSON。'},
               {'role': 'user', 'content': (
                   '根据「四宫格分镜(4 个关键帧)」+ 原分镜内容，写出两样东西：\n'
                   '1) h3_prompt：MiniMax H3 图生视频提示词。格式：\n'
                   '   - 一行「图 1（首帧）对齐目标视频 0.00 秒处；…(如有多张参考图各对齐时刻)」\n'
                   '   - 「整体视听描述：」后用 [镜头 1] [镜头 2] … 按时间点写（如 于 00:02.000），镜头运动+景别+人物动作+表情+台词。\n'
                   '   - 台词用 <d>[Chinese] 台词</d> 包住，必须逐字沿用原分镜台词。\n'
                   '   - 「整体音景：」「非叙事配乐：无」结尾一行「画面中不出现任何文字、字幕、水印、Logo、商标。」\n'
                   '   - 风格必须是：%s。禁止出现“国漫/2D/二次元/动漫”等词。总时长约 %s 秒。\n'
                   '   - 四格钉点要体现在镜头的时间轴上（起幅→推进→峰值→落幅），可以一个镜头内用运镜+景别变化连接相邻钉点。\n'
                   '2) first_frame_prompt：首帧(9:16 竖屏)静态图的生成描述，用于把角色定妆图(参考图1)改成一帧电影剧照：写清有谁、在画面什么位置、做什么、表情、场景元素与时段、光线；写实电影感；画面里只允许出现设定里的这几位人物，不要多余的人；不要任何文字。\n\n'
                   '分镜原内容（含台词与音效，台词请沿用）：\n%s\n\n'
                   '段落站位：%s\n四宫格关键帧：\nP01 %s\nP02 %s\nP03 %s\nP04 %s\n\n'
                   '输出 JSON: {"sid":"%s","h3_prompt":"...","first_frame_prompt":"..."}'
               ) % (STYLE_TXT, dur, seg.get('h3Prompt', ''), seg.get('blocking', ''),
                    panels[0] if len(panels) > 0 else '', panels[1] if len(panels) > 1 else '',
                    panels[2] if len(panels) > 2 else '', panels[3] if len(panels) > 3 else '', sid)}]
        try:
            raw = llm(msg, max_tokens=12000)
            r = parse_json_block(raw)
            res[sid] = {'h3_prompt': r['h3_prompt'], 'first_frame_prompt': r['first_frame_prompt']}
            print('[prompts]', sid, 'ok', flush=True)
            json.dump(res, open(out_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        except Exception as e:
            print('[FAIL] prompts', sid, repr(e)[:200], flush=True)
    json.dump(res, open(out_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('prompts ->', out_path)


def stage_firstframes(only=None):
    """05 单图编辑(identity_edit)，参考=主角色定妆图 sheet，prompt 用 first_frame_prompt。"""
    import copy, shutil
    sb = load_sb()
    prom = json.load(open(os.path.join(PROJ, 'prompts_v6.json'), encoding='utf-8'))
    OUT = os.path.join(PROJ, 'firstframes_v6')
    os.makedirs(OUT, exist_ok=True)
    API05 = json.load(open(r'E:\AI\scratch\api05_single.json', encoding='utf-8'))
    INPUT_DIR = r'D:\ComfyUI\ComfyUI\input'
    SHEET = {'C01': 1, 'C02': 2, 'C03': 3, 'C04': 4, 'C05': 5, 'C06': 6, 'C07': 7}
    names = {'C01': '秦禹', 'C02': '小庄', 'C03': '光头壮汉', 'C04': '乞讨女人', 'C05': '灰袄老人', 'C06': '灰蓝头巾妇女', 'C07': '瘦小孩'}
    cast = json.load(open(os.path.join(PROJ, 'characters', '第九特区-cast.json'), encoding='utf-8'))
    app = {c['name']: (c.get('persona') or {}).get('appearance', '') for c in cast['characters']}
    for cid, i in SHEET.items():
        src = os.path.join(PROJ, 'charrefs', 'sheet%02d.png' % i)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(INPUT_DIR, 'v6_sheet%02d.png' % i))
    ANTI = '画面干净：不要出现任何文字、字母、数字、水印、logo、商标、标牌、字幕。'
    for seg in segs(sb):
        sid = seg['id']
        if only and sid not in only:
            continue
        out = os.path.join(OUT, sid + '.png')
        if os.path.exists(out) and os.path.getsize(out) > 100000 and not FORCE:
            print('[skip]', sid, flush=True)
            continue
        chars = seg['cuts'][0].get('characters') or ['C01']
        primary = 'C01' if 'C01' in chars else chars[0]
        pname = names.get(primary, primary)
        others = [c for c in dict.fromkeys(sum([(x.get('characters') or []) for x in seg['cuts']], [])) if c != primary]
        other_desc = '；'.join('%s：%s' % (names.get(c, c), (app.get(names.get(c, ''), '') or '')[:90]) for c in others)
        ffp = prom[sid]['first_frame_prompt']
        prompt = (
            "图1是「%s」的人物设定图（含正面/侧面/背面与面部特写）。以图1的长相、发型、服装为准，把它变成一张 9:16 竖屏电影剧照。\n"
            "画面里只允许出现一个「%s」，禁止出现两个或以上长得像图1的人。\n"
            "画面描述：%s\n"
            "%s"
            "要求：9:16 竖屏构图，%s。%s"
        ) % (pname, pname, ffp,
             ("其他人物（要与图1明显不同）：" + other_desc + "。\n") if other_desc else '',
             STYLE_TXT, ANTI)
        t = copy.deepcopy(API05)
        t['179']['inputs']['image'] = 'v6_sheet%02d.png' % SHEET.get(primary, 1)
        t['185']['inputs']['prompt'] = prompt
        t['188']['inputs']['seed'] = 910000 + int(sid.split('-')[1]) * 41
        t['189']['inputs']['filename_prefix'] = 'v6frames/' + sid
        t['192']['inputs']['width'] = 768
        t['192']['inputs']['height'] = 1376
        try:
            t0 = time.time()
            pid = h3lib.submit(t)
            item = h3lib.wait(pid, timeout=2400)
            fs = h3lib.output_files(item)
            if not fs:
                raise RuntimeError('no output ' + sid)
            p = h3lib.fetch_output(fs[0], OUT, sid + '.png')
            print('[ok]', sid, round(time.time() - t0, 1), 's ->', p, flush=True)
        except Exception as e:
            print('[FAIL] firstframe', sid, repr(e)[:200], flush=True)
            continue


def stage_spec():
    sb = load_sb()
    prom = json.load(open(os.path.join(PROJ, 'prompts_v6.json'), encoding='utf-8'))
    spec = []
    for i, seg in enumerate(segs(sb)):
        sid = seg['id']
        spec.append({'id': sid, 'scene': 'E01-S%d' % (seg.get('sceneIndex', 1)),
                     'seconds': float(sum(c.get('seconds', 0) for c in seg['cuts'])),
                     'size': [480, 864], 'seed': 880000 + i * 7,
                     'first': os.path.join(PROJ, 'firstframes_v6', sid + '.png'),
                     'prompt': prom[sid]['h3_prompt']})
    out = os.path.join(PROJ, 'segments', 'v6_segments_spec.json')
    json.dump(spec, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('spec ->', out)


def stage_video(only=None):
    """Ref2V：角色定妆图 + 场景图 + 提示词 -> clips_ref2v/<sid>.mp4"""
    import subprocess
    cmd = [sys.executable, os.path.join(HERE, 'h3_ref2v_run.py')]
    if only:
        cmd.append(','.join(only))
    if FORCE:
        cmd.append('--force')
    subprocess.run(cmd, check=True)


def stage_assemble():
    import assemble
    src = os.path.join(PROJ, 'clips_ref2v')
    if not os.path.isdir(src):
        src = os.path.join(PROJ, 'clips_v6')
    assemble.main(src, os.path.join(PROJ, 'out', 'final_v6.mp4'))


if __name__ == '__main__':
    stage = sys.argv[1]
    only = None
    for a in sys.argv[2:]:
        if not a.startswith('--'):
            only = a.split(',')
    fns = {'plan': stage_plan, 'scenes': stage_scenes, 'quads': stage_quads, 'prompts': stage_prompts,
           'firstframes': stage_firstframes, 'spec': stage_spec, 'video': stage_video}
    if stage == 'spec':
        stage_spec()
    elif stage == 'assemble':
        stage_assemble()
    elif stage == 'all':
        stage_plan(only); stage_scenes(only); stage_quads(only); stage_prompts(only)
        stage_spec(); stage_firstframes(only); stage_video(only); stage_assemble()
    else:
        fns[stage](only)
    print('done', stage)
