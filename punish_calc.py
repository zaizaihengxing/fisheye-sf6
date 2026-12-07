# -*- coding: utf-8 -*-
"""确反计算器：给定被防负帧，算出嘉米最该按什么。

    python punish_calc.py -12          # 被防 -12 帧能按什么
    python punish_calc.py --table      # 生成全角色可确反招式表

规则：
  窗口 = -onBlock
  可用招 = startup <= 窗口（留 0 帧容错，实际连段略保守）
  排序 = 伤害降序，同伤害取起手快的
"""
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
IDMAP = os.path.join(HERE, 'idmap-master.json')
OUTDIR = os.path.join(HERE, 'reports')
ME = 'cammy'


def load_moves(char):
    import sf6db
    out = []
    for aid, m in (sf6db.chars().get(char) or {}).get('moves', {}).items():
        f = m.get('frames') or {}
        out.append({
            'aid': 'A%s' % aid,
            'cmd': m.get('cmd'),
            'en': m.get('en') or '',
            'ja': m.get('ja') or '',
            'startup': f.get('startup'),
            'active': f.get('active'),
            'recovery': f.get('recovery'),
            'damage': m.get('damage'),
            'onBlock': f.get('block'),
        })
    return out


def options(window, moves=None):
    """窗口内嘉米能用的招，按伤害排序。"""
    moves = moves or load_moves(ME)
    out = []
    for mv in moves:
        s, d = mv['startup'], mv['damage']
        if not isinstance(s, int) or not isinstance(d, int):
            continue
        if s <= window:
            out.append(mv)
    out.sort(key=lambda x: (-(x['damage'] or 0), x['startup'] or 99))
    return out


def best(window, moves=None):
    o = options(window, moves)
    return o[0] if o else None


def main(argv):
    if not argv:
        print(__doc__)
        return 1
    if argv[0] == '--table':
        return table()

    window = -int(argv[0]) if argv[0].startswith('-') else int(argv[0])
    o = options(window)
    print('窗口 %d 帧，嘉米可用 %d 招：\n' % (window, len(o)))
    print('%-8s %-6s %-26s %6s %6s %6s' % ('动作', '指令', '名字', '起手', '伤害', '窗口余'))
    for mv in o[:12]:
        print('%-8s %-6s %-26s %6d %6d %6d'
              % (mv['aid'], mv['cmd'] or '', (mv['en'] or '')[:26],
                 mv['startup'], mv['damage'], window - mv['startup']))
    return 0


def table():
    m = json.load(io.open(IDMAP, encoding='utf-8'))
    my = load_moves(ME)
    lines = ['# 全角色「被防后该按什么」（嘉米视角）', '',
             '> 规则：窗口 = 对手该招的被防负帧；推荐 = 窗口内**单招**伤害最高、同伤害起手最快。',
             '> **距离未计入**：长手招远距离可能打不到。',
             '> **大窗口（≥16 帧）应该走连段**，单招不是最优，表里仅供参考。', '']
    total = 0
    for char in sorted(m):
        if char == ME:
            continue
        moves = load_moves(char)
        seen = set()
        punishable = []
        for x in moves:
            if not isinstance(x['onBlock'], int) or x['onBlock'] > -4:
                continue
            key = ((x['cmd'] or ''), x['onBlock'])
            if key in seen:
                continue
            seen.add(key)
            punishable.append(x)
        if not punishable:
            continue
        punishable.sort(key=lambda x: x['onBlock'])
        lines += ['## %s（%d 个可确反招）' % (char, len(punishable)), '',
                  '| 他的招 | 指令 | 被防 | 推荐反打 | 起手 | 伤害 |',
                  '|---|---|---:|---|---:|---:|']
        for mv in punishable:
            w = -mv['onBlock']
            b = best(w, my)
            lines.append('| %s | %s | %d | %s | %s | %s |'
                         % ((mv['en'] or mv['ja'] or mv['aid'])[:24],
                            mv['cmd'] or '', mv['onBlock'],
                            (b['en'] or b['cmd'] or b['aid'])[:24] if b else '—',
                            b['startup'] if b else '—',
                            b['damage'] if b else '—'))
            total += 1
        lines.append('')

    os.makedirs(OUTDIR, exist_ok=True)
    out = os.path.join(OUTDIR, '确反表_全角色.md')
    io.open(out, 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    print('已生成 %s' % out)
    print('覆盖 %d 个招式' % total)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
