# -*- coding: utf-8 -*-
"""处方层：把一份采集变成「一条可执行的训练处方 + 一条验收线」。

设计原则（来自路线判断 §3.2）：
  每份报告只出 1 条处方，格式固定：
    现象 / 损失 / 处方（训练房怎么设）/ 验收（下次报告看哪个指标）

    from prescription_lib import build, record, evaluate
    p = build(events, reactions, whiffs, kpi_row)
    record(p)
    evaluate(kpi_row)   # 上一条处方是否达成

选择规则（按损失排序，只出一条）：
  1. 漏确反损失 >= 300          → 练确反
  2. 防晚率 >= 50%              → 练防御时机
  3. 对手挥空有可差合且我错过    → 练差合
  4. 以上都不满足               → 最危险的自招（被防最负且用的多）
"""
import io
import json
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
STORE = os.path.join(HERE, 'data', 'prescriptions.jsonl')


def _punished_followed(events, e):
    return any(x['attacker'] == '我' and e['frame'] < x['frame'] <= e['frame'] + 25
               for x in events)


def _move_name(aid, opp):
    """动作号 → 招名（对手 idmap）；查不到标「未知招式」，不给用户看原始动作号。"""
    try:
        idm = json.load(io.open(os.path.join(HERE, 'idmap-master.json'), encoding='utf-8'))
        moves = (idm.get(opp) or {}).get('moves') or {}
        for k, v in moves.items():
            try:
                if int(str(k).lstrip('A')) == aid:
                    return v.get('command') or '未知招式'
            except ValueError:
                continue
    except Exception:
        pass
    return '未知招式'


def _missed_punishes(events):
    """返回 [(对手招, 次数, 估计伤害, 最佳确反招)]，按伤害降序"""
    from punish_window import is_punishable
    agg = {}
    for e in events:
        if e['attacker'] == '我' or e['hit']:
            continue
        ms = e.get('adv_measured')
        adv = ms if isinstance(ms, int) else e.get('adv_block')
        ok, best, _why = is_punishable(adv, e.get('dist'))
        if not ok or _punished_followed(events, e):
            continue
        key = (e['cmd'], best.get('cmd'))
        rec = agg.setdefault(key, {'n': 0, 'dmg': 0})
        rec['n'] += 1
        rec['dmg'] += (best.get('damage') or 0)
    out = [{'opp_move': k[0], 'my_move': k[1], 'count': v['n'], 'lost': v['dmg']}
           for k, v in agg.items()]
    out.sort(key=lambda x: -x['lost'])
    return out


def build(events, reactions, whiffs, kpi_row):
    """生成一条处方"""
    # 1) 漏确反
    missed = _missed_punishes(events)
    if missed and missed[0]['lost'] >= 300:
        m = missed[0]
        return {
            'kind': 'punish',
            'phenomenon': '对手 %s 被防，你有 %d 次没还手（可确反）'
                          % (m['opp_move'], m['count']),
            'loss': m['lost'],
            'drill': '训练房设「对手出 %s」→ 防住 → 立刻按 %s' % (m['opp_move'], m['my_move']),
            'accept_metric': 'punish_rate',
            'accept_text': '下次报告里「可确反 / 实际确反」不低于本场',
            'accept_target': kpi_row.get('punish_rate'),
        }

    # 2) 对手习惯 → 对策（格斗模型决策层 v1）
    import habit_lib
    import counter_lib
    prof = habit_lib.profile(events, opp=kpi_row.get('opp') or '?')
    advs = counter_lib.advise(prof, kpi_row)
    if advs:
        a = advs[0]
        return {
            'kind': 'habit_exploit',
            'phenomenon': a['phenomenon'],
            'loss': None,
            'drill': a['drill'],
            'accept_metric': a['accept_metric'],
            'accept_text': a['accept_text'],
            'accept_target': a['accept_target'],
        }

    # 3) 防晚（样本太少不判，避免 4 次里 4 次就下结论）
    late = (kpi_row.get('late_block_rate') or 0)
    late_n = (kpi_row.get('reaction_kinds') or {}).get('防晚了（按了防御但没赶上）', 0)
    total = sum((kpi_row.get('reaction_kinds') or {}).values()) or 0
    if late >= 0.5 and late_n >= 3 and total >= 5:
        # 用实际打中我的招来写处方（招名，不用动作号）
        from collections import Counter
        moves = Counter()
        for r in reactions:
            if '防晚' in r.get('kind', ''):
                moves[r.get('atk_action')] += 1
        top = '、'.join(_move_name(k, kpi_row.get('opp')) for k, _ in moves.most_common(2)) if moves else '对手的招'
        return {
            'kind': 'late_block',
            'phenomenon': '被打 %d 次里有 %d 次是「按了防御但没赶上」（%d%%）'
                          % (total, late_n, int(late * 100)),
            'loss': None,
            'drill': '训练房设「对手固定出 %s」→ 只练看清起手后立刻按后' % top,
            'accept_metric': 'late_block_rate',
            'accept_text': '下次报告里防晚率低于 %d%%（本场 %d 次样本）' % (int(late * 100), total),
            'accept_target': round(late, 2),
        }

    # 4) 差合机会（只算实测漏掉的：挥空段结束后 10 帧内我没命中）
    from kpi_lib import whiff_stats
    theirs = [w for w in whiffs if w['who'] != '我']
    good_n, _punished, missed_n = whiff_stats(events, whiffs)
    if good_n and missed_n > 0:
        good = [w for w in theirs if w['verdict'] == '可差合']
        w = good[0]
        return {
            'kind': 'whiff',
            'phenomenon': '对手挥空 %d 次、可差合 %d 次，你漏掉 %d 次（如 %s 收招 %d 帧）'
                          % (len(theirs), good_n, missed_n, w['cmd'], w['recovery']),
            'loss': None,
            'drill': '训练房设「对手出 %s」→ 等他挥空 → 用 5MK 或 2MP 差合' % w['cmd'],
            'accept_metric': 'missed_whiffs',
            'accept_text': '下次报告里「漏掉的差合」次数下降（本场 %d 次）' % missed_n,
            'accept_target': missed_n,
        }

    # 5) 最危险的自招
    danger = {}
    for e in events:
        if e['attacker'] != '我' or e['hit']:
            continue
        b = e.get('adv_block')
        if isinstance(b, int) and b < 0:
            rec = danger.setdefault(e['cmd'], {'n': 0, 'worst': 0})
            rec['n'] += 1
            rec['worst'] = min(rec['worst'], b)
    if danger:
        cmd, rec = min(danger.items(), key=lambda kv: (kv[1]['worst'], -kv[1]['n']))
        return {
            'kind': 'danger_move',
            'move': cmd,
            'phenomenon': '%s 被防 %+d 帧（本场被防 %d 次），是全表最吃亏的招'
                          % (cmd, rec['worst'], rec['n']),
            'loss': None,
            'drill': '训练房反复出 %s 并观察对手反击，改成被防安全的招' % cmd,
            'accept_metric': 'danger_count',
            'accept_text': '下次报告里 %s 被防次数下降' % cmd,
            'accept_target': rec['n'],
        }

    return None


