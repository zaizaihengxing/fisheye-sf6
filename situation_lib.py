# -*- coding: utf-8 -*-
"""L1 逐帧局面状态机（v1）。

用采集 51 字段**逐帧**算「这一帧双方在干什么」「局面归谁」「相对帧数多少」，
事件不再是输入，而是状态机副产品（挥空 / 顿帧 / 收招中被打都不会漏）。

## 口径分层（红线）

- **事实层**：全部来自采集帧（`action` / `act_st` / `aframe` / `vital_new` /
  `guard_st` / `hit_stop` / `y` / `pl_jump_st` / `combo_cnt` / `x`）。
  **帧数事实只认采集。**
- **识别层**：`action_lib`（独立表，不依赖具体采集）优先；判不出时用
  `act_st_lib`（本采集两遍数据派生，带可复算判据）兜底。
- **推算层**：`frame_adv_lib` 的相对帧数是**推算值**，每个值带来源与可信度。
- **不静默丢帧**：判不出来的帧进「待确认」桶，单独报占比。
- **结算待机（412/413）不是对局帧**，必须先剔除，否则时间片会被污染。

## v1 相对 v0 的变化

1. `act_st` 兜底从「本模块内临时派生」换成 `act_st_lib` 的两遍派生表（待确认 41.7% → 见 `fmt`）。
2. 新增**相对帧数**（`frame_adv_lib`）：逐帧算双方剩余帧再相减。
3. 新增**投技事件**抽取（`act_st_lib.throw_events`）。
4. `catch_flag` 语义已查清：投技主动方置位标志，**置位后锁存**，只作佐证不作逐帧状态。
"""
import json
import os
from collections import Counter, defaultdict

import action_lib as al
import act_st_lib as asl
import frame_adv_lib as fa

_HERE = os.path.dirname(os.path.abspath(__file__))

# vital 下降 ≥ 该值才算「命中」。实测 auto_045905：对手是阿鬼，中毒持续伤害
# 每帧掉 1 点（1157 帧全是 1），真正命中掉血最小观测 75。
HIT_DMG_MIN = 50

# 中立状态（不构成压制/受击）
NEUTRAL = {'站立', '蹲', '移动', '跳跃', '空中', '落地', '中立'}
# 不可动状态
DOWN = {'受击', '受击/倒地', '受击硬直', '倒地/起身',
        '成对同步/被动方', 'KO演出'}


def load_capture(path):
    """读 jsonl 采集。返回 (head, rows)。"""
    head, rows = {}, []
    with open(path, encoding='utf-8') as f:
        for line in f:
            d = json.loads(line)
            if 'head' in d:
                head = d
            else:
                rows.append(d)
    return head, rows


def is_result_frame(row):
    """非对局帧（结算待机 / 开局待机）：任一方动作号落在 412/413/400/401。

    - 412/413 = 结算待机（有人掉血、时间进行中，见 `action_lib.RESULT_IDLE`）。
    - 400/401 = 开局待机（双方满血满时间，回合重置后的「准备」帧）。
    两者都不是真实对局，归「非对局」，不进局面统计。
    """
    for side in ('p1', 'p2'):
        a = row.get('%s_action' % side)
        if a is None:
            continue
        n = al._anum(a)
        if n in al.RESULT_IDLE or n in (400, 401):
            return True
    return False


def is_invalid_frame(row):
    """无效/非对局帧：双方动作号都无效（None 或 -1）。

    回放切换、战斗实例加载前后会出现大量这类帧，它们不是真实对局，
    却会落进「待确认」桶污染时间片占比。统一归为「非对局」，不进局面统计。
    """
    acts = [row.get('%s_action' % s) for s in ('p1', 'p2')]
    return all(a is None or a == -1 for a in acts)


def _field_state(row, side):
    """纯采集字段能直接定的事实（优先级最高，不依赖任何表）。"""
    return {
        'vital': row.get('%s_vital_new' % side),
        'guard': bool(row.get('%s_guard_st' % side)),
        'hitstop': bool(row.get('%s_hit_stop' % side)),
        'air': bool(row.get('%s_y' % side)) or bool(row.get('%s_pl_jump_st' % side)),
        'combo': row.get('%s_combo_cnt' % side) or 0,
        'act_st': row.get('%s_act_st' % side),
        'action': row.get('%s_action' % side),
        'aframe': row.get('%s_aframe' % side),
        'x': row.get('%s_x' % side),
        'catch_flag': bool(row.get('%s_catch_flag' % side)),
    }


