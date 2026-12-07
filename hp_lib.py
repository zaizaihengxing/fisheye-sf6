# -*- coding: utf-8 -*-
"""血量总账核对（从报告里挪出来的验证工具）。

    python hp_lib.py captures/auto1.jsonl

输出：
  我造成 / 我承受（血量差，精确）
  事件归因合计（接触事件累加）
  缺口明细（KO 清零 / 未归因）

报告里只写一个数，核对细节在这个命令里。
"""
import io
import json
import os
import sys


def load(path):
    rows = []
    for line in io.open(path, encoding='utf-8', errors='ignore'):
        line = line.strip()
        if not line.startswith('{') or '"head"' in line:
            continue
        try:
            rows.append(json.loads(line))
        except Exception:
            continue
    return rows


def totals(rows, me_side=2):
    """返回 {'dealt': 我造成, 'taken': 我承受}（血量差口径）"""
    opp_side = 3 - me_side

    def drop(side):
        key = 'p%d_vital_new' % side
        total = 0
        prev = None
        for r in rows:
            if any(r.get(k) in (None, -1) for k in ('p1_action', 'p2_action')):
                prev = None
                continue
            v = r.get(key)
            if not isinstance(v, int):
                continue
            if prev is not None and v < prev:
                total += prev - v
            prev = v
        return total

    return {'dealt': drop(opp_side), 'taken': drop(me_side)}


def detail(path, me_side=2):
    rows = load(path)
    opp_side = 3 - me_side
    out = {'dealt': 0, 'taken': 0, 'ko_zero_dealt': 0, 'ko_zero_taken': 0,
           'events_dealt': 0, 'events_taken': 0, 'gaps': []}

    for side, tag in ((opp_side, 'dealt'), (me_side, 'taken')):
        key = 'p%d_vital_new' % side
        prev = None
        for i, r in enumerate(rows):
            if any(r.get(k) in (None, -1) for k in ('p1_action', 'p2_action')):
                prev = None
                continue
            v = r.get(key)
            if not isinstance(v, int):
                continue
            if prev is not None and v < prev:
                d = prev - v
                out[tag] += d
                hs = max([x for x in (r.get('p1_hit_stop'), r.get('p2_hit_stop'))
                          if isinstance(x, int)] or [0])
                if v == 0 and hs == 0:
                    out['ko_zero_' + tag] += d
                    out['gaps'].append({'side': side, 'frame': i, 'from': prev, 'to': v,
                                        'kind': 'KO 清零'})
            prev = v

    # 事件归因
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import timeline_lib
        a = timeline_lib.analyze(path)
        out['events_dealt'] = sum(e['damage'] for e in a['events']
                                  if e['attacker'] == '我' and e['hit'])
        out['events_taken'] = sum(e['damage'] for e in a['events']
                                  if e['attacker'] != '我' and e['hit'])
    except Exception as e:
        out['event_error'] = str(e)
    return out


def main(argv):
    path = argv[0] if argv else os.path.join('captures', 'auto1.jsonl')
    if not os.path.exists(path):
        print('文件不存在：%s' % path)
        return 1
    d = detail(path)
    print('```')
    print('血量总账   %s' % os.path.basename(path))
    print()
    print('%-10s %-10s %-12s %-12s' % ('', '我造成', '我承受', ''))
    print('血量差      %-10d %-12d' % (d['dealt'], d['taken']))
    print('事件归因    %-10d %-12d' % (d['events_dealt'], d['events_taken']))
    print('KO 清零     %-10d %-12d' % (d['ko_zero_dealt'], d['ko_zero_taken']))
    print()
    gap_d = d['dealt'] - d['events_dealt']
    gap_t = d['taken'] - d['events_taken']
    if gap_d or gap_t:
        print('缺口：造成 %+d、承受 %+d' % (gap_d, gap_t))
        if gap_d == d['ko_zero_dealt'] and gap_t == d['ko_zero_taken']:
            print('→ 缺口全部由 KO 清零解释，不是漏判')
        else:
            print('→ 有无法解释的部分，需查（可能是多段招未识别成新接触）')
    else:
        print('两个口径一致')
    if d['gaps']:
        print()
        print('KO 清零明细：')
        for g in d['gaps'][:6]:
            print('  帧%-6d P%d %d → %d' % (g['frame'], g['side'], g['from'], g['to']))
    print('```')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
