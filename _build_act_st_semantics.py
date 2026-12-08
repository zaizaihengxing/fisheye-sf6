# -*- coding: utf-8 -*-
"""生成 act_st 语义表（数据派生 + 证据留痕，**不硬编码语义**）。

`act_st` 是采集自带的**状态类编码**。本脚本不猜它的含义，而是从采集里算出一组
**可复算的客观判据**，只有判据达标的才给状态类，并把这些判据原样写进表里。

## 两遍推导

第一遍（只用本 act_st 自身证据 + 动作号表）：

| 规则 | 判据 | 结论 |
|---|---|---|
| R1 | 对手 `combo_cnt>0` 占比 ≥ 0.90 | 受击/倒地 |
| R5 | 本方 `vital==0` 占比 ≥ 0.90 | KO演出 |
| R6 | 对手处于 KO演出 占比 ≥ 0.90 | 胜利待机 |
| R2 | 双方 `aframe` 同步率 ≥ 0.95 且对手 act_st 众数占比 ≥ 0.90 | 成对同步（再按掉血方向分主动/被动/演出） |
| R3 | 空中（`y≠0` 或 `pl_jump_st≠0`）占比 ≥ 0.80 | 空中 |
| R4 | `guard_st≠0` 占比 ≥ 0.50 | 防御 |
| R7 | `action_lib` 已知状态类占比 ≥ 0.80 | 取众数状态类 |
| R10 | 双方 60 帧内均无命中掉血、无顿帧、无空中、无防御、对手未连段 | 中立 |

第二遍（用第一遍的结论做交叉）：

| 规则 | 判据 | 结论 |
|---|---|---|
| R8 | 对手处于「受击/倒地」或「受击硬直」占比 ≥ 0.50 | 攻击 |
| R9 | 对手处于「攻击」占比 ≥ 0.40 且本方 60 帧内掉血占比 ≥ 0.30 | 受击硬直 |
| R11 | 有顿帧（`hit_stop≠0` 占比 > 0）且对手掉血占比 ≥ 0.30 且对手掉血 > 本方掉血 | 攻击（种子规则，破 R8↔R9 互锁） |
| R12 | 该 act_st 的帧里，前一帧本方处于「受击/倒地/受击硬直/成对同步被动方」占比 ≥ 0.50 | 倒地/起身 |
| R2b | 存在另一 act_st 被判为「成对同步/被动方」且其配对对象就是本 act_st | 成对同步/主动方 |

R8/R9/R11/R12/R2b 会**迭代到定点**（互相引用时最多 10 轮），避免两条互相卡死。

**红线**：本表是识别层，不参与帧数判定。判据不达标的一律「待确认」，不填猜测。

用法：
    python _build_act_st_semantics.py [capture.jsonl]
"""
import json
import os
import sys
from collections import Counter, defaultdict

import action_lib as al

_HERE = os.path.dirname(os.path.abspath(__file__))
_DATA = os.path.join(_HERE, 'data')
_DEFAULT_CAPTURE = os.path.join(_HERE, 'captures', 'auto_045905.jsonl')

TH = {
    'opp_combo': 0.90,     # R1 被连/倒地
    'sync': 0.95,          # R2 成对同步
    'opp_st_top': 0.90,    # R2 严格配对
    'air': 0.80,           # R3 空中
    'guard': 0.50,         # R4 防御
    'vital_zero': 0.90,    # R5 KO演出
    'opp_ko': 0.90,        # R6 胜利待机
    'known_kind': 0.80,    # R7 动作号交叉验证
    'opp_down': 0.50,      # R8 攻击
    'opp_attack': 0.40,    # R9 受击硬直
    'prev_down': 0.50,     # R12 倒地/起身
    'self_dmg': 0.30,      # R9 / R2 掉血方向
    'dmg': 0.30,           # R2 主动/被动
    'quiet': 0.10,         # R10 中立：掉血占比上限
}
LOOKAHEAD = 60    # 伤害前瞻窗口（帧）
HIT_DMG_MIN = 50  # 掉血 ≥ 该值才算命中（实测：中毒每帧掉 1）

def load_rows(path):
    head, rows = {}, []
    with open(path, encoding='utf-8') as f:
        for line in f:
            d = json.loads(line)
            if 'head' in d:
                head = d
            else:
                rows.append(d)
    return head, rows


