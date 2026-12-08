# -*- coding: utf-8 -*-
"""猜拳（mixup）分析层。

判断一次接触之后是不是猜拳局面、我选了什么、对手怎么应、结果如何、库里的建议是什么。

数据来源（全部来自 LIBRARIES，不猜）：
  倒地起攻库.md   击倒招 → 倒地有利帧
  打择投库.md     击倒+ → 打（招/被防）/ 投（时机）/ 三择齐
  收尾选择表.md   招 → 击倒+ / 伤害 / 收尾建议

判定口径：
  支持猜拳 = 我这一击是击倒招（倒地起攻库/收尾选择表里有）
  猜拳方式 = 之后 20 帧内我的输入：LP+LK=投 / 有攻击键=打 / 只有方向=走 / 无=等
  对手反应 = 采集输入位归类（防住/拆/抢/跳/不动）
  结果     = 下一次接触的结果（命中/被防/无事发生）
"""
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
_CACHE = {}

BTN = [(0x10, 'LP'), (0x20, 'MP'), (0x40, 'HP'), (0x80, 'LK'), (0x100, 'MK'), (0x200, 'HK')]


def _lib(name):
    path = os.path.join(HERE, data_dir(), name) if data_dir() else None
    return path


def data_dir():
    return 'data'


def _libdata():
    if 'lib' not in _CACHE:
        try:
            import sf6db
            _CACHE['lib'] = sf6db.knowledge()
        except Exception:
            _CACHE['lib'] = {}
    return _CACHE['lib']


def _norm(cmd):
    """统一招名：大写、去空格、~ 保留"""
    return (cmd or '').strip().upper().replace(' ', '')


def knockdown_map(char='嘉米'):
    """招 → 倒地有利帧。来源：倒地起攻库 + 收尾选择表"""
    key = 'kd_' + char
    if key in _CACHE:
        return _CACHE[key]
    out = {}
    lib = _libdata()
    # 倒地起攻库：+60 | Fatal Leg Twister | 236[HP]~LPLK | 说明
    for r in lib.get('倒地起攻库.md') or []:
        if char not in (r.get('section') or ''):
            continue
        cells = r.get('cells') or []
        if len(cells) >= 3:
            plus = cells[0].replace('+', '').strip()
            cmd = cells[2]
            if plus.isdigit():
                out[_norm(cmd)] = {'plus': int(plus), 'name': cells[1],
                                   'note': cells[3] if len(cells) > 3 else ''}
    # 收尾选择表：招 | 输入 | +击倒 | 伤害 | 建议
    for r in lib.get('收尾选择表.md') or []:
        if char not in (r.get('section') or ''):
            continue
        cells = r.get('cells') or []
        if len(cells) >= 4:
            cmd = cells[1]
            plus = cells[2].replace('+', '').strip()
            if plus.isdigit():
                out.setdefault(_norm(cmd), {'plus': int(plus), 'name': cells[0],
                                            'note': cells[4] if len(cells) > 4 else ''})
    _CACHE[key] = out
    return out


def mixup_advice(kd_plus, char='嘉米', tol=3):
    """按倒地有利帧查打择投库的建议；没有精确档位时给最近的并标注差多少"""
    lib = _libdata()
    rows = []
    for r in lib.get('打择投库.md') or []:
        if char not in (r.get('section') or ''):
            continue
        cells = r.get('cells') or []
        if len(cells) >= 3 and cells[0].strip().isdigit():
            plus = int(cells[0])
            if abs(plus - kd_plus) <= tol:
                rows.append({'plus': plus, 'attack': cells[1], 'throw': cells[2],
                             'tri': cells[3] if len(cells) > 3 else '', 'gap': 0})
    if not rows:
        # 没有精确档位：给最近的一档，标出差多少
        for r in lib.get('打择投库.md') or []:
            if char not in (r.get('section') or ''):
                continue
            cells = r.get('cells') or []
            if len(cells) >= 3 and cells[0].strip().isdigit():
                plus = int(cells[0])
                rows.append({'plus': plus, 'attack': cells[1], 'throw': cells[2],
                             'tri': cells[3] if len(cells) > 3 else '',
                             'gap': abs(plus - kd_plus)})
        rows.sort(key=lambda x: x['gap'])
        return rows[:1]
    rows.sort(key=lambda x: -x['plus'])
    return rows[:2]


