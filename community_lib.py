# -*- coding: utf-8 -*-
"""社区连段库接入（小吞全能训练MOD包 · sf6cm.sctrip.asia）。

活取活用：数据只缓存在本机 data/community_combos/（已 gitignore，永不入库），
每条保留作者署名与回链。帧数合法性验证未做的项一律标 ⏳，不许猜。

    python community_lib.py --char cammy --refresh     # 拉取/更新缓存
    python community_lib.py --char cammy --show        # 看缓存列表
    python community_lib.py --char cammy --verify      # 下载题目文件并校验
    python community_lib.py --char cammy --suggest punish   # 按处方类型荐连段
"""
import hashlib
import io
import json
import os
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(HERE, 'data', 'community_combos')
ART_DIR = os.path.join(CACHE_DIR, 'artifacts')
BASE = 'https://sf6cm.sctrip.asia'
UA = 'fisheye-sf6/0.1 (+https://github.com/zaizaihengxing/fisheye-sf6)'
PAGE_SIZE = 50  # 接口上限，超过返回 400
PAUSE = 0.4  # 好邻居：请求间隔

# 处方类型 → 社区标签（匹配不上就不荐，不硬塞）
KIND_TAGS = {
    'punish': ['确反', '打康'],
    'whiff': ['差合', '确反'],
    'habit_exploit': ['压制', '打投', '确反'],
    'late_block': ['压制', '确反'],
}


def _get(url):
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


def _cache_path(char, control):
    return os.path.join(CACHE_DIR, '%s_%s.json' % (control, char))


def refresh(char, control='classic'):
    items, page, total = [], 1, None
    while True:
        url = '%s/api/v1/library?controlType=%s&character=%s&pageSize=%d&page=%d' % (
            BASE, control, char, PAGE_SIZE, page)
        d = json.loads(_get(url))
        batch = d.get('items') or []
        total = d.get('total', total)
        items.extend(batch)
        if not batch or len(items) >= (total or 0):
            break
        page += 1
        time.sleep(PAUSE)
    norm = [_normalize(it) for it in items]
    os.makedirs(CACHE_DIR, exist_ok=True)
    doc = {'fetched_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'source': BASE,
           'char': char, 'control': control, 'total': total, 'items': norm}
    io.open(_cache_path(char, control), 'w', encoding='utf-8').write(
        json.dumps(doc, ensure_ascii=False, indent=1))
    return doc


def _normalize(it):
    sm = it.get('summaryMetadata') or {}
    art = it.get('artifact') or {}
    return {
        'id': it.get('id'),
        'slug': it.get('slug'),
        'title': it.get('title'),
        'author': (it.get('author') or {}).get('name'),
        'character': it.get('character'),
        'control': it.get('controlType'),
        'starter': sm.get('starter'),
        'steps': [s.get('notation') for s in (it.get('displaySteps') or [])],
        'damage': sm.get('damage'),
        'drive_bars': sm.get('driveCost'),
        'super_bars': sm.get('superCost'),
        'stars': sm.get('difficultyStars'),
        'tags': it.get('tags') or [],
        'game_version': sm.get('gameVersion'),
        'downloads': it.get('downloadCount'),
        'sha256': art.get('sha256'),
        'url': '%s/community/%s' % (BASE, it.get('slug')),
    }


def load(char, control='classic'):
    p = _cache_path(char, control)
    if not os.path.exists(p):
        return None
    return json.load(io.open(p, encoding='utf-8'))


def fetch_artifact(item):
    """下载逐帧题目文件，sha256 校验通过才落盘。"""
    b = _get('%s/api/v1/community/contents/%s/download' % (BASE, item['slug']))
    got = hashlib.sha256(b).hexdigest()
    if item.get('sha256') and got != item['sha256']:
        raise ValueError('sha256 不符：%s（期望 %s，实得 %s）' % (item['slug'], item['sha256'], got))
    os.makedirs(ART_DIR, exist_ok=True)
    p = os.path.join(ART_DIR, item['slug'] + '.json')
    io.open(p, 'w', encoding='utf-8').write(b.decode('utf-8'))
    return p