def is_result(row):
    for side in ('p1', 'p2'):
        a = row.get('%s_action' % side)
        if a is not None and al._anum(a) in al.RESULT_IDLE:
            return True
    return False


def _dmg_series(rows, side):
    out, prev = [], None
    for r in rows:
        v = r.get('%s_vital_new' % side)
        d = (prev - v) if (prev is not None and v is not None) else 0
        prev = v
        out.append(d)
    return out


def build(path):
    head, rows = load_rows(path)
    n = len(rows)
    dmg = {s: _dmg_series(rows, s) for s in ('p1', 'p2')}
    chars = {'p1': head.get('p1'), 'p2': head.get('p2')}
    other = {'p1': 'p2', 'p2': 'p1'}

    def hits_within(side, i):
        for j in range(i, min(n, i + LOOKAHEAD)):
            if dmg[side][j] >= HIT_DMG_MIN:
                return True
        return False

    # KO 演出 act_st 预判（供 R6 用）
    ko_st = {}
    for side in ('p1', 'p2'):
        c, tot = Counter(), Counter()
        for r in rows:
            if is_result(r):
                continue
            st = r.get('%s_act_st' % side)
            tot[st] += 1
            if r.get('%s_vital_new' % side) == 0:
                c[st] += 1
        for st, t in tot.items():
            if t and c[st] / t >= TH['vital_zero']:
                ko_st.setdefault(side, set()).add(st)

    prof = defaultdict(lambda: {
        'n': 0, 'acts': Counter(), 'kinds': Counter(), 'opp_st': Counter(),
        'sync': 0, 'opp_combo': 0, 'air': 0, 'guard': 0, 'vital_zero': 0,
        'self_dmg': 0, 'opp_dmg': 0, 'opp_ko': 0, 'cf': 0, 'hs': 0,
    })
    for i, r in enumerate(rows):
        if is_result(r):
            continue
        for side in ('p1', 'p2'):
            o = other[side]
            st = r.get('%s_act_st' % side)
            p = prof[(side, st)]
            p['n'] += 1
            a = r.get('%s_action' % side)
            p['acts'][a] += 1
            p['kinds'][al.kind(chars[side], a)[0]] += 1
            p['opp_st'][r.get('%s_act_st' % o)] += 1
            p['sync'] += (r.get('%s_aframe' % side) == r.get('%s_aframe' % o))
            p['opp_combo'] += bool(r.get('%s_combo_cnt' % o))
            p['air'] += bool(r.get('%s_y' % side) or r.get('%s_pl_jump_st' % side))
            p['guard'] += bool(r.get('%s_guard_st' % side))
            p['vital_zero'] += (r.get('%s_vital_new' % side) == 0)
            p['cf'] += bool(r.get('%s_catch_flag' % side))
            p['hs'] += bool(r.get('%s_hit_stop' % side))
            p['self_dmg'] += hits_within(side, i)
            p['opp_dmg'] += hits_within(o, i)
            p['opp_ko'] += (r.get('%s_act_st' % o) in ko_st.get(o, set()))

    entries = {}
    for (side, st), p in prof.items():
        nn = p['n'] or 1
        top_st, top_cnt = (p['opp_st'].most_common(1)[0] if p['opp_st'] else (None, 0))
        ev = {
            'n': p['n'],
            'opp_combo_ratio': round(p['opp_combo'] / nn, 4),
            'sync_ratio': round(p['sync'] / nn, 4),
            'opp_st_top': top_st,
            'opp_st_top_ratio': round(top_cnt / nn, 4),
            'air_ratio': round(p['air'] / nn, 4),
            'guard_ratio': round(p['guard'] / nn, 4),
            'vital_zero_ratio': round(p['vital_zero'] / nn, 4),
            'self_dmg_ratio': round(p['self_dmg'] / nn, 4),
            'opp_dmg_ratio': round(p['opp_dmg'] / nn, 4),
            'opp_ko_ratio': round(p['opp_ko'] / nn, 4),
            'catch_flag_ratio': round(p['cf'] / nn, 4),
            'hitstop_ratio': round(p['hs'] / nn, 4),
            'known_kind_ratio': round(
                sum(v for k, v in p['kinds'].items() if k != '未知') / nn, 4),
            'kinds': dict(p['kinds'].most_common(5)),
            'top_actions': p['acts'].most_common(5),
            'n_distinct_actions': len(p['acts']),
        }
        entries['%s|%s' % (side, st)] = {
            'side': side, 'act_st': st, 'char': chars[side],
            'kind': '待确认', 'rule': None, 'trust': '判据不足', 'evidence': ev,
        }

    # ---------------- 第一遍 ----------------
    for e in entries.values():
        ev = e['evidence']
        if ev['opp_combo_ratio'] >= TH['opp_combo']:
            e.update(kind='受击/倒地', trust='强证据',
                     rule='R1 对手 combo_cnt>0 占比 %.3f ≥ %.2f' % (
                         ev['opp_combo_ratio'], TH['opp_combo']))
        elif ev['vital_zero_ratio'] >= TH['vital_zero']:
            e.update(kind='KO演出', trust='强证据',
                     rule='R5 本方 vital==0 占比 %.3f ≥ %.2f' % (
                         ev['vital_zero_ratio'], TH['vital_zero']))
        elif ev['opp_ko_ratio'] >= TH['opp_ko']:
            e.update(kind='胜利待机', trust='强证据',
                     rule='R6 对手处于 KO演出 占比 %.3f ≥ %.2f' % (
                         ev['opp_ko_ratio'], TH['opp_ko']))
        elif ev['sync_ratio'] >= TH['sync'] and ev['opp_st_top_ratio'] >= TH['opp_st_top']:
            if ev['opp_st_top'] == e['act_st']:
                e.update(kind='成对同步/演出', trust='强证据',
                         rule='R2 双方 aframe 同步 %.3f 且对手 act_st 唯一为自身(%s)' % (
                             ev['sync_ratio'], e['act_st']))
            elif ev['opp_dmg_ratio'] >= TH['dmg'] and ev['self_dmg_ratio'] < TH['dmg']:
                e.update(kind='成对同步/主动方', trust='强证据（配对+同步+伤害方向）',
                         rule=('R2 同步 %.3f、配对 act_st=%s 占比 %.3f；对手掉血 %.3f ≥ %.2f、'
                               '本方掉血 %.3f < %.2f → 主动方' % (
                                   ev['sync_ratio'], ev['opp_st_top'],
                                   ev['opp_st_top_ratio'], ev['opp_dmg_ratio'],
                                   TH['dmg'], ev['self_dmg_ratio'], TH['dmg'])))
            elif ev['self_dmg_ratio'] >= TH['dmg'] and ev['opp_dmg_ratio'] < TH['dmg']:
                e.update(kind='成对同步/被动方', trust='强证据（配对+同步+伤害方向）',
                         rule=('R2 同步 %.3f、配对 act_st=%s 占比 %.3f；本方掉血 %.3f ≥ %.2f、'
                               '对手掉血 %.3f < %.2f → 被动方' % (
                                   ev['sync_ratio'], ev['opp_st_top'],
                                   ev['opp_st_top_ratio'], ev['self_dmg_ratio'],
                                   TH['dmg'], ev['opp_dmg_ratio'], TH['dmg'])))
            else:
                e.update(kind='成对同步/角色未定', trust='配对+同步确证，角色待定',
                         rule=('R2 同步 %.3f、配对 act_st=%s 占比 %.3f；掉血方向判据不足'
                               '（本方 %.3f / 对手 %.3f）' % (
                                   ev['sync_ratio'], ev['opp_st_top'],
                                   ev['opp_st_top_ratio'], ev['self_dmg_ratio'],
                                   ev['opp_dmg_ratio'])))
        elif ev['air_ratio'] >= TH['air']:
            e.update(kind='空中', trust='强证据',
                     rule='R3 空中占比 %.3f ≥ %.2f' % (ev['air_ratio'], TH['air']))
        elif ev['guard_ratio'] >= TH['guard']:
            e.update(kind='防御', trust='强证据',
                     rule='R4 guard_st≠0 占比 %.3f ≥ %.2f' % (
                         ev['guard_ratio'], TH['guard']))
        elif ev['known_kind_ratio'] >= TH['known_kind']:
            top = max((k for k in ev['kinds'] if k != '未知'), key=lambda k: ev['kinds'][k])
            e.update(kind=top, trust='动作号交叉验证',
                     rule='R7 action_lib 已知状态类占比 %.3f ≥ %.2f（众数 %s）' % (
                         ev['known_kind_ratio'], TH['known_kind'], top))
        elif (ev['self_dmg_ratio'] < TH['quiet'] and ev['opp_dmg_ratio'] < TH['quiet']
              and ev['hitstop_ratio'] == 0 and ev['air_ratio'] == 0
              and ev['guard_ratio'] == 0 and ev['opp_combo_ratio'] == 0):
            e.update(kind='中立', trust='排除法（无伤害/无顿帧/无空中/无防御/未被连）',
                     rule=('R10 双方 60 帧内掉血占比均 < %.2f（本方 %.3f / 对手 %.3f），'
                           '且无顿帧/空中/防御/被连 → 中立（站立/蹲/移动，具体看动作号）' % (
                               TH['quiet'], ev['self_dmg_ratio'], ev['opp_dmg_ratio'])))

    # ---------------- 第二遍：定点迭代 ----------------
    DOWN_KINDS = {'受击/倒地', '受击硬直', '倒地/起身'}
    ATTACK_KINDS = {'攻击'}
    PASSIVE_KINDS = {'成对同步/被动方'}

    # 记录每个 (side, st) 的「前一帧本方 act_st」分布，供 R12 用
    prev_st = defaultdict(Counter)
    for i, r in enumerate(rows):
        if is_result(r) or i == 0 or is_result(rows[i - 1]):
            continue
        for side in ('p1', 'p2'):
            prev_st[(side, r.get('%s_act_st' % side))][
                rows[i - 1].get('%s_act_st' % side)] += 1

    kind_of = {(e['side'], e['act_st']): e['kind'] for e in entries.values()}
    for _round in range(10):
        changed = False
        for e in entries.values():
            if e['kind'] != '待确认':
                continue
            side, st = e['side'], e['act_st']
            ev = e['evidence']
            nn = ev['n'] or 1

            # R2b：被动方的配对对象 → 主动方
            if any(kind_of.get((side, s)) in PASSIVE_KINDS
                   and entries['%s|%s' % (side, s)]['evidence']['opp_st_top'] == st
                   for s in {x['act_st'] for x in entries.values() if x['side'] == side}):
                e.update(kind='成对同步/主动方', trust='强证据（被动方反向配对）',
                         rule=('R2b 本 act_st 是「成对同步/被动方」的配对对象'
                               '（对手 act_st=%s，同步 %.3f）→ 主动方' % (
                                   ev['opp_st_top'], ev['sync_ratio'])))
                changed = True
                continue

            # R11：顿帧 + 对手掉血为主 → 攻击（种子规则）
            if (ev['hitstop_ratio'] > 0 and ev['opp_dmg_ratio'] >= TH['dmg']
                    and ev['opp_dmg_ratio'] > ev['self_dmg_ratio']):
                e.update(kind='攻击', trust='顿帧+伤害方向',
                         rule=('R11 有顿帧（占比 %.3f）且对手 60 帧内掉血 %.3f ≥ %.2f '
                               '> 本方 %.3f → 攻击' % (
                                   ev['hitstop_ratio'], ev['opp_dmg_ratio'],
                                   TH['dmg'], ev['self_dmg_ratio'])))
                changed = True
                continue

            opp_counts = prof[(side, st)]['opp_st']
            opp_down = sum(c for s, c in opp_counts.items()
                           if kind_of.get((other[side], s)) in DOWN_KINDS)
            opp_atk = sum(c for s, c in opp_counts.items()
                          if kind_of.get((other[side], s)) in ATTACK_KINDS)
            ev['opp_down_ratio'] = round(opp_down / nn, 4)
            ev['opp_attack_ratio'] = round(opp_atk / nn, 4)

            # R8：对手处于不可动 → 攻击
            if opp_down / nn >= TH['opp_down']:
                e.update(kind='攻击', trust='对手状态交叉',
                         rule='R8 对手处于「受击/倒地|受击硬直|倒地/起身」占比 %.3f ≥ %.2f' % (
                             opp_down / nn, TH['opp_down']))
                changed = True
                continue

            # R9：对手在攻击且本方掉血 → 受击硬直
            if (opp_atk / nn >= TH['opp_attack']
                    and ev['self_dmg_ratio'] >= TH['self_dmg']):
                e.update(kind='受击硬直', trust='对手状态交叉',
                         rule=('R9 对手处于「攻击」占比 %.3f ≥ %.2f 且本方 60 帧内掉血占比 '
                               '%.3f ≥ %.2f' % (opp_atk / nn, TH['opp_attack'],
                                                ev['self_dmg_ratio'], TH['self_dmg'])))
                changed = True
                continue

            # R12：紧跟在不可动状态之后 → 倒地/起身
            pv = prev_st[(side, st)]
            pdown = sum(c for s, c in pv.items()
                        if kind_of.get((side, s)) in (DOWN_KINDS | PASSIVE_KINDS))
            ev['prev_down_ratio'] = round(pdown / nn, 4)
            if pdown / nn >= TH['prev_down']:
                e.update(kind='倒地/起身', trust='转移判据',
                         rule='R12 前一帧本方处于不可动/被投状态占比 %.3f ≥ %.2f' % (
                             pdown / nn, TH['prev_down']))
                changed = True
                continue

            kind_of[(side, st)] = e['kind']
        for e in entries.values():
            kind_of[(e['side'], e['act_st'])] = e['kind']
        if not changed:
            break

    for e in entries.values():
        if e['rule'] is None:
            e['rule'] = '全部判据不达标'

    # ---------------- 双边一致性校验 ----------------
    # act_st 理应是**全局编码**，同一 act_st 在 p1/p2 两侧应得出同一状态类。
    # 不一致说明该 act_st 是混合状态，或某条规则被对局强弱污染（如输的一方整体掉血多）。
    by_st = defaultdict(dict)
    for e in entries.values():
        by_st[e['act_st']][e['side']] = e
    conflicts = []
    for st, d in sorted(by_st.items(), key=lambda x: str(x[0])):
        if len(d) < 2:
            for e in d.values():
                e['cross_side'] = '单边（另一侧未出现）'
                e['cross_side_agree'] = None
            continue
        k1, k2 = d['p1']['kind'], d['p2']['kind']
        agree = (k1 == k2)
        for e in d.values():
            e['cross_side'] = 'p1=%s / p2=%s' % (k1, k2)
            e['cross_side_agree'] = agree
        if not agree:
            conflicts.append({'act_st': st, 'p1': k1, 'p2': k2,
                              'n_p1': d['p1']['evidence']['n'],
                              'n_p2': d['p2']['evidence']['n'],
                              'p1_rule': d['p1']['rule'], 'p2_rule': d['p2']['rule']})

    meta = {
        'source_capture': os.path.basename(path),
        'n_frames': n,
        'chars': chars,
        'thresholds': TH,
        'lookahead_frames': LOOKAHEAD,
        'hit_dmg_min': HIT_DMG_MIN,
        'note': ('act_st 语义为**两遍数据派生**：每条都带可复算判据与规则编号，'
                 '判据不达标一律「待确认」，不填猜测。本表是识别层，不参与帧数判定。'),
        'red_line': '帧数事实仍只认采集；本表只用于「这一帧在干什么」的标注。',
        'caveat': ('R8/R9/R11/R12 用的「对手掉血/被连」判据受对局强弱影响'
                   '（输的一方整体掉血多），单采集派生；换对局需重新生成本表。'),
        'cross_side_conflicts': conflicts,
        'cross_side_note': ('act_st 理应是全局编码，同一 act_st 两侧应同结论；'
                            '冲突项已列出，调用方应优先用 action_lib，'
                            'act_st 表只作动作号判不出时的兜底。'),
    }
    return {'meta': meta, 'entries': entries}


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else _DEFAULT_CAPTURE
    data = build(path)
    os.makedirs(_DATA, exist_ok=True)
    outp = os.path.join(_DATA, 'act_st_semantics.json')
    with open(outp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print('写出', outp, '条目', len(data['entries']))
    bykind = Counter(e['kind'] for e in data['entries'].values())
    print('按状态类', dict(bykind.most_common()))
    nfr = Counter()
    for e in data['entries'].values():
        nfr[e['kind']] += e['evidence']['n']
    tot = sum(nfr.values()) or 1
    print('按帧数', {k: '%d(%.1f%%)' % (v, 100.0 * v / tot) for k, v in nfr.most_common()})
    print('双边冲突 act_st:', [(c['act_st'], c['p1'], c['p2']) for c in data['meta']['cross_side_conflicts']])
    print()
    print('%-4s %-5s %-6s %-16s %s' % ('side', 'st', 'n', 'kind', 'rule'))
    for k, e in sorted(data['entries'].items(), key=lambda x: -x[1]['evidence']['n']):
        print('%-4s %-5s %-6d %-16s %s' % (
            e['side'], e['act_st'], e['evidence']['n'], e['kind'], e['rule'][:78]))


if __name__ == '__main__':
    main()
