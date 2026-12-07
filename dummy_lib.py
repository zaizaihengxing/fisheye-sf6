# -*- coding: utf-8 -*-
"""社区木人库接入（小吞全能训练MOD包 · sf6cm.sctrip.asia/dummies）。

活取活用：目录与配置只缓存在本机 data/community_dummies/（已 gitignore，永不入库），
每条保留作者署名与回链。官网不提供配置哈希，完整性靠 zip 校验 + schema 实测；
兼容性以配置文件实测为准——目录里的 recordedCount 与文件实际有效录像数不符（2026-12-07 实证）。

装进游戏后：训练房选对应木人角色 → 暂停菜单 → 木人库 → 切换配置 → 刷新配置列表，
对条目连续确认两次导入。需要小吞MOD v1.2.1+（SF6CCTrainingLibrary 模块），
旧版没有木人库，本模块检测到旧版会拒装并指路官网升级，不代改任何MOD文件。

    python dummy_lib.py --refresh            # 拉取/更新目录缓存
    python dummy_lib.py --show               # 看缓存列表
    python dummy_lib.py --install <配置ID>    # 一键装进游戏木人库配置目录
"""
import hashlib
import io
import json
import os
import re
import sys
import time
import zipfile

import community_lib
from community_lib import BASE, _get, _find_game

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(HERE, 'data', 'community_dummies')
CATALOG = os.path.join(CACHE_DIR, 'catalog.json')
ART_DIR = os.path.join(CACHE_DIR, 'artifacts')
UPGRADE_URL = BASE + '/#downloads'

# 以下边界实证自 MOD v1.2.1 的 SF6CCTrainingLibrary/TrainingSlotLayout.lua（2026-12-07）：
# 原生 8 栏；80 栏旧文件只要有效录像 ≤8 段会被自动折叠进 1-8 栏，超过则拒。
SCHEMA = 'sf6cc.training_setup.v2'
NATIVE_RECORDS = 8
NATIVE_REVERSALS = 10
MOD_MODULE_DIR = 'SF6CCTrainingLibrary'

# 处方类型 → 木人库标签（现库全部是 pressure；匹配不上就不荐，不硬塞）
KIND_TAGS = {
    'habit_exploit': ['pressure'],
    'late_block': ['pressure'],
}

# idmap 角色键 → 官网 characterId（实证：官网用 akuma/vega/chun-li，idmap 用 gouki_akuma/vega_mbison/chunli）
SITE_CHAR = {
    'gouki_akuma': 'akuma',
    'vega_mbison': 'vega',
    'chunli': 'chun-li',
}


def refresh():
    d = json.loads(_get(BASE + '/api/v1/dummies'))
    items = d.get('data') or []
    norm = [_normalize(it) for it in items]
    os.makedirs(CACHE_DIR, exist_ok=True)
    doc = {'fetched_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'source': BASE + '/dummies',
           'total': len(norm), 'items': norm}
    io.open(CATALOG, 'w', encoding='utf-8').write(
        json.dumps(doc, ensure_ascii=False, indent=1))
    return doc


def _normalize(it):
    tr = it.get('training') or {}
    return {
        'id': it.get('id'),
        'title': it.get('title'),
        'author': it.get('authorName'),
        'character': it.get('characterId'),
        'tags': it.get('tags') or [],
        'loads': it.get('loadCount'),
        'updated': time.strftime('%Y-%m-%d', time.localtime(it['updatedAt'])) if it.get('updatedAt') else '',
        # 目录口径仅供参考，兼容性以安装时文件实测为准
        'slots': tr.get('slotCount'),
        'recorded': tr.get('recordedCount'),
        'url': BASE + '/dummies',
    }


def load():
    if not os.path.exists(CATALOG):
        return None
    return json.load(io.open(CATALOG, encoding='utf-8'))


def fetch_config(item):
    """下载配置 zip，完整性与兼容性全查过才返回 (原始字节, 解析文档)。"""
    b = _get('%s/api/v1/dummies/%s/download?format=zip' % (BASE, item['id']))
    z = zipfile.ZipFile(io.BytesIO(b))
    if z.testzip() is not None:
        raise ValueError('zip 完整性校验失败：%s' % item['id'])
    names = z.namelist()
    want = 'reframework/data/SF6CC_TrainingConfigs/configs/%s.json' % item['id']
    if names != [want]:
        raise ValueError('zip 内容异常（期望单文件 %s，实得 %s），不装' % (want, names))
    raw = z.read(want)
    d = json.loads(raw)
    if d.get('schema') != SCHEMA:
        raise ValueError('schema 不符：%r（期望 %s），不装' % (d.get('schema'), SCHEMA))
    if d.get('source_player') != 'P2':
        raise ValueError('不是 P2 木人数据（source_player=%r），不装' % d.get('source_player'))
    fid = d.get('fighter_id')
    if not isinstance(fid, int) or fid <= 0:
        raise ValueError('配置缺少有效角色ID，不装')
    if not d.get('fighter_name'):
        raise ValueError('配置缺少角色名，不装')
    valid = sum(1 for s in d.get('slots') or [] if s.get('is_valid') is True)
    if valid > NATIVE_RECORDS:
        raise ValueError('此配置有 %d 段有效录像，超过现版MOD的 %d 栏上限，装进去也导不了，不装'
                         % (valid, NATIVE_RECORDS))
    for group in ('down', 'guard', 'damage'):
        entries = (d.get('reversals') or {}).get(group) or []
        for i, e in enumerate(entries, 1):
            rid = e.get('slot') or e.get('index') or i
            if i > NATIVE_REVERSALS or rid > NATIVE_REVERSALS:
                raise ValueError('反击设置 %s 组超过 %d 栏上限，不装' % (group, NATIVE_REVERSALS))
    os.makedirs(ART_DIR, exist_ok=True)
    open(os.path.join(ART_DIR, item['id'] + '.json'), 'wb').write(raw)
    return raw, d


