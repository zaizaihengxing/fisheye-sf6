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
        rec = agg.setdefault(key, {'n': 0, 'dmg': 0, 'single': best.get('damage') or 0})
        rec['n'] += 1
        rec['dmg'] += (best.get('damage') or 0)
    out = [{'opp_move': k[0], 'my_move': k[1], 'count': v['n'], 'lost': v['dmg'],
            'single': v['single']}
           for k, v in agg.items()]
    out.sort(key=lambda x: -x['lost'])
    return out


_NORMALS = ('LP', 'MP', 'HP', 'LK', 'MK', 'HK')


def _norm_starter(s):
    """社区起手记法 → idmap 指令（只认普通技；冲刺/迸发/投等非单招起手返回 None，不硬配）。
    实证：社区 starter 用 '2+MK'/'LP'，idmap 用 '2MK'/'5LP'。"""
    s = (s or '').strip().upper().replace('+', '')
    if s in _NORMALS:
        return '5' + s
    if len(s) >= 3 and s[0] in '123456789' and s[1:] in _NORMALS:
        return s
    return None


def _route_for(my_cmd, char):
    """同起手的社区连段路线（只读本机缓存，不联网）；配不上就不给，不硬塞。"""
    want = _norm_starter(my_cmd)
    if not want:
        return None
    import community_lib
    doc = community_lib.load(char or 'cammy')
    if not doc:
        return None
    tags = community_lib.KIND_TAGS.get('punish', [])
    pool = [it for it in doc['items']
            if _norm_starter(it.get('starter')) == want and (it.get('damage') or 0) > 0]
    if not pool:
        return None
    pool.sort(key=lambda it: (0 if any(t in (it.get('tags') or []) for t in tags) else 1,
                              -(it.get('downloads') or 0)))
    return pool[0]


def _actual_punish(events, opp_cmd):
    """对手这招被防后、我确实还手的那些回合，实测平均拿到多少伤害（整段连段，到对手再行动为止）。
    返回 (平均伤害或 None, 样本数)。只统计实测命中伤害，不估。"""
    samples = []
    for e in events:
        if e['attacker'] == '我' or e['hit'] or e.get('cmd') != opp_cmd:
            continue
        ms = e.get('adv_measured')
        adv = ms if isinstance(ms, int) else e.get('adv_block')
        from punish_window import is_punishable
        ok, _best, _why = is_punishable(adv, e.get('dist'))
        if not ok:
            continue
        first = next((x for x in events if x['attacker'] == '我' and x['hit']
                      and e['frame'] < x['frame'] <= e['frame'] + 25), None)
        if not first:
            continue
        dmg = 0
        for x in events:
            if x['frame'] < first['frame']:
                continue
            if x['frame'] > first['frame'] and (x['attacker'] != '我' or not x['hit']):
                break
            if x['attacker'] == '我' and x['hit']:
                dmg += (x.get('damage') or 0)
        samples.append(dmg)
    if not samples:
        return None, 0
    return round(sum(samples) / len(samples)), len(samples)


def _dummy_for(opp):
    """对手角色的社区木人配置（只读本机缓存）；没有就不绑。"""
    if not opp:
        return None
    import dummy_lib
    got = dummy_lib.suggest('habit_exploit', n=1, char=opp)
    return got[0] if got else None


def _punish_route(events, opp_cmd, char):
    """确反窗口内、以普通技起手的社区连段路线里挑标称伤害最高的一条。
    返回 (route, 起手招 cmd)；配不上就 (None, None)，退回单招建议。只读本机缓存。"""
    from punish_calc import options
    from punish_window import _idmap
    e = next((x for x in events if x['attacker'] != '我' and not x['hit']
              and x.get('cmd') == opp_cmd), None)
    if not e:
        return None, None
    ms = e.get('adv_measured')
    adv = ms if isinstance(ms, int) else e.get('adv_block')
    if not isinstance(adv, int) or adv >= 0:
        return None, None
    window, dist = -adv, e.get('dist')
    moves = (_idmap().get(char or 'cammy') or {}).get('moves') or {}
    best = None
    for o in options(window) or []:
        cmd = o.get('cmd')
        if _norm_starter(cmd) is None or (o.get('damage') or 0) <= 0:
            continue
        rmax = ((moves.get(o.get('aid') or '') or {}).get('frame') or {}).get('range_max')
        if dist is not None:
            if rmax is None:
                if dist > 1.2:
                    continue
            elif dist > float(rmax) + 0.05:
                continue
        r = _route_for(cmd, char)
        if r and (best is None or (r.get('damage') or 0) > (best[0].get('damage') or 0)):
            best = (r, cmd)
    return best if best else (None, None)