# action_lib 里**不够确定**的状态类：命中就让它给 act_st 的结论让位。
# 「状态动画」= 判定框转存里有记录但全程无 hit 框（受击 / 倒地 / 过渡 / 防御都可能是），
# 单独用它判局面会把这些帧全丢进「待确认」。
VAGUE_KINDS = {'状态动画'}


def resolve_kind(char, side, f):
    """动作号 → 状态类。`action_lib` 优先，`act_st_lib` 兜底。

    **`act_st` 双边冲突项不采信**：`act_st` 理应是全局编码，同一 `act_st` 在 p1/p2
    两侧派生结论不一致时（见 `act_st_lib.conflicts()`），说明该 `act_st` 是混合状态
    或规则被对局强弱污染 → 一律回「未知」，不挑一边用。

    **`action_lib` 的模糊桶（「状态动画」）让位给 `act_st`**：该桶只说明「无 hit 框」，
    判不出是受击还是过渡；`act_st` 对这些帧有更具体的派生结论。

    返回 (状态类, 来源)。都不行返回 ('未知', 原因)。
    """
    if not char:
        # 没有角色名 → `action_lib` 整层不可用（它要按角色查表）。
        # 不抛异常，降级到 `act_st` 兜底，并在来源里写明跳过原因（不静默）。
        kd, src, nochar = '未知', '未提供角色名 → action_lib 整层跳过', True
    else:
        kd, src = al.kind(char, f['action'])
        nochar = False
    if kd != '未知' and kd not in VAGUE_KINDS:
        return kd, src

    k2, rule, trust, agree = asl.kind_of(f['act_st'], side)
    # `action_lib` 不可用时，把跳过原因带进后续来源串，避免「待确认」看起来像数据问题
    pre = '%s；' % src if nochar else ''
    if k2 is None:
        if kd != '未知':
            return kd, src
        return '未知', pre + 'action_lib 与 act_st 表都没有覆盖'
    if agree is False:
        # `action_lib` 给的是模糊桶（状态动画）时，act_st 若有明确 NEUTRAL 结论
        # （站立/蹲/移动/跳跃等），采信 act_st——模糊桶不该压过明确结论。
        if kd in VAGUE_KINDS and k2 in NEUTRAL:
            return k2, pre + 'act_st=%s 派生（%s｜%s；action_lib 状态动画让位）' % (
                f['act_st'], trust, rule)
        if kd != '未知':
            return kd, src
        return '未知', pre + 'act_st=%s 双边冲突，不采信（%s）' % (f['act_st'], rule)
    if k2 == '待确认':
        if kd != '未知':
            return kd, src
        return '未知', pre + 'act_st=%s 判据不足（%s）' % (f['act_st'], rule)
    return k2, pre + 'act_st=%s 派生（%s｜%s）' % (f['act_st'], trust, rule)




