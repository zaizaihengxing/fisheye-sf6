# -*- coding: utf-8 -*-
"""相对帧数（帧差）推算层。

逐帧算「双方各自还要多少帧才能自由行动」，再相减得相对帧数：
    相对帧数 = 对手剩余帧 − 我方剩余帧   （正 = 我方有利）

## 动作总帧的来源与优先级

| 优先级 | 来源 | 口径 | 可信度 |
|---|---|---|---|
| 1 | **采集实测** | 该动作「起手帧 aframe=0 且观测到动作切换」的 run，取 `max(aframe)+1` | 实测，但**可能被取消截短 → 只当下界** |
| 2 | `sf6db.json` → `frames.total` | 帧表（带 `source` 标签） | 参照 |
| 3 | `idmap-master.json` → `frame.total` | 帧表（带 `src` 标签） | 参照 |
| 4 | `actions_native.json` → `frame_total` | 原生表 | **参照存疑**：实测与它存在约 2× 口径差（见 `native_scale_check()`），且 person↔角色归属未定 |

## 剩余帧的可动性建模

- **可动状态**（站立 / 蹲 / 移动 / 中立）：剩余 = 0，不需要总帧。
- **承诺状态**（攻击 / 防御 / 受击 / 倒地 / 起身 / 成对同步）：剩余 = 总帧 − aframe。
- **未建模**（跳跃 / 空中 / 落地 / KO演出 / 胜利待机 / 待确认）：返回 None，
  空中与落地有独立硬直规则，本层不猜。

**红线**：帧数事实只认采集。本层输出是**推算值**，每个值都带来源与可信度；
总帧取自表时标「参照」，取自采集时标「实测（下界）」。

    import frame_adv_lib as fa
    fa.remaining('cammy', 625, aframe=10, kind='攻击')
    fa.advantage(me_rec, opp_rec)
"""
import json
import os
from collections import defaultdict

import action_lib as al

_HERE = os.path.dirname(os.path.abspath(__file__))
_DATA = os.path.join(_HERE, 'data')

# 可动状态：剩余帧恒为 0
ACTIONABLE = {'站立', '蹲', '移动', '中立'}
# 承诺状态：剩余 = 总帧 − aframe
COMMITTED = {'攻击', '防御', '受击', '受击/倒地', '受击硬直', '倒地/起身',
             '成对同步/主动方', '成对同步/被动方', '成对同步/演出', '状态动画'}
# 未建模：返回 None
UNMODELED = {'跳跃', '空中', '落地', 'KO演出', '胜利待机', '结算待机',
             '系统', '未知', '待确认'}

_cache = {}