def install(cfg_id, game_dir=None):
    """把社区木人配置原样装进游戏配置目录。

    只加 FISHEYE_ 前缀的新文件，不碰任何已有文件；字节级原样，
    作者署名/标题在文件里自带，另附 .source.txt 回链。
    """
    if not re.match(r'^[0-9a-f]{32}$', cfg_id or ''):
        raise ValueError('非法配置ID：%r' % cfg_id)
    doc = load()
    if not doc:
        raise SystemExit('没有缓存，先跑 --refresh')
    item = next((it for it in doc['items'] if it['id'] == cfg_id), None)
    if not item:
        raise SystemExit('缓存里没有 %s，先跑 --refresh 或 --show 核对' % cfg_id)
    game = game_dir or _find_game()
    if not game:
        raise SystemExit('找不到街霸6目录，用 --game-dir 指定')
    if not os.path.isdir(os.path.join(game, 'reframework', 'autorun', MOD_MODULE_DIR)):
        raise SystemExit('你装的小吞MOD还没有木人库模块（需要 v1.2.1+）。先去官网升级：%s '
                         '（官网安装助手或手动包均可；升级可保留现有 REFramework 与采集桥）。'
                         '鱼眼不代改你的MOD文件。' % UPGRADE_URL)
    raw, d = fetch_config(item)
    dest_dir = os.path.join(game, 'reframework', 'data', 'SF6CC_TrainingConfigs', 'configs')
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, 'FISHEYE_%s.json' % cfg_id)
    updated = False
    if os.path.exists(dest):
        if open(dest, 'rb').read() == raw:
            return {'dest': dest, 'title': item['title'], 'author': item['author'],
                    'url': item['url'], 'fighter': d.get('fighter_name'), 'changed': False}
        updated = True
    open(dest, 'wb').write(raw)
    io.open(dest + '.source.txt', 'w', encoding='utf-8').write(
        '鱼眼一键安装 · 内容原样来自吞金兽社区木人库（小吞和他的社区玩家）\n标题：%s\n作者：%s\n来源：%s\n'
        'sha256：%s\n安装时间：%s\n删除本 json 与本文本即可完全卸载。\n' % (
            item['title'], item['author'], item['url'],
            hashlib.sha256(raw).hexdigest(), time.strftime('%Y-%m-%d %H:%M:%S')))
    return {'dest': dest, 'title': item['title'], 'author': item['author'],
            'url': item['url'], 'fighter': d.get('fighter_name'),
            'changed': True, 'updated': updated}


def suggest(kind=None, n=1, char=None):
    doc = load()
    if not doc:
        return []
    tags = KIND_TAGS.get(kind or '', [])
    if not tags:
        return []
    want = SITE_CHAR.get(char, char) if char else None
    pool = [it for it in doc['items']
            if any(t in (it['tags'] or []) for t in tags)
            and (it.get('recorded') or 0) <= NATIVE_RECORDS
            and (want is None or it.get('character') == want)]
    pool.sort(key=lambda x: -(x['loads'] or 0))
    return pool[:n]


def cite(it):
    return '『%s』（木人 %s · 作者 %s · 小吞木人库 %s）' % (
        it['title'], it['character'], it['author'], it['url'])


def main():
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
    import argparse
    ap = argparse.ArgumentParser(description='社区木人库（小吞 sf6cm）本地接入')
    ap.add_argument('--refresh', action='store_true')
    ap.add_argument('--show', action='store_true')
    ap.add_argument('--install', metavar='ID', default=None)
    ap.add_argument('--game-dir', default=None)
    a = ap.parse_args()
    if a.refresh:
        d = refresh()
        print('已缓存木人库目录：%d 条（%s）' % (len(d['items']), d['fetched_at']))
    if a.show:
        d = load()
        if not d:
            raise SystemExit('没有缓存，先跑 --refresh')
        for it in d['items']:
            print('%s | %s | 木人%s | 作者%s | 载入%s' % (
                it['id'], it['title'], it['character'], it['author'], it['loads']))
    if a.install:
        r = install(a.install, a.game_dir)
        if not r['changed']:
            print('已装过，文件一致：%s' % r['dest'])
        else:
            print('%s「%s」（作者 %s · 木人 %s）' % (
                '已更新' if r.get('updated') else '已装进木人库',
                r['title'], r['author'], r['fighter']))
            print('  %s' % r['dest'])
            print('  来源：%s' % r['url'])
            print('  进训练房选木人 %s → 暂停菜单 → 木人库 → 切换配置 → 刷新配置列表，'
                  '对这条连续确认两次导入。' % r['fighter'])
            print('  注意：导入会替换当前录像和反击设置，未保存的内容先保存或另存。')


if __name__ == '__main__':
    main()