def build(rows, me='p1', opp='p2', me_char=None, opp_char=None, with_adv=True, head=None):
    """逐帧跑状态机。

    **角色名**：`me_char` / `opp_char` 显式传最稳。不传时从 `head`
    （`load_capture()` 的第一个返回值）取 `head[me]` / `head[opp]`。
    两者都拿不到 → `action_lib` 整层跳过、只用 `act_st` 兜底，
    并在 `meta['char_missing']` 里如实标出（**不静默降级**）。

    返回 {'frames': [...], 'meta': {...}, 'throws': [...], 'observed': {...}}
    每帧：{'me': {...}, 'opp': {...}, 'situation': str, 'gameplay': bool, 'adv': int|None}
    """
    if head:
        if me_char is None:
            me_char = head.get(me)
        if opp_char is None:
            opp_char = head.get(opp)
    other = {me: opp, opp: me}
    chars = {me: me_char, opp: opp_char}
    char_missing = [s for s in (me, opp) if not chars[s]]
    observed = {s: fa.observed_totals(rows, s) for s in (me, opp)} if with_adv else {}

    frames = []
    prev_vital = {me: None, opp: None}
    # 记录「本方最近一次被命中」：对手招式 + 实测掉血量，供 hitdata 硬直推算用
    last_hit = {me: None, opp: None}
    n_result = 0
    src_stat = {me: Counter(), opp: Counter()}
    for r in rows:
        gp = (not is_result_frame(r)) and (not is_invalid_frame(r))
        if not gp:
            n_result += 1
        st = {}
        for side in (me, opp):
            f = _field_state(r, side)
            drop = 0
            if prev_vital[side] is not None and f['vital'] is not None:
                drop = prev_vital[side] - f['vital']
            prev_vital[side] = f['vital']
            opp_combo = r.get('%s_combo_cnt' % other[side]) or 0

            if drop and drop >= HIT_DMG_MIN:
                last_hit[side] = {'action': r.get('%s_action' % other[side]),
                                  'damage': drop, 'frame': len(frames)}

            kd, src = resolve_kind(chars[side], side, f)
            src_stat[side]['action_lib' if src.startswith(('action_states', 'hit_intervals',
                                                          'states.json', 'action_index',
                                                          'sweep', 'idmap', '实测', '转存'))
                     else ('act_st' if src.startswith('act_st=') else '其他')] += 1

            # 采集字段覆盖：被连 / 命中 / 防御 / 空中 是事实，优先于动作号推断
            if kd == '结算待机':
                pass
            elif opp_combo:
                kd, src = '受击/倒地', '采集：对手 combo_cnt=%d>0（本方被连/倒地）' % opp_combo
            elif drop and drop >= HIT_DMG_MIN:
                kd, src = '受击', '采集：vital 下降 %d（≥%d 才算命中；小幅下降是中毒）' % (
                    drop, HIT_DMG_MIN)
            elif f['guard']:
                kd, src = '防御', '采集：guard_st 非 0'
            elif f['air'] and kd not in ('攻击',):
                kd, src = '空中', '采集：y≠0 或 pl_jump_st≠0'

            rec = {'kind': kd, 'src': src, 'hitstop': f['hitstop'],
                   'combo': f['combo'], 'opp_combo': opp_combo,
                   'action': f['action'], 'act_st': f['act_st'],
                   'aframe': f['aframe'], 'x': f['x'], 'vital': f['vital'],
                   'catch_flag': f['catch_flag']}
            if with_adv:
                rec['rem'] = _remaining(chars, side, other[side], f, kd,
                                        last_hit[side], observed[side])
            st[side] = rec
            # 回到可动状态就清掉「最近被命中」记录
            if kd in NEUTRAL:
                last_hit[side] = None

        fr = {'me': st[me], 'opp': st[opp], 'gameplay': gp,
              'situation': _situation(st[me], st[opp]) if gp else '非对局'}
        if with_adv:
            adv, basis = fa.advantage(st[me]['rem'], st[opp]['rem'])
            fr['adv'] = adv
            fr['adv_basis'] = basis
        frames.append(fr)


    return {'frames': frames,
            'meta': {'n_frames': len(rows), 'n_result': n_result,
                     'n_gameplay': len(rows) - n_result,
                     'me': me, 'opp': opp, 'me_char': me_char, 'opp_char': opp_char,
                     'char_missing': char_missing,
                     'kind_source': {s: dict(src_stat[s].most_common()) for s in (me, opp)}},
            'throws': asl.throw_events(rows) if gp_available(rows) else [],
            'observed': observed}


def _remaining(chars, side, other, f, kd, last_hit, observed):
    """某一方剩余帧。

    受击类状态优先用 **hitdata 实测硬直**（按实测掉血量匹配 hit_id），
    因为受击动作本身不在帧表里、采集里也几乎只测到下界；
    拿不到才退回「动作总帧 − aframe」。
    """
    if kd in DOWN and last_hit:
        r = fa.stun_remaining(chars[other], last_hit['action'],
                              last_hit['damage'], f['aframe'])
        if r:
            return r
    return fa.remaining(chars[side], f['action'], f['aframe'], kd, observed)


def gp_available(rows):
    return bool(rows)