def verify(char, control='classic', limit=None):
    """能验的验（完整性/步数/伤害口径/动作ID覆盖），验不了的标 ⏳。"""
    import sf6db
    doc = load(char, control)
    if not doc:
        raise SystemExit('没有缓存，先跑 --refresh')
    out = []
    for it in doc['items'][:limit] if limit else doc['items']:
        r = {'title': it['title'], 'slug': it['slug'], 'checks': []}
        try:
            p = fetch_artifact(it)
            time.sleep(PAUSE)
            d = json.load(io.open(p, encoding='utf-8'))
            r['checks'].append('✅ sha256 完整性')
            n = len(d)
            ok = n == len(it['steps'])
            r['checks'].append(('✅' if ok else '❌') + ' 步数 %d/%d' % (n, len(it['steps'])))
            cs = (d[0].get('combo_stats') or {}) if n else {}
            ok = cs.get('damage') == it['damage']
            r['checks'].append(('✅' if ok else '❌') + ' 伤害口径 %s/%s' % (cs.get('damage'), it['damage']))
            ok = cs.get('drive_used') == (it['drive_bars'] or 0) * 10000
            r['checks'].append(('✅' if ok else '⚠') + ' 斗气消耗 %s/%s bars' % (cs.get('drive_used'), it['drive_bars']))
            known, unknown = 0, []
            for s in d:
                if sf6db.move(char, s.get('id')):
                    known += 1
                else:
                    unknown.append(s.get('id'))
            r['checks'].append('动作ID覆盖 %d/%d%s' % (known, n, ('（未知:%s）' % unknown) if unknown else ''))
            r['checks'].append('⏳ 帧数合法性（取消窗口/衔接）未查')
        except Exception as e:
            r['checks'].append('❌ %s' % e)
        out.append(r)
    return out


def suggest(char, kind=None, control='classic', n=1):
    doc = load(char, control)
    if not doc:
        return []
    tags = KIND_TAGS.get(kind or '', [])
    pool = [it for it in doc['items']
            if not tags or any(t in (it['tags'] or []) for t in tags)]
    pool.sort(key=lambda x: -(x['downloads'] or 0))
    return pool[:n]


def cite(it):
    return '『%s』（伤害 %s · 作者 %s · 小吞社区库 %s）' % (
        it['title'], it['damage'], it['author'], it['url'])


def main():
    # GBK 控制台不能把工具搞崩（同 lang.py 的教训）
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
    import argparse
    ap = argparse.ArgumentParser(description='社区连段库（小吞 sf6cm）本地接入')
    ap.add_argument('--char', required=True)
    ap.add_argument('--control', default='classic', choices=['classic', 'modern'])
    ap.add_argument('--refresh', action='store_true')
    ap.add_argument('--show', action='store_true')
    ap.add_argument('--verify', action='store_true')
    ap.add_argument('--limit', type=int, default=None)
    ap.add_argument('--suggest', metavar='KIND', default=None)
    a = ap.parse_args()
    if a.refresh:
        d = refresh(a.char, a.control)
        print('已缓存 %s/%s：%d 条（%s）' % (a.char, a.control, len(d['items']), d['fetched_at']))
    if a.show:
        d = load(a.char, a.control)
        if not d:
            raise SystemExit('没有缓存，先跑 --refresh')
        for it in d['items']:
            print('%s | %s | 伤害%s | %s星 | %s | 作者%s | 下载%s' % (
                it['slug'], it['title'], it['damage'], it['stars'],
                ','.join(it['tags']) or '-', it['author'], it['downloads']))
    if a.verify:
        for r in verify(a.char, a.control, a.limit):
            print('%s（%s）' % (r['title'], r['slug']))
            for c in r['checks']:
                print('  ' + c)
    if a.suggest:
        for it in suggest(a.char, a.suggest, a.control, n=3):
            print(cite(it))


if __name__ == '__main__':
    main()