def option_after(rows, k, side, window=25):
    """之后 window 帧内该玩家**新按下**了什么：投 / 打 / 防 / 走 / 等

    按键只算新按下的（击倒那一击本身的按键不算）；
    方向持续按住也算选择——拉后=防，不是「等」。
    方向记法已按朝向归一（numpad：4=后，1=后下，6=前）。
    """
    import timeline_lib
    key = 'p%d_pl_input_new' % side
    act_key = 'p%d_action' % side
    base_act = rows[k].get(act_key)
    base = rows[k].get(key)
    if not isinstance(base, int):
        return ('无输入数据', None)
    base_btns = {bit for bit, _n in BTN if base & bit}
    for d in range(1, window + 1):
        i = k + d
        if i >= len(rows):
            break
        v = rows[i].get(key)
        if not isinstance(v, int):
            continue
        btns = {bit for bit, _n in BTN if v & bit}
        new = btns - base_btns
        if new:
            names = [name for bit, name in BTN if bit in new]
            if 'LP' in names and 'LK' in names and len(names) == 2:
                kind = '投'
            else:
                punch = {n for n in names if n.endswith('P')}
                kick = {n for n in names if n.endswith('K')}
                if len(names) == 1 or (punch and not kick) or (kick and not punch):
                    kind = '打（%s）' % '/'.join(names)
                else:
                    # 拳脚混着的多键不是任何标准指令：输入采集按帧合并，1/60 秒内连按就同帧
                    kind = '乱拳（%s）' % '/'.join(names)
            # 出招判定：8 帧内动作号离开基础动作且不是状态号，才算真的出招；
            # 没出招 = 按键被当前动作吞掉（如投技演出帧），直接跳过不标（用户口径：没意义）
            came_out = False
            for j in range(i, min(len(rows), i + 9)):
                av = rows[j].get(act_key)
                if isinstance(av, int) and av != base_act and av not in timeline_lib.STATE_IDS and av not in (174, 175, 176):
                    came_out = True
                    break
            if not came_out:
                continue
            return (kind, d)
        dirn = timeline_lib.dir_of(v, side)
        if dirn == '4':
            return ('拉后防', d)
        if dirn == '1':
            return ('蹲防', d)
        if dirn == '2':
            return ('蹲', d)
        if dirn in ('6', '9', '3'):
            return ('前走', d)
    return ('等（没按新键）', None)


def result_after(events, k, window=70, i_acted=False):
    """之后 window 帧内的下一次接触结果"""
    for e in events:
        if e['frame'] <= k or e['frame'] > k + window:
            continue
        who = '我' if e['attacker'] == '我' else '对手'
        return ('%s%s' % (who, '命中' if e['hit'] else '被防'), e)
    return ('我出手但落空' if i_acted else '无事发生', None)


def reaction_kd_map(events, rows, me_side, kdmap):
    """实测标定：受击后首个动作号 → 是否击倒。

    正样本 = 库确认击倒招的命中；负样本 = 原生 param[0] DmgType=ZURI(3) 的普攻命中。
    冲突/未见过的反应号不判（不猜）。口径：受击后 12 帧内首个与受击前不同的动作号。
    """
    cache_key = ('rxkd', len(rows), len(events))
    if cache_key in _CACHE:
        return _CACHE[cache_key]
    try:
        import sf6db
        zuri_aids = set()
        for aid, m in (sf6db.chars().get('cammy') or {}).get('moves', {}).items():
            for hid in m['frames'].get('hit_ids') or []:
                hd = sf6db.hit('cammy', hid)
                if hd and hd.get('dmg_type') == 3:
                    zuri_aids.add(int(aid))
                    break
    except Exception:
        zuri_aids = set()
    opp_side = 3 - me_side
    pos, neg = set(), set()
    rx_by_frame = {}
    for e in events:
        if e['attacker'] != '我' or not e['hit']:
            continue
        f = e['frame']
        if f + 12 >= len(rows):
            continue
        before = rows[f].get('p%d_action' % opp_side)
        rx = None
        for k in range(f + 1, f + 13):
            v = rows[k].get('p%d_action' % opp_side)
            if isinstance(v, int) and v != before:
                rx = v
                break
        if rx is None:
            continue
        rx_by_frame[f] = rx
        if e.get('cmd') in kdmap:
            pos.add(rx)
        elif e.get('action') in zuri_aids:
            neg.add(rx)
    out = {rx: True for rx in pos - neg}
    out.update({rx: False for rx in neg - pos})
    _CACHE[cache_key] = (out, rx_by_frame)
    return out, rx_by_frame


