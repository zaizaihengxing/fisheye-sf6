# -*- coding: utf-8 -*-
"""跨场 KPI：让「有没有变强」可量化。

每场报告生成时追加一行到 data/kpi.jsonl：
  日期 / 采集文件 / 交手数 / 我的出手、命中、被防
  对手出手、我防住、被打中
  可确反次数 / 实际确反次数 / 漏掉的次数 / 估计损失伤害
  被打归因（防晚/乱动/被压）
  对手挥空次数 / 我可差合次数

    python kpi_lib.py            # 看趋势
    python kpi_lib.py --json     # 原始数据
"""
import io
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
STORE = os.path.join(HERE, 'data', 'kpi.jsonl')


def _punish_options(window):
    try:
        from punish_calc import options
        return options(window) or []
    except Exception:
        return []


def whiff_stats(events, whiffs):
    """对手可差合挥空 → (机会数, 实际差合数, 漏掉数)。

    实际差合判据：挥空动作段结束后 10 帧内我命中对手。
    （timeline_lib 已把「动作段内有接触」的挥空排除，这里补测段尾之后的追击。）
    """
    theirs = [w for w in whiffs if w['who'] != '我']
    good = [w for w in theirs if w['verdict'] == '可差合']
    my_hit_frames = [e['frame'] for e in events
                     if e['attacker'] == '我' and e['hit'] and not e.get('is_throw')]
    punished = 0
    for w in good:
        end = w['frame'] + w.get('dur', 0)
        if any(w['frame'] < f <= end + 10 for f in my_hit_frames):
            punished += 1
    return len(good), punished, len(good) - punished


def compute(events, reactions, whiffs, head=None, rows=None):
    me_hits = [e for e in events if e['attacker'] == '我' and e['hit']]
    me_blocks = [e for e in events if e['attacker'] == '我' and not e['hit']]
    opp_hits = [e for e in events if e['attacker'] != '我' and e['hit']]
    opp_blocks = [e for e in events if e['attacker'] != '我' and not e['hit']]

    # 可确反：统一走 punish_window（距离 + 射程 + 起手）
    from punish_window import is_punishable, module_ok
    punishable = 0
    punished = 0
    lost_damage = 0
    for e in opp_blocks:
        ms = e.get('adv_measured')
        adv = ms if isinstance(ms, int) else e.get('adv_block')
        ok, best, _why = is_punishable(adv, e.get('dist'))
        if not ok:
            continue
        punishable += 1
        followed = any(x['attacker'] == '我' and e['frame'] < x['frame'] <= e['frame'] + 25
                       for x in events)
        if followed:
            punished += 1
        else:
            lost_damage += (best.get('damage') or 0)

    kinds = {}
    for r in (reactions or []):
        kinds[r['kind']] = kinds.get(r['kind'], 0) + 1

    theirs_whiff = [w for w in whiffs if w['who'] != '我']
    good_n, whiff_punished, whiff_missed = whiff_stats(events, whiffs)

    # 拆投博弈：对手在我出手时尝试拆投的次数 / 我确反到拆投的次数
    from habit_lib import reaction_cat
    tech_events = [e for e in events if e['attacker'] == '我'
                   and reaction_cat(e.get('def_option')) in ('tech_delayed', 'tech_instant')]
    tech_punished = 0
    for e in tech_events:
        if e['hit'] or any(x['attacker'] == '我' and x['hit']
                           and e['frame'] < x['frame'] <= e['frame'] + 25
                           for x in events):
            tech_punished += 1

    # 晃拆：对手拆投挥空前我拉后（诱拆）+ 拆后 30 帧内我命中（确反）
    shimmy_count = 0
    if rows:
        from timeline_lib import dir_of
        me_side = (head or {}).get('me_side') or 2
        for e in events:
            if e['attacker'] != '我' or not e.get('is_throw') or e['hit']:
                continue
            t = e['frame']
            hit_after = any(x['attacker'] == '我' and x['hit'] and t < x['frame'] <= t + 30
                            for x in events)
            if not hit_after:
                continue
            back_before = False
            for k in range(max(0, t - 15), t + 1):
                v = rows[k].get('p%d_pl_input_new' % me_side)
                if isinstance(v, int) and dir_of(v, me_side) in ('4', '1', '7'):
                    back_before = True
                    break
            if back_before:
                shimmy_count += 1

    blocked_by_cmd = {}
    for e in me_blocks:
        if e.get('cmd') and e['cmd'] != '?':
            blocked_by_cmd[e['cmd']] = blocked_by_cmd.get(e['cmd'], 0) + 1

    total_contacts = len(events)
    row = {
        'time': time.strftime('%Y-%m-%d %H:%M'),
        'match_id': (head or {}).get('match_id'),
        'capture': (head or {}).get('capture'),
        'me': (head or {}).get('me') or 'cammy',
        'opp': (head or {}).get('opp'),
        'p1': (head or {}).get('p1'),
        'online': (head or {}).get('online'),
        'contacts': total_contacts,
        'my_attacks': len(me_hits) + len(me_blocks),
        'my_hits': len(me_hits),
        'my_blocks': len(me_blocks),
        'opp_attacks': len(opp_hits) + len(opp_blocks),
        'i_blocks': len(opp_blocks),
        'i_get_hit': len(opp_hits),
        'punishable': punishable,
        'punished': punished,
        'missed': punishable - punished,
        'lost_damage': lost_damage,
        'reaction_kinds': kinds,
        'opp_whiffs': len(theirs_whiff),
        'my_punishable_whiffs': good_n,
        'my_whiff_punished': whiff_punished,
        'missed_whiffs': whiff_missed,
        'opp_tech_attempts': len(tech_events),
        'tech_punished': tech_punished,
        'shimmy_count': shimmy_count,
        'blocked_by_cmd': blocked_by_cmd,
    }
    # 派生率
    row['judge_ok'] = module_ok()          # 判据模块当时是否可用（坏行可剔除）
    row['punish_rate'] = round(punished / punishable, 2) if punishable else None
    row['late_block_rate'] = round(kinds.get('防晚了（按了防御但没赶上）', 0) /
                                   max(1, len(reactions or [])), 2) if reactions else None
    return row