def _situation(m, o):
    """局面归类（按双方状态类；具体帧数看 `adv`）。

    优先级：不可动 > 有利 > 被压 > 不利 > 均势 > 待确认。

    「状态动画」= 原地待机/过渡（无 hit 框、无位移，见 states.json 白名单）。
    它不携带受击/防御/倒地信号（那些已被采集字段 `_field_state` 提前判出），
    故视同中立态处理，不再落「待确认」。
    """
    mk, ok = m['kind'], o['kind']
    mk = '中立' if mk == '状态动画' else mk
    ok = '中立' if ok == '状态动画' else ok
    if mk in DOWN:
        return '不可动'
    if ok in DOWN:
        return '有利'
    if mk == '攻击' and ok == '防御':
        return '有利'
    if ok == '攻击' and mk == '防御':
        return '被压'
    if mk == '攻击' and ok in NEUTRAL:
        return '有利'
    if ok == '攻击' and mk in NEUTRAL:
        return '不利'
    if mk in NEUTRAL and ok in NEUTRAL:
        return '均势'
    if mk == '攻击' and ok == '攻击':
        return '均势'
    if mk == '成对同步/演出' or ok == '成对同步/演出':
        return '演出'
    return '待确认'


def time_slice(res):
    """时间片占比（只算对局帧；待确认单独报，不静默丢）。"""
    fr = [f for f in res['frames'] if f['gameplay']]
    c = Counter(f['situation'] for f in fr)
    n = len(fr) or 1
    return {'n_gameplay': len(fr),
            'counts': dict(c.most_common()),
            'ratio': {k: round(v / n, 4) for k, v in c.most_common()},
            'n_result_excluded': res['meta']['n_result']}


def kind_slice(res, side='me'):
    """某一方状态类的时间片占比。"""
    fr = [f for f in res['frames'] if f['gameplay']]
    c = Counter(f[side]['kind'] for f in fr)
    n = len(fr) or 1
    return {'n': len(fr), 'counts': dict(c.most_common()),
            'ratio': {k: round(v / n, 4) for k, v in c.most_common()}}


# 剩余帧可信度里，哪些可以进头条统计。
# 「实测下界」是**被取消/被打断的 run**，总帧偏小 → 剩余帧偏小 → 相对帧数方向不确定，
# 只单独报数量，不进分布。
STRICT_TRUST = {'事实', '实测', '实测且与帧表一致', '实测（与帧表不符，待查）',
                '参照（帧表）', '实测（hitdata）'}


def adv_slice(res):
    """相对帧数分布。

    **只统计双方剩余帧都来自可信来源的帧**（`STRICT_TRUST`）；
    任一侧是「实测下界」的单独计数，不进分布——下界总帧偏小，
    会让相对帧数方向失真。
    """
    fr = [f for f in res['frames'] if f['gameplay']]
    strict, lower, none = [], 0, 0
    for f in fr:
        if f.get('adv') is None:
            none += 1
            continue
        if (f['me']['rem']['trust'] in STRICT_TRUST
                and f['opp']['rem']['trust'] in STRICT_TRUST):
            strict.append(f)
        else:
            lower += 1
    c = Counter()
    for f in strict:
        a = f['adv']
        c['有利(>0)' if a > 0 else ('不利(<0)' if a < 0 else '平(0)')] += 1
    n = len(fr) or 1
    vals = [f['adv'] for f in strict]
    return {'n_gameplay': len(fr), 'n_with_adv': len(strict),
            'coverage': round(len(strict) / n, 4),
            'n_lower_bound': lower, 'n_unavailable': none,
            'counts': dict(c.most_common()),
            'ratio_of_covered': {k: round(v / (len(strict) or 1), 4)
                                 for k, v in c.most_common()},
            'adv_mean': round(sum(vals) / len(vals), 2) if vals else None,
            'adv_min': min(vals) if vals else None,
            'adv_max': max(vals) if vals else None}



def adv_missing_reasons(res, top=6):
    """相对帧数算不出来的原因分布（不静默丢）。"""
    fr = [f for f in res['frames'] if f['gameplay'] and f.get('adv') is None]
    c = Counter()
    for f in fr:
        b = f.get('adv_basis') or '未知'
        for part in b.split('；'):
            c[part[:70]] += 1
    return dict(c.most_common(top))