def _load(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def load():
    if _cache:
        return _cache
    _cache['sf6db'] = _load(os.path.join(_DATA, 'sf6db.json')) or {}
    _cache['idmap'] = _load(os.path.join(_HERE, 'idmap-master.json')) or {}
    _cache['native'] = _load(os.path.join(_DATA, 'actions_native.json')) or {}
    return _cache


# ------------------------------------------------------------------ 采集实测
def observed_totals(rows, side, committed_only=True):
    """从采集里实测每个动作的**承诺态帧数**。

    **关键口径（实测发现）**：动作号在 `act_st` 已经转回可动状态后**还会继续挂着**
    （例：嘉米 5LK A609，`aframe` 0..16 是 `act_st=29` 攻击态，17..26 动作号仍是 609
    但 `act_st=0` 已是站立）。所以**不能按动作号分 run**，必须按 **(动作号, act_st)** 分 run，
    否则总帧会被高估 10 帧以上。

    另外 `aframe` 在顿帧（`hit_stop≠0`）期间**冻结**，所以它就是动作自身帧计数，
    不含顿帧——这正是我们要的。

    返回 {action: {'total', 'n_runs', 'natural', 'cut', 'max_aframe', 'act_st'}}
      - `natural`：run 结束于 `act_st` 转为其它状态（动作自然结束）→ 可信
      - `cut`：run 结束于动作号切换而 `act_st` 未变（取消/被打断）→ **只是下界**

    `committed_only=True` 时只统计起点 `act_st` 属于承诺态的 run。
    """
    import act_st_lib as asl

    def _coarse(st):
        kd, _, _, _ = asl.kind_of(st, side)
        return asl.coarse(kd) if kd else None

    runs = []
    cur = None
    for i, r in enumerate(rows):
        a = r.get('%s_action' % side)
        st = r.get('%s_act_st' % side)
        af = r.get('%s_aframe' % side)
        if cur is None or cur['a'] != a or cur['st'] != st:
            if cur is not None:
                # 结束方式按**下一帧的状态类**判，而不是按动作号是否变化
                nxt = rows[i]
                nc = _coarse(nxt.get('%s_act_st' % side))
                if i >= len(rows) - 1:
                    cur['end'] = '采集末尾'
                elif nc == '攻击':
                    cur['end'] = '取消(接下一招)'
                elif nc == '不可动':
                    cur['end'] = '被打断'
                elif nc in ('中立', '防御', '演出'):
                    cur['end'] = '自然结束'
                else:
                    cur['end'] = '未知'
                runs.append(cur)
            cur = {'a': a, 'st': st, 'af0': af, 'afmax': af, 'i0': i}
        else:
            if af is not None:
                cur['afmax'] = max(cur['afmax'] if cur['afmax'] is not None else 0, af)
    if cur is not None:
        cur['end'] = '采集末尾'
        runs.append(cur)

    out = {}
    for x in runs:
        if x['af0'] != 0 or x['afmax'] is None:
            continue
        if committed_only:
            c = _coarse(x['st'])
            if c not in ('攻击', '不可动', '防御'):
                continue
        rec = out.setdefault(x['a'], {'total': 0, 'n_runs': 0, 'natural': 0,
                                     'cut': 0, 'ends': {}, 'max_aframe': 0,
                                     'act_st': x['st']})
        t = x['afmax'] + 1
        rec['n_runs'] += 1
        rec['ends'][x['end']] = rec['ends'].get(x['end'], 0) + 1
        if x['end'] == '自然结束':
            rec['natural'] += 1
            rec['total'] = max(rec['total'], t)
        else:
            rec['cut'] += 1
            if rec['total'] == 0:
                rec['total'] = t
        rec['max_aframe'] = max(rec['max_aframe'], x['afmax'])
    for a, rec in out.items():
        rec['measured'] = rec['natural'] > 0
    return out




# ------------------------------------------------------------------ 表值
def _sf6db_total(char, num):
    d = load()['sf6db']
    key = d.get('characters', {}) and None
    # 角色 key：优先按 action_lib 的别名解析
    try:
        esf = al._esf_of(char)
        key = al.load()['hit']['chars'][esf].get('key')
    except Exception:
        key = char
    ch = (d.get('characters') or {}).get(key)
    if not ch:
        return None, None
    m = (ch.get('moves') or {}).get(str(num))
    if not m:
        return None, None
    fr = m.get('frames') or {}
    t = fr.get('total')
    if t is None:
        return None, None
    return t, 'sf6db（%s）' % fr.get('source')


def _idmap_total(char, num):
    d = load()['idmap']
    try:
        esf = al._esf_of(char)
        key = al.load()['hit']['chars'][esf].get('key')
    except Exception:
        key = char
    mv = (d.get(key) or {}).get('moves') or {}
    im = mv.get('A%s' % num)
    if not im:
        return None, None
    fr = im.get('frame') or {}
    t = fr.get('total')
    if t is None:
        return None, None
    return t, 'idmap-master（%s）' % fr.get('src')


def native_totals(action):
    """actions_native 各 person 的 frame_total（person↔角色归属未定，全部返回）。"""
    d = load()['native']
    out = {}
    for p, acts in d.items():
        if not isinstance(acts, dict):
            continue
        rec = acts.get('0/%s' % action)
        if rec and rec.get('frame_total') is not None:
            out[p] = rec['frame_total']
    return out


def native_scale_check(rows, side='p1'):
    """核对 actions_native.frame_total 与采集实测总帧的口径差。

    实测发现多数动作 native ≈ 2 × 实测，少数精确相等 → **不可直接互换**。
    返回 {'exact': n, 'ge': n, 'lt': n, 'ratio_median': x, 'samples': [...]}
    """
    obs = {a: o for a, o in observed_totals(rows, side).items() if o.get('measured')}
    ex = ge = lt = 0
    ratios = []
    samples = []
    for a, o in obs.items():
        nt = native_totals(a)
        if not nt:
            continue
        vals = list(nt.values())
        ft = vals[0]
        if ft == o['total']:
            ex += 1
        elif ft >= o['total']:
            ge += 1
        else:
            lt += 1
        ratios.append(ft / o['total'] if o['total'] else None)
        if len(samples) < 12:
            samples.append({'action': a, 'observed': o['total'], 'native': nt})
    ratios = sorted(x for x in ratios if x)
    return {'exact': ex, 'ge': ge, 'lt': lt,
            'ratio_median': round(ratios[len(ratios) // 2], 3) if ratios else None,
            'n': len(ratios), 'samples': samples}


def resolve_total(char, action, observed=None):
    """动作总帧。返回 (total, 来源, 可信度)。

    优先级：采集实测 > sf6db > idmap。`actions_native.frame_total` 不作兜底
    （与实测比值 1.4~3.3 无规律，person 归属未定）。
    """
    num = al._anum(action)
    if num is None:
        return None, None, None

    tab_t, tab_src = _sf6db_total(char, num)
    idm_t, idm_src = _idmap_total(char, num)

    if observed is not None and num in observed:
        o = observed[num]
        t = o['total']
        ref_t, ref_src = (tab_t, tab_src) if tab_t is not None else (idm_t, idm_src)
        agree = (ref_t == t) if ref_t is not None else None
        if o.get('measured'):
            if agree is True:
                return t, '采集实测==%s' % ref_src, '实测且与帧表一致'
            if agree is False:
                return t, '采集实测（%s 为 %s，差 %+d）' % (ref_src, ref_t, t - ref_t), '实测（与帧表不符，待查）'
            return t, '采集实测（自然结束 %d 次）' % o['natural'], '实测'
        # 只有下界（run 全被取消/打断）：下界 ≤ 表值时**采信表值**，
        # 因为下界必然偏小，用它算剩余帧会低估。
        if ref_t is not None and t <= ref_t:
            return (ref_t, '%s（实测下界 %d ≤ 表值，采信表值）' % (ref_src, t),
                    '参照（帧表）')
        if ref_t is not None:
            return (t, '采集实测下界 %d > %s %d（口径存疑）' % (t, ref_src, ref_t),
                    '实测下界')
        return (t, '采集实测下界（%d 次 run 全被取消/打断，无自然结束）' % o['n_runs'],
                '实测下界')



    if tab_t is not None:
        return tab_t, tab_src, '参照（帧表）'
    if idm_t is not None:
        return idm_t, idm_src, '参照（帧表）'

    # `actions_native.frame_total` **不作兜底**：实测核对发现它与采集实测总帧的比值
    # 在 1.4~3.3 之间无规律浮动（见 native_scale_check()），且 person↔角色归属未定。
    # 用它算剩余帧会得到离谱值（实测出现过 −64~+169 的相对帧数）。
    return None, None, None


# ------------------------------------------------------------------ hitdata 硬直
def hitdata_of(char, action):
    """该招式的 hit_id → hitdata 记录列表 [(hit_id, rec)]。

    `hitdata` 是**实测**的命中参数（伤害 / 顿帧 / 硬直 / 倒地）。
    **现只有 cammy 与 ed 有**（aki 等角色招式不带 hit_ids）→ 覆盖有限，见 `limits()`。
    """
    d = load()
    try:
        esf = al._esf_of(char)
        key = al.load()['hit']['chars'][esf].get('key')
    except Exception:
        key = char
    num = al._anum(action)
    if num is None:
        return []
    m = (((d['sf6db'].get('characters') or {}).get(key) or {})
         .get('moves', {}).get(str(num)))
    if not m:
        return []
    ids = (m.get('frames') or {}).get('hit_ids') or []
    hd = (d['sf6db'].get('hitdata') or {}).get(key) or {}
    return [(i, hd.get(str(i))) for i in ids if hd.get(str(i))]


def stun_remaining(attacker_char, attacker_action, damage, victim_aframe):
    """被击方剩余硬直 = hitdata 硬直 − 被击方 aframe。

    多段招有多个 hit_id，**按实测掉血量匹配**（`damage` 取自采集的 vital 下降），
    匹配不上退回第一个 hit_id 并标注。
    """
    cands = hitdata_of(attacker_char, attacker_action)
    if not cands:
        return None
    best, how = None, None
    if damage is not None:
        for hid, rec in cands:
            if rec.get('damage') == damage:
                best, how = rec, 'hit_id=%s 按实测掉血 %s 精确匹配' % (hid, damage)
                break
    if best is None:
        hid, best = cands[0]
        how = 'hit_id=%s（未匹配到掉血 %s，取首个）' % (hid, damage)
    hs = best.get('hitstun')
    if hs is None:
        return None
    af = victim_aframe or 0
    rem = hs - af
    return {'remaining': max(0, rem),
            'src': 'hitdata 实测硬直 %d（%s）' % (hs, how),
            'trust': '实测（hitdata）',
            'basis': '硬直 %d − 被击方 aframe %d' % (hs, af)}


# ------------------------------------------------------------------ 剩余帧
def remaining(char, action, aframe, kind, observed=None):
    """某一方当前还剩多少帧才能自由行动。

    返回 {'remaining', 'src', 'trust', 'basis'}；算不出时 remaining=None 并写明原因。
    """
    if kind in ACTIONABLE:
        return {'remaining': 0, 'src': '可动状态（%s）' % kind, 'trust': '事实',
                'basis': '站立/蹲/移动无需总帧'}
    if kind in UNMODELED:
        return {'remaining': None, 'src': None, 'trust': None,
                'basis': '「%s」的可动性未建模（空中/落地有独立硬直规则）' % kind}
    if kind not in COMMITTED:
        return {'remaining': None, 'src': None, 'trust': None,
                'basis': '状态类「%s」未纳入建模' % kind}
    if aframe is None:
        return {'remaining': None, 'src': None, 'trust': None, 'basis': 'aframe 缺失'}

    total, src, trust = resolve_total(char, action, observed)
    if total is None:
        return {'remaining': None, 'src': None, 'trust': None,
                'basis': '动作总帧取不到（表与采集都没有）'}
    rem = total - aframe
    if rem < 0:
        return {'remaining': 0, 'src': src, 'trust': trust,
                'basis': 'aframe(%d) 已超总帧(%d)，按 0 处理' % (aframe, total)}
    return {'remaining': rem, 'src': src, 'trust': trust,
            'basis': '总帧 %d − aframe %d' % (total, aframe)}


def guard_advantage(rows, contact_idx, atk_side, dfd_side):
    """从采集直接读**实测帧差**（真源），不再推总帧。

    真源（2026-12-09 实测验证，5LP 被防，逐帧核对）：
      - 防御方 `p{dfd}_guard_time` 是游戏本体硬直倒计时，归零帧即「防御方恢复自由」。
      - 攻击方没有独立硬直字段，用 `act_st` 回到可动状态的帧号定位「攻击方恢复」。
      - **帧差 = 防御方恢复帧号 − 攻击方恢复帧号**（正=攻击方先恢复=有利，负=不利）。

      实测 5LP 被防：防御方 idx79 恢复（guard_time 归零）、攻击方 idx81 恢复（act_st 29→0），
      帧差 = 79−81 = −2 → 攻击方晚 2 帧 = **官方 StunFrame −2**，与游戏帧数表一致。

      ⚠ 不能用「接触帧→恢复」的绝对帧数去减 guard_time：那会混入 hitstop（顿帧，
      双方都不动），导致错值（曾错得 +11）。

    返回 {'adv', 'dfd_free', 'atk_free', 'src', 'trust'}；读不到时 adv=None 并写 basis。
    `adv` 口径 = 攻击方有利帧（正=攻击方先动）。
    """
    if not (0 <= contact_idx < len(rows)):
        return {'adv': None, 'src': None, 'trust': None,
                'basis': '接触帧号越界 %d' % contact_idx}
    r = rows[contact_idx]
    g = r.get('p%d_guard_time' % dfd_side)
    if not isinstance(g, int) or g < 0:
        return {'adv': None, 'src': None, 'trust': None,
                'basis': '防御方 guard_time 缺失（可能未防御/是命中不是被防）'}

    # 防御方恢复帧号：guard_time 首次归零（从接触帧向后找）
    dfd_free = None
    for k in range(contact_idx, min(len(rows), contact_idx + 70)):
        if (rows[k].get('p%d_guard_time' % dfd_side) or 0) == 0:
            dfd_free = k
            break
    # 攻击方恢复帧号：act_st 首次改变（回到可动）
    st_atk = r.get('p%d_act_st' % atk_side)
    atk_free = None
    for k in range(contact_idx + 1, min(len(rows), contact_idx + 70)):
        if rows[k].get('p%d_act_st' % atk_side) != st_atk:
            atk_free = k
            break
    if dfd_free is None or atk_free is None:
        why = []
        if dfd_free is None:
            why.append('防御方 guard_time 70 帧内未归零')
        if atk_free is None:
            why.append('攻击方 act_st 70 帧内未恢复')
        return {'adv': None, 'src': None, 'trust': None, 'basis': '；'.join(why)}
    adv = dfd_free - atk_free            # 正=攻击方先恢复（有利），负=不利
    return {'adv': adv, 'dfd_free': dfd_free, 'atk_free': atk_free,
            'src': 'guard_time 真源（防方恢复 idx%d，攻方恢复 idx%d）' % (dfd_free, atk_free),
            'trust': '实测（游戏本体硬直字段）',
            'basis': '防方恢复 %d − 攻方恢复 %d' % (dfd_free, atk_free)}


def advantage(me_rem, opp_rem):
    """相对帧数 = 对手剩余 − 我方剩余。任一侧算不出返回 (None, 原因)。"""
    a, b = me_rem.get('remaining'), opp_rem.get('remaining')
    if a is None or b is None:
        why = []
        if a is None:
            why.append('我方：%s' % me_rem.get('basis'))
        if b is None:
            why.append('对手：%s' % opp_rem.get('basis'))
        return None, '；'.join(why)
    adv = b - a
    srcs = []
    if me_rem.get('src'):
        srcs.append('我方[%s]' % me_rem['src'])
    if opp_rem.get('src'):
        srcs.append('对手[%s]' % opp_rem['src'])
    return adv, ' | '.join(srcs)


def limits():
    return [
        '**采集实测总帧是下界**：run 可能因取消窗口内接下一招而提前结束，'
        '所以 `remaining` 用它算出来也是下界。',
        '`actions_native.frame_total` **不作总帧兜底**：与采集实测比值在 1.4~3.3 之间'
        '无规律浮动（见 `native_scale_check()`），person↔角色归属未定；'
        '用它算剩余帧会得到离谱值。缺总帧的动作一律返回 None，不猜。',
        '**跳跃 / 空中 / 落地 / KO演出 / 胜利待机 不建模**：空中与落地有独立硬直规则，'
        '本层不猜，这些帧的相对帧数一律 None。',
        '总帧取自帧表时标「参照」——帧数事实仍只认采集；本层输出是推算值。',
    ]


if __name__ == '__main__':
    import sys
    p = os.path.join(_HERE, 'captures', 'auto_045905.jsonl')
    head, rows = {}, []
    with open(p, encoding='utf-8') as f:
        for line in f:
            d = json.loads(line)
            (head.update(d) if 'head' in d else rows.append(d))
    obs = observed_totals(rows, 'p1')
    meas = {a: o for a, o in obs.items() if o.get('measured')}
    print('p1 实测动作数 %d（其中自然结束 %d）' % (len(obs), len(meas)))
    chk = native_scale_check(rows, 'p1')
    print('native 口径核对：精确 %d / >=实测 %d / <实测 %d，native÷实测 中位数 %s'
          % (chk['exact'], chk['ge'], chk['lt'], chk['ratio_median']))
    for s in chk['samples'][:6]:
        print('   A%-5s 实测%-4d native%s' % (s['action'], s['observed'], s['native']))
    print()
    for nm, ak, af, kd in (('2HP', 625, 10, '攻击'), ('5LP', 600, 4, '攻击'),
                           ('站立', 1, 30, '站立'), ('空中', 37, 10, '空中')):
        r = remaining('cammy', ak, af, kd, obs)
        print('%-5s A%-4s af=%-3d %-4s -> 剩余 %s（%s｜%s）'
              % (nm, ak, af, kd, r['remaining'], r['src'], r['trust']))
    print()
    for x in limits():
        print('限制：', x)
