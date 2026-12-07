# -*- coding: utf-8 -*-
"""习惯聚合器：对手在特定局面下的防守选项分布（格斗模型决策层 v1）。

键 = (对手ID, 局面键)，跨场累积（设计约束：scouting 视图的地基）。
数据源：timeline_lib 事件的 def_option（输入位识别，已有能力）。

    from habit_lib import profile, merge_store, load_store
    profile(events, opp='ed')  -> {'局面键': {n, cats:{...}, dominant, confidence}}
    merge_store(profiles)      -> 累积进 data/habits.jsonl

置信度口径（不许猜）：
    n>=5 且占比>=0.6 → '癖'；n>=3 → '倾向'；否则 '样本不足'
局面键 v1（保守，只建有数据支撑的）：
    throw_mixup     投择局面（我投/被拆，无顿帧补扫检测）
    close_pressure  我出手且距离<=0.9m（贴身压制）
    my_blocked      我出手被防
    knockdown       击倒起攻（mixup_lib 记录，另行注入）
"""
import io
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
STORE = os.path.join(HERE, 'data', 'habits.jsonl')

TECH_CATS = ('延迟拆投', '拆投')


def reaction_cat(def_option):
    """def_option 字符串 → 类别。前缀匹配，未识别归 'other'（不猜）。"""
    s = def_option or ''
    if s.startswith('延迟拆投'):
        return 'tech_delayed'
    if s.startswith('拆投'):
        return 'tech_instant'
    if s.startswith('蓝防'):
        return 'parry'
    if s.startswith('迸发'):
        return 'impact'
    if s.startswith('跳'):
        return 'jump'
    if s.startswith('凹'):
        return 'reversal'
    if s.startswith('抢'):
        return 'mash'
    if s.startswith('按后防住'):
        return 'block'
    if s.startswith('按后'):
        return 'block_late'
    if s.startswith('多键'):
        return 'multi'
    if s.startswith('出招/收招中被打'):
        return 'stuck'
    if s.startswith('完全不动'):
        return 'none'
    return 'other'


def situation_key(e):
    if e['attacker'] != '我':
        return None
    if e.get('is_throw'):
        return 'throw_mixup'
    d = e.get('dist')
    if isinstance(d, (int, float)) and d <= 0.9:
        return 'close_pressure'
    if not e['hit']:
        return 'my_blocked'
    return None


def confidence(n, top_share):
    if n >= 5 and top_share >= 0.6:
        return '癖'
    if n >= 3:
        return '倾向'
    return '样本不足'


def profile(events, opp='?'):
    """单场画像：{局面键: {opp, n, cats, dominant, share, confidence}}"""
    agg = {}
    for e in events:
        sk = situation_key(e)
        if not sk:
            continue
        # stuck/none 不是防守选择，不进习惯统计（口径：只统计可选项）
        cat = reaction_cat(e.get('def_option'))
        if cat in ('stuck', 'none', 'other'):
            continue
        rec = agg.setdefault(sk, {'opp': opp, 'n': 0, 'cats': {}})
        rec['n'] += 1
        rec['cats'][cat] = rec['cats'].get(cat, 0) + 1
    out = {}
    for sk, rec in agg.items():
        cats = rec['cats']
        dom = max(cats, key=cats.get)
        share = cats[dom] / rec['n']
        out[sk] = {'opp': opp, 'n': rec['n'], 'cats': cats,
                   'dominant': dom, 'share': round(share, 2),
                   'confidence': confidence(rec['n'], share)}
    return out


def load_store():
    if not os.path.exists(STORE):
        return {}
    out = {}
    for line in io.open(STORE, encoding='utf-8', errors='ignore'):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
            out[(r['opp'], r['situation'])] = r
        except Exception:
            pass
    return out


def merge_store(profiles, match_id=None):
    """跨场累积：同 (opp, situation) 计数相加。同 match_id 重跑不重复计。"""
    store = load_store()
    for sk, p in profiles.items():
        key = (p['opp'], sk)
        old = store.get(key)
        if old and match_id and match_id in (old.get('match_ids') or []):
            continue
        if old:
            cats = dict(old.get('cats') or {})
            for c, n in p['cats'].items():
                cats[c] = cats.get(c, 0) + n
            n = old.get('n', 0) + p['n']
            mids = list(old.get('match_ids') or [])
        else:
            cats, n, mids = dict(p['cats']), p['n'], []
        if match_id:
            mids.append(match_id)
        dom = max(cats, key=cats.get)
        share = cats[dom] / n
        store[key] = {'opp': p['opp'], 'situation': sk, 'n': n, 'cats': cats,
                      'dominant': dom, 'share': round(share, 2),
                      'confidence': confidence(n, share),
                      'matches': len(mids) or 1, 'match_ids': mids}
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    with io.open(STORE, 'w', encoding='utf-8') as f:
        for r in store.values():
            f.write(json.dumps(r, ensure_ascii=False) + '\n')
    return store


def main():
    import sys
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    store = load_store()
    if not store:
        print('还没有习惯数据')
        return 0
    for (opp, sk), r in sorted(store.items()):
        print('%s @ %s: n=%d 主导=%s(%.0f%%) 置信=%s 分布=%s' % (
            opp, sk, r['n'], r['dominant'], r['share'] * 100,
            r['confidence'], r['cats']))
    return 0


if __name__ == '__main__':
    import sys
    sys.exit(main())