def limits():
    """v1 已知限制（写给交接文档）。"""
    return [
        '`act_st` 语义是**单采集两遍数据派生**（`_build_act_st_semantics.py`），'
        '换对局需重新生成表；R8/R9/R11/R12 的掉血判据受对局强弱污染。',
        '`act_st` 只作 `action_lib` 的兜底，避免「同一采集派生又用同一采集验证」的循环。',
        '**相对帧数是推算值**：总帧取自采集实测时标「实测」，取自帧表时标「参照」；'
        '实测只覆盖「自然结束」的动作，被取消/被打断的 run 只当下界，'
        '**下界不进分布**（`adv_slice` 的 `n_lower_bound`）。',
        '**`act_st` 双边冲突项不采信**（`resolve_kind`）：同一 `act_st` 两侧派生结论'
        '不一致时回「未知」，不挑一边用。',
        '**跳跃 / 空中 / 落地 / KO演出 / 胜利待机 不建模**相对帧数（空中与落地有独立硬直规则）。',
        '**vital 下降不能直接当受击**：对手是阿鬼，中毒每帧掉 1 点（1157 帧全是 1），'
        '真正命中最小观测 75 → 用 `drop ≥ %d` 过滤。' % HIT_DMG_MIN,
        '**combo_cnt 是攻击方的连段计数**：对手 combo_cnt>0 ⟺ 本方被连/倒地。',
        '`catch_flag` 是**投技主动方置位标志且置位后锁存**（实测最长连续 1533 帧、'
        '覆盖 53 个动作号），只作投技事件佐证，不作逐帧状态。',
        '`actions_native.frame_total` 与采集实测存在**约 2× 口径差**且 person↔角色归属未定。',
    ]


def fmt(res, ts=None):
    ts = ts or time_slice(res)
    m = res['meta']
    s = ['采集帧 %d｜对局帧 %d（%.1f%%）｜剔除结算待机 %d 帧'
         % (m['n_frames'], m['n_gameplay'],
            100.0 * m['n_gameplay'] / (m['n_frames'] or 1), m['n_result'])]
    if m.get('char_missing'):
        s.append('⚠ 角色名缺失（%s）→ action_lib 整层跳过，只用 act_st 兜底；'
                 '状态类与相对帧数覆盖率都会偏低。传 me_char/opp_char 或 head 可恢复。'
                 % '、'.join(m['char_missing']))
    s.append('时间片（对局帧内）：')
    for k, v in ts['ratio'].items():
        s.append('  %-6s %5d 帧  %5.1f%%' % (k, ts['counts'][k], 100 * v))
    a = adv_slice(res)
    s.append('相对帧数（双方剩余帧均来自可信来源）：覆盖 %d/%d 帧（%.1f%%）'
             '｜均值 %s｜范围 %s~%s'
             % (a['n_with_adv'], a['n_gameplay'], 100 * a['coverage'],
                a['adv_mean'], a['adv_min'], a['adv_max']))
    s.append('  另：下界来源 %d 帧（不进分布）｜算不出 %d 帧'
             % (a['n_lower_bound'], a['n_unavailable']))
    for k, v in a['ratio_of_covered'].items():
        s.append('  %-10s %5d 帧  %5.1f%%（占已覆盖）' % (k, a['counts'][k], 100 * v))
    return '\n'.join(s)


if __name__ == '__main__':
    p = os.path.join(_HERE, 'captures', 'auto_045905.jsonl')
    head, rows = load_capture(p)
    res = build(rows, me='p1', opp='p2', head=head)
    print(fmt(res))
    print()
    for side, ch in (('me', head.get('p1')), ('opp', head.get('p2'))):
        ks = kind_slice(res, side)
        print('%s(%s) 状态类时间片：' % (side, ch))
        for k, v in ks['ratio'].items():
            print('   %-16s %5d 帧 %5.1f%%' % (k, ks['counts'][k], 100 * v))
    print()
    print('状态类来源：', res['meta']['kind_source'])
    print()
    print('相对帧数缺口原因：')
    for k, v in adv_missing_reasons(res).items():
        print('   %-72s %5d' % (k, v))
    print()
    print('投技事件 %d 个：' % len(res['throws']))
    for e in res['throws']:
        print('   f%-6d %s→%s 动作对%-12s catch_flag=%-5s 窗口%3d帧 伤害%-5d %s'
              % (e['frame'], e['thrower'], e['victim'], str(e['pair']),
                 e['catch_flag'], e['run_frames'], e['damage'], e['outcome']))
    print()
    for x in limits():
        print('限制：', x)
