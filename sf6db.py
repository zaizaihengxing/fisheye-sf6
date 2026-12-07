# -*- coding: utf-8 -*-
"""统一数据库访问层（唯一入口）。

主库 data/sf6db.json 由 _build_sf6db.py 合并生成：
  原生(对表校准) > 实测 > 帧表，全部带来源标注；含术语表/口径裁定/知识库/命中数据。

    import sf6db
    sf6db.move('cammy', 612)        -> 统一招式记录（frames/damage/range/hit_ids）
    sf6db.by_cmd('cammy', '5MK')    -> 同上，按招名
    sf6db.frames('cammy', 612)      -> 显示口径帧数（发生已+1，与游戏一致）
    sf6db.hit('cammy', 24)          -> 归一化命中数据
    sf6db.knowledge('倒地起攻库.md') -> 知识库条目
    sf6db.glossary() / caliber()    -> 术语表 / 游戏显示口径
    sf6db.idmap_compat()            -> 旧 idmap 结构（过渡期兼容）

格斗模型（habit/counter/mixup/punish/kpi/prescription）一律走本层，
不再直接读 idmap-master / actions_native / hitdata_lua / libdata。
"""
import io
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, 'data', 'sf6db.json')
_CACHE = {}


def load():
    if 'db' not in _CACHE:
        _CACHE['db'] = json.load(io.open(DB, encoding='utf-8'))
    return _CACHE['db']


def reload():
    _CACHE.clear()
    return load()


def chars():
    return load()['characters']


def move(char, aid):
    return (chars().get(char) or {}).get('moves', {}).get(str(aid).lstrip('A'))


def by_cmd(char, cmd):
    for m in (chars().get(char) or {}).get('moves', {}).values():
        if m.get('cmd') == cmd:
            return m
    return None


def frames(char, aid):
    m = move(char, aid)
    return (m or {}).get('frames') or {}


def hit_ids(char, aid):
    return frames(char, aid).get('hit_ids') or []


def hit(char, key):
    return (load()['hitdata'].get(char) or {}).get(str(key))


def knowledge(libname=None):
    k = load()['knowledge']
    return k.get(libname) if libname else k


def glossary():
    return load()['meta']['glossary']


def caliber():
    return load()['meta']['caliber']


def idmap_compat():
    """旧 idmap 结构视图（过渡期：未迁移消费方用）。"""
    if 'compat' not in _CACHE:
        out = {}
        for ch, c in chars().items():
            moves = {}
            for aid, m in c['moves'].items():
                f = m['frames']
                moves['A%s' % aid] = {
                    'command': m['cmd'], 'en': m.get('en'), 'name_ja': m.get('ja'),
                    'frame': {
                        'startup': f.get('startup'), 'active': f.get('active'),
                        'recovery': f.get('recovery'), 'total': f.get('total'),
                        'block': f.get('block'), 'hit': f.get('hit'),
                        'damage': m.get('damage'), 'range_max': m.get('range_max'),
                        'src': f.get('source'),
                    },
                    'attr': m.get('attr'),
                }
            out[ch] = {'moves': moves}
        _CACHE['compat'] = out
    return _CACHE['compat']


def main():
    import sys
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    db = load()
    meta = db['meta']
    print('```')
    print('sf6db v%s（%s）' % (meta['version'], meta['built']))
    print('角色 %d ｜ 命中数据 %s ｜ 知识库 %d 库' % (
        len(db['characters']),
        {k: len(v) for k, v in db['hitdata'].items()},
        len(db['knowledge'])))
    print('合并统计:', meta['stats'])
    print('来源优先级:', ' > '.join(meta['source_priority']))
    m = move('cammy', 612)
    if m:
        print('样例 5MK:', json.dumps(m['frames'], ensure_ascii=False)[:200])
    print('```')
    return 0


if __name__ == '__main__':
    import sys
    sys.exit(main())