def analyze(events, rows, me='我', char='嘉米', opp_char=None, me_side=2):
    """给每个「命中」的事件补上猜拳字段（双方都分析）

    char      = 我方的库名（嘉米）
    opp_char  = 对方的库名（没有就留空，猜拳列会标「无对手库」）
    me_side   = 我方是 P1(1) 还是 P2(2)
    """
    kd_me = knockdown_map(char)
    kd_opp = knockdown_map(opp_char) if opp_char else {}
    rx_map, rx_by_frame = reaction_kd_map(events, rows, me_side, kd_me)
    out = []
    for e in events:
        mine = (e['attacker'] == me)
        rec = {
            'frame': e['frame'],
            'cmd': e['cmd'],
            'side': 'me' if mine else 'opp',
            'mixup': False,
            'mixup_kind': None,
            'kd_plus': None,
            'kd_note': '',
            'my_option': None,
            'opp_reaction': e.get('def_option'),
            'result': None,
            'advice': [],
        }
        if not e['hit']:
            out.append(rec)
            continue
        adv = e.get('adv_hit')
        dist = e.get('dist')
        kdmap = kd_me if mine else kd_opp
        info = kdmap.get(_norm(e['cmd'])) if kdmap else None
        plus = None
        kind = None
        rx_kd = mine and rx_map.get(rx_by_frame.get(e['frame'])) is True
        if (e.get('cmd') or '') == '投' and e.get('is_throw', True):
            # 普通投命中必击倒（游戏规则，不用猜）；+帧数游戏无显示且未实测，标未知
            kind = '倒地'
            atk_side = me_side if mine else (3 - me_side)
            a0 = rows[e['frame']].get('p%d_action' % atk_side)
            rel = None
            for d2 in range(1, 91):
                j = e['frame'] + d2
                if j >= len(rows):
                    break
                av = rows[j].get('p%d_action' % atk_side)
                if isinstance(av, int) and av != a0:
                    rel = d2
                    break
            rec['kd_note'] = ('投后 %d 帧脱手（实测），期间按键全被吞' % rel) if rel \
                else '投后脱手帧未采集到'
        if info:
            plus = info['plus']
            kind = '倒地'
        elif rx_kd:
            # 实测击倒判定：受击后首个动作号属于标定过的击倒反应
            ms = e.get('adv_measured')
            plus = ms if isinstance(ms, int) else None
            kind = '倒地'
        if not kind:
            out.append(rec)
            continue

        rec['mixup'] = True
        rec['kd_plus'] = plus
        rec['mixup_kind'] = kind
        rec['kd_note'] = (info or {}).get('note') or ''
        # 攻击方自己的后续选择
        atk_side = me_side if mine else (3 - me_side)
        opt, delay = option_after(rows, e['frame'], atk_side, window=(plus or 30) + 8)
        rec['my_option'] = ('%s（%d 帧后）' % (opt, delay)) if delay is not None else opt
        res, nxt = result_after(events, e['frame'],
                                window=(plus or 40) + 20,
                                i_acted=bool(delay))
        rec['result'] = res
        if nxt:
            rec['opp_reaction'] = nxt.get('def_option')
        # 建议：只有库里有对应角色、且有利帧已知才给
        if kind == '倒地' and plus is not None:
            rec['advice'] = mixup_advice(plus, char if mine else opp_char) if (mine or opp_char) else []
        out.append(rec)
    return out


def render_rows(recs, limit=None):
    """给报告用的表格行（只列猜拳局面）"""
    rows = [r for r in recs if r['mixup']]
    if limit:
        rows = rows[:limit]
    return rows


def main(argv):
    import sys
    sys.path.insert(0, HERE)
    import timeline_lib
    path = argv[0] if argv else os.path.join('captures', 'replay3.jsonl')
    a = timeline_lib.analyze(path)
    recs = analyze(a['events'], a['rows'])
    rows = [r for r in recs if r['mixup']]
    print('猜拳局面 %d 个（我命中里的击倒招）' % len(rows))
    for r in rows[:12]:
        print('  帧%-5d %-14s 倒地+%-3s 我:%s  对手:%s  结果:%s' % (
            r['frame'], r['cmd'], r['kd_plus'], r['my_option'],
            r['opp_reaction'], r['result']))
        for ad in r['advice'][:1]:
            print('        库：+%d 打 %s ｜ 投 %s ｜ 三择 %s'
                  % (ad['plus'], ad['attack'][:28], ad['throw'][:28], ad['tri'][:6]))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