def append(row):
    """按对局去重：同 match_id 只保留最新一行（重跑报告不算新的一场）。"""
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    rows = load()
    mid = row.get('match_id')
    if mid:
        rows = [r for r in rows if r.get('match_id') != mid]
    rows.append(row)
    with io.open(STORE, 'w', encoding='utf-8') as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')


def load():
    if not os.path.exists(STORE):
        return []
    out = []
    for line in io.open(STORE, encoding='utf-8', errors='ignore'):
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except Exception:
                pass
    return out


def render_trend(last=8):
    rows = load()
    if not rows:
        return ['（还没有跨场数据）']
    L = []
    L.append('| 时间 | 我方 | 对手 | 交手 | 可确反 | 实际确反 | 确反率 | 漏掉伤害 | 防晚率 | 挥空/可差合/漏差合 |')
    L.append('|---|---|---|---|---|---|---|---|---|---|')
    for r in rows[-last:]:
        bad = '' if r.get('judge_ok', True) else ' ⚠判据不可用'
        missed = r.get('missed_whiffs')
        whiff_col = '%d/%d/%s' % (r['opp_whiffs'], r['my_punishable_whiffs'],
                                  missed if missed is not None else '?')
        L.append('| %s | %s | %s | %d | %d | %d | %s | %d | %s | %s |' % (
            r['time'][5:], r.get('me') or '?', (r.get('opp') or '?') + bad, r['contacts'],
            r['punishable'], r['punished'],
            ('%d%%' % (r['punish_rate'] * 100)) if r.get('punish_rate') is not None else '—',
            r['lost_damage'],
            ('%d%%' % (r['late_block_rate'] * 100)) if r.get('late_block_rate') is not None else '—',
            whiff_col))
    # 趋势判断
    if len(rows) >= 3:
        recent = rows[-3:]
        pr = [r['punish_rate'] for r in recent if r.get('punish_rate') is not None]
        if len(pr) >= 2:
            trend = '上升' if pr[-1] > pr[0] else ('下降' if pr[-1] < pr[0] else '持平')
            L.append('')
            L.append('> 近 3 场确反率：%s（%s）' % (trend, ' → '.join('%.0f%%' % (x * 100) for x in pr)))
    return L


def main(argv):
    if '--json' in argv:
        print(json.dumps(load(), ensure_ascii=False, indent=1))
        return 0
    print('```')
    for line in render_trend():
        print(line)
    print('```')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