def _route_note(route, my_cmd, single_damage, your_damage, your_n):
    """路线收益对比，数字一律带来源口径。"""
    if not route:
        return None
    if your_damage is not None:
        return ('你这场确反平均拿 %d 伤害（%d 次实测）；同起手社区路线『%s』标称 %d 伤害'
                '（作者 %s）——每次差 %d。' % (
                    your_damage, your_n, route['title'], route['damage'],
                    route['author'], route['damage'] - your_damage))
    return ('单招 %s 只有 %d 伤害（原生帧表）；同起手社区路线『%s』标称 %d 伤害'
            '（作者 %s）——大窗口走连段收益更高。' % (
                my_cmd, single_damage or 0, route['title'], route['damage'], route['author']))


def build(events, reactions, whiffs, kpi_row):
    """生成一条处方"""
    # 1) 漏确反
    missed = _missed_punishes(events)
    if missed and missed[0]['lost'] >= 300:
        m = missed[0]
        me = kpi_row.get('me') or 'cammy'
        your_damage, your_n = _actual_punish(events, m['opp_move'])
        route, starter = _punish_route(events, m['opp_move'], me)
        if route:
            drill = '训练房设「对手出 %s」→ 防住 → %s 起手，照『%s』路线接完（标称 %d 伤害，面板可一键装进训练房）' % (
                m['opp_move'], starter, route['title'], route['damage'])
        else:
            drill = '训练房设「对手出 %s」→ 防住 → 立刻按 %s' % (m['opp_move'], m['my_move'])
        return {
            'kind': 'punish',
            'phenomenon': '对手 %s 被防，你有 %d 次没还手（可确反）'
                          % (m['opp_move'], m['count']),
            'loss': m['lost'],
            'drill': drill,
            'your_damage': your_damage,
            'your_n': your_n,
            'route': route,
            'route_note': _route_note(route, starter or m['my_move'], m['single'], your_damage, your_n),
            'drill_combo_slug': route['slug'] if route else None,
            'drill_char': me,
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
        dummy = _dummy_for(kpi_row.get('opp'))
        drill = a['drill']
        if dummy:
            drill += '；或一键装社区木人配置『%s』（作者 %s）反复练' % (dummy['title'], dummy['author'])
        return {
            'kind': 'habit_exploit',
            'phenomenon': a['phenomenon'],
            'loss': None,
            'drill': drill,
            'dummy': dummy,
            'drill_dummy_id': dummy['id'] if dummy else None,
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
        dummy = _dummy_for(kpi_row.get('opp'))
        drill = '训练房设「对手固定出 %s」→ 只练看清起手后立刻按后' % top
        if dummy:
            drill += '；或一键装社区木人配置『%s』（作者 %s）反复练' % (dummy['title'], dummy['author'])
        return {
            'kind': 'late_block',
            'phenomenon': '被打 %d 次里有 %d 次是「按了防御但没赶上」（%d%%）'
                          % (total, late_n, int(late * 100)),
            'loss': None,
            'drill': drill,
            'dummy': dummy,
            'drill_dummy_id': dummy['id'] if dummy else None,
            'accept_metric': 'late_block_rate',
            'accept_text': '下次报告里防晚率低于 %d%%（本场 %d 次样本）' % (int(late * 100), total),
            'accept_target': round(late, 2),
        }

    # 4) 差合机会（只算实测漏掉的：挥空段结束后 10 帧内我没命中）
    from kpi_lib import whiff_stats
    from punish_window import is_punishable
    from timeline_lib import HUMAN_REACTION
    theirs = [w for w in whiffs if w['who'] != '我']
    good_n, _punished, missed_n = whiff_stats(events, whiffs)
    if good_n and missed_n > 0:
        good = [w for w in theirs if w['verdict'] == '可差合']
        w = good[0]
        me = kpi_row.get('me') or 'cammy'
        rec = w.get('recovery') or 0
        react_window = rec - HUMAN_REACTION
        ok, best, _why = is_punishable(-react_window, w.get('dist'))
        predict = False
        if not ok:
            ok, best, _why = is_punishable(-rec, w.get('dist'))
            predict = True
        route = None
        if ok and best:
            move = best.get('cmd')
            how = ('看清挥空再动，反应 %d 帧后还剩 %d 帧' % (HUMAN_REACTION, react_window)) if not predict \
                else ('窗口 %d 帧，要预判起手' % rec)
            drill = '训练房设「对手出 %s」→ 等他挥空 → %s 差合（%d 伤害，%s）' % (
                w['cmd'], move, best.get('damage') or 0, how)
            route = _route_for(move, me)
            if route:
                drill += '，照『%s』路线接完（面板可一键装进训练房）' % route['title']
        else:
            move = None
            drill = '训练房设「对手出 %s」→ 等他挥空 → 用你最快够得着的招差合（反应后窗口 %d 帧）' % (
                w['cmd'], react_window)
        return {
            'kind': 'whiff',
            'phenomenon': '对手挥空 %d 次、可差合 %d 次，你漏掉 %d 次（如 %s 收招 %d 帧）'
                          % (len(theirs), good_n, missed_n, w['cmd'], w['recovery']),
            'loss': None,
            'drill': drill,
            'route': route,
            'route_note': _route_note(route, move, (best or {}).get('damage'), None, 0) if route else None,
            'drill_combo_slug': route['slug'] if route else None,
            'drill_char': me,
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
