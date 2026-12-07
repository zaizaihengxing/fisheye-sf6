# -*- coding: utf-8 -*-
"""社区连段库接入（小吞全能训练MOD包 · sf6cm.sctrip.asia）。

活取活用：数据只缓存在本机 data/community_combos/（已 gitignore，永不入库），
每条保留作者署名与回链。帧数合法性验证未做的项一律标 ⏳，不许猜。

    python community_lib.py --char cammy --refresh     # 拉取/更新缓存
    python community_lib.py --char cammy --show        # 看缓存列表
    python community_lib.py --char cammy --verify      # 下载题目文件并校验
    python community_lib.py --char cammy --suggest punish   # 按处方类型荐连段
    python community_lib.py --char cammy --install content-97071af6  # 一键装进训练房
"""
import hashlib
import io
import json
import os
import re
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

# 系统动作ID → 操作（实证自社区题目文件 motion 字段，2026-12-07，非猜测）
SYSTEM_MOTIONS = {17: '66（前冲）', 500: 'RAW DR（裸斗气冲刺）',
                  501: 'DRC（冲刺取消）', 855: 'DI（斗气迸发）'}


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
    open(p, 'wb').write(b)  # 原样落盘，保证字节级一致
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
            known, empirical, unknown = 0, [], []
            for s in d:
                aid = s.get('id')
                if sf6db.move(char, aid):
                    known += 1
                elif aid in SYSTEM_MOTIONS or s.get('motion'):
                    empirical.append('%s=%s' % (aid, SYSTEM_MOTIONS.get(aid) or s.get('motion')))
                else:
                    unknown.append(aid)
            r['checks'].append('动作ID：库内 %d/%d，库外实证 %d%s%s' % (
                known, n, len(empirical),
                ('（%s）' % ', '.join(empirical)) if empirical else '',
                ('，❌未知:%s' % unknown) if unknown else ''))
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


GAME_CANDIDATES = [
    r'D:\Program Files (x86)\Steam\steamapps\common\Street Fighter 6',
    r'C:\Program Files (x86)\Steam\steamapps\common\Street Fighter 6',
    r'C:\Program Files\Steam\steamapps\common\Street Fighter 6',
]


def _find_game():
    for p in GAME_CANDIDATES:
        if os.path.exists(os.path.join(p, 'StreetFighter6.exe')):
            return p
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                           r'SOFTWARE\WOW6432Node\Valve\Steam')
        steam = winreg.QueryValueEx(k, 'InstallPath')[0]
        p = os.path.join(steam, 'steamapps', 'common', 'Street Fighter 6')
        if os.path.exists(os.path.join(p, 'StreetFighter6.exe')):
            return p
    except Exception:
        pass
    return None


def install(slug, char, control='classic', game_dir=None):
    """把社区题目文件原样装进小吞训练MOD的自定义连段目录。

    字节级原样（sha256 校验过），作者署名/标题在文件里自带；
    另附 .source.txt 回链。只加 FISHEYE_ 前缀的新文件，不碰任何已有文件。
    """
    if not re.match(r'^[A-Za-z0-9_-]+$', slug or ''):
        raise ValueError('非法 slug：%r' % slug)
    doc = load(char, control)
    if not doc:
        raise SystemExit('没有缓存，先跑 --refresh')
    item = next((it for it in doc['items'] if it['slug'] == slug), None)
    if not item:
        raise SystemExit('缓存里没有 %s，先跑 --refresh 或 --show 核对' % slug)
    art = fetch_artifact(item)
    raw = open(art, 'rb').read()
    steps = json.loads(raw)
    meta = (steps[0].get('_xt_meta') or {}) if steps else {}
    char_name = meta.get('character') or ''
    if not re.match(r'^[A-Za-z0-9_-]+$', char_name):
        raise ValueError('题目文件角色名异常：%r，不装' % char_name)
    if char_name.lower() != char.lower():
        raise ValueError('角色不符：题目是 %s，你要装到 %s，不装' % (char_name, char))
    game = game_dir or _find_game()
    if not game:
        raise SystemExit('找不到街霸6目录，用 --game-dir 指定')
    dest_dir = os.path.join(game, 'reframework', 'data',
                            'TrainingComboTrials_data', 'CustomCombos', char_name)
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, '%s_FISHEYE_%s.json' % (char_name, slug))
    updated = False
    if os.path.exists(dest):
        if open(dest, 'rb').read() == raw:
            return {'dest': dest, 'title': item['title'], 'author': item['author'],
                    'url': item['url'], 'changed': False}
        updated = True
    open(dest, 'wb').write(raw)
    io.open(dest + '.source.txt', 'w', encoding='utf-8').write(
        '鱼眼一键安装 · 内容原样来自吞金兽社区库（小吞和他的社区玩家）\n标题：%s\n作者：%s\n来源：%s\n'
        'sha256：%s\n安装时间：%s\n删除本 json 与本文本即可完全卸载。\n' % (
            item['title'], item['author'], item['url'],
            hashlib.sha256(raw).hexdigest(), time.strftime('%Y-%m-%d %H:%M:%S')))
    return {'dest': dest, 'title': item['title'], 'author': item['author'],
            'url': item['url'], 'changed': True, 'updated': updated}


def main():
    # GBK 控制台不能把工具搞崩（同 lang.py 的教训）
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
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
    ap.add_argument('--install', metavar='SLUG', default=None)
    ap.add_argument('--game-dir', default=None)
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
    if a.install:
        r = install(a.install, a.char, a.control, a.game_dir)
        if not r['changed']:
            print('已装过，文件一致：%s' % r['dest'])
        else:
            print('%s「%s」（作者 %s）' % ('已更新' if r.get('updated') else '已装进训练房',
                                          r['title'], r['author']))
            print('  %s' % r['dest'])
            print('  来源：%s' % r['url'])
            print('  进训练房 → 小吞连段试炼 → 自定义连段，选 [%s] 那条。' % r['title'])
            print('  ⏳ 旧版MOD会忽略题目里的木人环境设置（拆投/起身等），连段本身照常可练。')


if __name__ == '__main__':
    main()