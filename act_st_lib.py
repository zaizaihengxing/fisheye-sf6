# -*- coding: utf-8 -*-
"""act_st 语义表访问层（L0-2 识别层兜底）。

`act_st` 是采集自带的**状态类编码**。语义由 `_build_act_st_semantics.py`
从采集**两遍数据派生**得出，每条都带可复算判据与规则编号；判据不达标的一律
「待确认」。本模块只读表，不重新推导。

**用法定位**：`action_lib`（独立表，不依赖具体采集）优先；`action_lib` 判不出时
才用本表兜底。这样避免「用同一份采集派生、又用同一份采集验证」的循环。

**红线**：识别层，不参与帧数判定。

    import act_st_lib as asl
    asl.kind_of(32, 'p1')      # -> ('受击/倒地', 'R1 ...', '强证据', True)
    asl.coarse('受击硬直')      # -> '不可动'
    asl.throw_frames(rows)     # -> 投技事件（成对同步起点）
"""
import json
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_DATA = os.path.join(_HERE, 'data')

# 状态类 → 局面归类用的粗类
_COARSE = {
    '受击/倒地': '不可动', '受击硬直': '不可动', '倒地/起身': '不可动',
    '成对同步/被动方': '不可动', 'KO演出': '不可动',
    '攻击': '攻击', '成对同步/主动方': '攻击',
    '防御': '防御',
    '站立': '中立', '蹲': '中立', '移动': '中立', '跳跃': '中立',
    '空中': '中立', '落地': '中立', '中立': '中立',
    '成对同步/演出': '演出', '胜利待机': '演出',
    '待确认': '待确认',
}

_cache = {}


def load():
    if _cache:
        return _cache
    p = os.path.join(_DATA, 'act_st_semantics.json')
    if not os.path.exists(p):
        _cache['data'] = {'meta': {}, 'entries': {}}
        _cache['missing'] = True
        return _cache
    with open(p, encoding='utf-8') as f:
        _cache['data'] = json.load(f)
    _cache['missing'] = False
    return _cache


def kind_of(act_st, side=None):
    """返回 (状态类, 规则, 可信度, 双边是否一致)。表里没有返回 (None, None, None, None)。

    side 给了就取该侧条目；不给则两侧都取，**一致才返回**，不一致返回 ('待确认', ...)。
    """
    d = load()['data']['entries']
    if side is not None:
        e = d.get('%s|%s' % (side, act_st))
        if not e:
            return None, None, None, None
        return e['kind'], e['rule'], e['trust'], e.get('cross_side_agree')
    e1, e2 = d.get('p1|%s' % act_st), d.get('p2|%s' % act_st)
    if e1 and e2:
        if e1['kind'] == e2['kind']:
            return e1['kind'], e1['rule'], e1['trust'], True
        return ('待确认',
                '双边冲突：p1=%s（%s）/ p2=%s（%s）' % (e1['kind'], e1['rule'], e2['kind'], e2['rule']),
                '双边冲突', False)
    e = e1 or e2
    if not e:
        return None, None, None, None
    return e['kind'], e['rule'], e['trust'], e.get('cross_side_agree')


def coarse(kind):
    """状态类 → 粗类（不可动 / 攻击 / 防御 / 中立 / 演出 / 待确认）。"""
    return _COARSE.get(kind, '待确认')


def entry(act_st, side):
    d = load()['data']['entries']
    return d.get('%s|%s' % (side, act_st))


def conflicts():
    """双边结论冲突的 act_st 列表（act_st 理应是全局编码，冲突需人工复核）。"""
    return load()['data'].get('meta', {}).get('cross_side_conflicts', [])


def coverage_by_frames():
    """按侧帧数统计各状态类占比（含待确认）。"""
    from collections import Counter
    c = Counter()
    for e in load()['data']['entries'].values():
        c[e['kind']] += e['evidence']['n']
    tot = sum(c.values()) or 1
    return {'total_side_frames': tot,
            'counts': dict(c.most_common()),
            'ratio': {k: round(v / tot, 4) for k, v in c.most_common()}}


