# -*- coding: utf-8 -*-
"""赛前侦察：把这个对手喂过的回放累积成一张「他爱怎么动 + 怎么对策」的表。

地基是 habit_lib 跨场累积的 (对手, 局面) 选择分布——不是猜，样本越多越准。
每行带样本数与置信度（样本不足/倾向/癖），样本不足只记录不下结论。

    python scout_lib.py ken            # 看肯的侦察表
    python scout_lib.py ken --save     # 另存 报告/侦察_ken.md
    from scout_lib import sheet, render
"""
import io
import json
import os
import sys

import habit_lib
import counter_lib

HERE = os.path.dirname(os.path.abspath(__file__))

SITUATION_ZH = {
    'throw_mixup': '投择局面（你投/被拆）',
    'close_pressure': '贴身压制（距离 ≤ 0.9 米）',
    'my_blocked': '你出手被防后',
    'knockdown': '击倒起攻',
}
CHOICE_ZH = {
    'tech_delayed': '延迟拆投', 'tech_instant': '即时拆投', 'mash': '抢招',
    'block': '按住后退防守', 'block_late': '防晚', 'parry': '蓝防',
    'impact': '迸发', 'jump': '跳', 'reversal': '凹', 'multi': '多键',
}
_ORDER = ('throw_mixup', 'close_pressure', 'my_blocked', 'knockdown')


def _zh_name(opp):
    try:
        d = json.load(io.open(os.path.join(HERE, 'names-zh.json'), encoding='utf-8'))
        return d.get(opp) or opp
    except Exception:
        return opp


def known_opps():
    return sorted({o for (o, _sk) in habit_lib.load_store()})


def sheet(opp):
    """聚合该对手的跨场习惯 → 侦察数据；没数据返回 None。"""
    store = habit_lib.load_store()
    rows = {sk: r for (o, sk), r in store.items() if o == opp}
    if not rows:
        return None
    prof = {sk: {'dominant': r['dominant'], 'share': r['share'],
                 'confidence': r['confidence'], 'n': r['n']}
            for sk, r in rows.items()}
    advs = counter_lib.advise(prof, {})
    matches = max((r.get('matches') or 1) for r in rows.values())
    samples = sum(r['n'] for r in rows.values())
    return {'opp': opp, 'name': _zh_name(opp), 'rows': rows,
            'advice': advs, 'matches': matches, 'samples': samples}


def _dist(r):
    cats = r.get('cats') or {}
    n = r.get('n') or 1
    parts = sorted(cats.items(), key=lambda kv: -kv[1])
    return ' · '.join('%s %.0f%%' % (CHOICE_ZH.get(c, c), v * 100.0 / n) for c, v in parts)


def render(opp):
    s = sheet(opp)
    if not s:
        return ['（还没有 %s 的习惯数据——先把他的回放喂给鱼眼，打完自动累积）' % _zh_name(opp)]
    L = []
    L.append('# 赛前侦察：%s' % s['name'])
    L.append('')
    L.append('> 依据：你喂过的 **%d 场**回放累积、共 %d 个局面样本。不是猜，样本越多越准；置信度低的别全押。'
             % (s['matches'], s['samples']))
    L.append('')
    L.append('## 他在这些局面爱怎么动')
    L.append('')
    L.append('| 局面 | 样本 | 最爱 | 占比 | 置信 | 完整分布 |')
    L.append('|---|---:|---|---:|---|---|')
    for sk in _ORDER:
        r = s['rows'].get(sk)
        if not r:
            continue
        L.append('| %s | %d | %s | %.0f%% | %s | %s |' % (
            SITUATION_ZH.get(sk, sk), r['n'], CHOICE_ZH.get(r['dominant'], r['dominant']),
            r['share'] * 100, r['confidence'], _dist(r)))
    L.append('')
    L.append('## 对策（只给置信度够的，样本不足不下结论）')
    L.append('')
    if s['advice']:
        for a in s['advice']:
            L.append('- **%s**：%s' % (a['title'], a['phenomenon']))
            L.append('  - 练法：%s' % a['drill'])
            if a.get('payoff_note'):
                L.append('  - 收益口径：%s' % a['payoff_note'])
    else:
        L.append('（暂无置信度够的对策——多喂几场他的回放，「倾向」攒成「癖」再下结论）')
    L.append('')
    L.append('> 置信度口径：样本 ≥5 且占比 ≥60% 记「癖」；样本 ≥3 记「倾向」；否则「样本不足」。')
    return L


def save(opp, outdir=None):
    outdir = outdir or os.path.join(HERE, '报告')
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, '侦察_%s.md' % opp)
    io.open(path, 'w', encoding='utf-8').write('\n'.join(render(opp)) + '\n')
    return path


def main(argv):
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
    args = [a for a in argv if not a.startswith('--')]
    if not args:
        opps = known_opps()
        if not opps:
            print('还没有习惯数据。先喂回放：python _feed_replays.py')
            return 0
        print('已有侦察数据的对手：%s' % '、'.join(opps))
        print('用法：python scout_lib.py <对手> [--save]')
        return 0
    opp = args[0]
    print('\n'.join(render(opp)))
    if '--save' in argv:
        print('\n已存：%s' % save(opp))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))