def _rows():
    if not os.path.exists(STORE):
        return []
    rows = []
    for line in io.open(STORE, encoding='utf-8', errors='ignore'):
        line = line.strip()
        if line:
            try:
                rows.append(json.loads(line))
            except Exception:
                pass
    return rows


def _same_match(p, kpi_row):
    mid, cap = kpi_row.get('match_id'), kpi_row.get('capture')
    if mid and p.get('match_id') == mid:
        return True
    return bool(cap) and p.get('capture') == cap


def record(p, extra=None):
    """按对局去重：同一场重跑报告只保留最新处方。"""
    if not p:
        return
    row = dict(p)
    row['time'] = time.strftime('%Y-%m-%d %H:%M')
    if extra:
        row.update(extra)
    rows = _rows()
    mid, cap = row.get('match_id'), row.get('capture')
    if mid or cap:
        rows = [r for r in rows
                if not ((mid and r.get('match_id') == mid)
                        or (cap and r.get('capture') == cap))]
    rows.append(row)
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    with io.open(STORE, 'w', encoding='utf-8') as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')


def last():
    rows = _rows()
    return rows[-1] if rows else None


def evaluate(kpi_row):
    """上一条处方（必须来自另一场）的验收结果"""
    p = None
    for r in reversed(_rows()):
        if not _same_match(r, kpi_row):
            p = r
            break
    if not p:
        return None
    metric = p.get('accept_metric')
    target = p.get('accept_target')
    if metric == 'danger_count':
        now = (kpi_row.get('blocked_by_cmd') or {}).get(p.get('move'), 0)
    else:
        now = kpi_row.get(metric)
    if now is None or target is None:
        return {'prescription': p, 'now': now, 'target': target, 'verdict': '无法比较（指标缺失）'}
    if metric in ('punish_rate', 'tech_punished', 'shimmy_count'):
        if now > target:
            verdict = '达成 ✅'
        elif now == target:
            verdict = '持平'
        else:
            verdict = '未达成 ❌'
    else:
        # 其余指标都是「越少越好」
        if now < target:
            verdict = '达成 ✅'
        elif now == target:
            verdict = '持平（没改善也没退步）'
        else:
            verdict = '未达成 ❌'
    return {'prescription': p, 'now': now, 'target': target, 'verdict': verdict}


def main(argv):
    p = last()
    if not p:
        print('还没有处方记录')
        return 0
    print('最近一条处方：')
    for k in ('time', 'kind', 'phenomenon', 'loss', 'drill', 'accept_text'):
        if p.get(k) is not None:
            print('  %-12s %s' % (k, p[k]))
    return 0


if __name__ == '__main__':
    import sys
    sys.exit(main(sys.argv[1:]))