def throw_events(rows, result_check=None):
    """从逐帧采集里抽**投技事件**（成对同步状态起点）。

    判据：某一帧「一方 act_st=主动方、另一方 act_st=被动方」首次同时成立。
    事件窗口 = 该成对状态（含「成对同步/演出」）持续的那一段；伤害只在这个窗口内算，
    避免把后续无关伤害算进来。

    返回 [{'frame', 'thrower', 'victim', 'pair', 'catch_flag', 'run_frames',
           'sync_frames', 'damage', 'outcome'}]

    `catch_flag` 只作**佐证**（实测：6/6 置位帧都是主动方起点帧），不作判据，
    因为它置位后**锁存**（实测最长连续 1533 帧，覆盖 53 个动作号），不是逐帧状态。
    """
    d = load()['data']['entries']
    active = {e['side']: e['act_st'] for e in d.values() if e['kind'] == '成对同步/主动方'}
    passive = {e['side']: e['act_st'] for e in d.values() if e['kind'] == '成对同步/被动方'}
    show = {e['side']: e['act_st'] for e in d.values() if e['kind'] == '成对同步/演出'}
    if not active or not passive:
        return []
    other = {'p1': 'p2', 'p2': 'p1'}
    in_pair = {'p1': {active.get('p1'), show.get('p1')} - {None},
               'p2': {active.get('p2'), show.get('p2')} - {None}}
    in_pair_vic = {'p1': {passive.get('p1'), show.get('p1')} - {None},
                   'p2': {passive.get('p2'), show.get('p2')} - {None}}

    ev = []
    prev_on = False
    n = len(rows)
    for i, r in enumerate(rows):
        on, thrower, victim = False, None, None
        for side in ('p1', 'p2'):
            o = other[side]
            if (r.get('%s_act_st' % side) == active.get(side)
                    and r.get('%s_act_st' % o) == passive.get(o)):
                on, thrower, victim = True, side, o
                break
        if on and not prev_on:
            pair = (r.get('%s_action' % thrower), r.get('%s_action' % victim))
            run = 0
            sync = 0
            v0 = r.get('%s_vital_new' % victim)
            dmg = 0
            j = i
            while j < n:
                rj = rows[j]
                if (rj.get('%s_act_st' % thrower) not in in_pair[thrower]
                        or rj.get('%s_act_st' % victim) not in in_pair_vic[victim]):
                    break
                run += 1
                if rj.get('%s_aframe' % thrower) == rj.get('%s_aframe' % victim):
                    sync += 1
                v = rj.get('%s_vital_new' % victim)
                if v0 is not None and v is not None:
                    dmg = max(dmg, v0 - v)
                j += 1
            ev.append({'frame': i, 'thrower': thrower, 'victim': victim,
                       'pair': pair, 'catch_flag': bool(r.get('%s_catch_flag' % thrower)),
                       'run_frames': run, 'sync_frames': sync, 'damage': dmg,
                       'outcome': '命中' if dmg > 0 else '拆投/无伤害'})
        prev_on = on
    return ev



def limits():
    return [
        '语义为**单采集数据派生**（%s）；换对局需重新生成表。'
        % load()['data'].get('meta', {}).get('source_capture', '无'),
        'R8/R9/R11/R12 用的「对手掉血/被连」判据受对局强弱污染（输的一方整体掉血多），'
        '双边一致性校验只能部分发现（见 conflicts()）。',
        '**act_st 只作 action_lib 的兜底**，不覆盖 action_lib 已判出的状态类，避免循环验证。',
        '投技事件靠「主动方/被动方 act_st 成对」判定；`catch_flag` 只作佐证'
        '（实测置位后锁存，最长连续 1533 帧，不是逐帧状态）。',
    ]


if __name__ == '__main__':
    d = load()
    if d['missing']:
        print('act_st_semantics.json 不存在，先跑 _build_act_st_semantics.py')
    else:
        print('来源采集', d['data']['meta'].get('source_capture'))
        cov = coverage_by_frames()
        print('侧帧数', cov['total_side_frames'])
        for k, v in cov['ratio'].items():
            print('  %-16s %6d  %5.1f%%' % (k, cov['counts'][k], 100 * v))
        print()
        print('双边冲突：')
        for c in conflicts():
            print('  act_st=%s p1=%s(n=%d) / p2=%s(n=%d)' % (
                c['act_st'], c['p1'], c['n_p1'], c['p2'], c['n_p2']))
        print()
        for x in limits():
            print('限制：', x)
