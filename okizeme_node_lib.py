# -*- coding: utf-8 -*-
"""压起身帧数节点输出层：平帧 / +1 / +2 / +3 / +4 / +5。

严格顺序（用户 2026-12-08 22:17 定义，22:28 扩展到平帧~+5）：
  1 鱼眼采集；
  2 鱼脑分析得到帧数节点（事实层，必须来自 adv_measured/采集逐帧）；
  3 格斗模型拿鱼脑帧数去压起身库快速核对，判断库是不是旧数据；
  4 后续拿到对方倒地 -> 收益兑现，不需要建议；
  5 后续没拿到倒地 -> 鱼脑看该帧数后按了什么、得到什么帧数；
  6 通过坐标/指令/帧数匹配打拆、打乱动等相克分支；一个也不匹配才给库建议。

本模块只负责给报告输出“事实 / 库核对 / 建议”三段，不替代鱼眼鱼脑。
数据库、原生帧表、攻略表只能做核对/建议/参照，严禁改写采集事实。
"""
import re

NODE_PLUSES = (0, 1, 2, 3, 4, 5)
BTN = [(0x10, 'LP'), (0x20, 'MP'), (0x40, 'HP'),
       (0x80, 'LK'), (0x100, 'MK'), (0x200, 'HK')]


def _cell(v):
    return str(v if v is not None else '—').replace('|', '｜').replace('\n', ' ')


def _plus_label(v):
    """报告口径：0 写平帧，其余写 +N。"""
    if v is None:
        return '未知'
    if v == 0:
        return '平帧'
    return ('+%d' % v) if v > 0 else str(v)


def _sign(v):
    return _plus_label(v)


def _valid_adv(v):
    return (isinstance(v, int) and not isinstance(v, bool) and v in NODE_PLUSES)


def _capture_start(cap_path):
    """采集机写文件时间，仅标注来源，绝不当对局时间/回放定位。"""
    m = re.search(r'auto_(\d{2})(\d{2})(\d{2})', str(cap_path or ''))
    return '%s:%s:%s（采集机时间，非对局时间）' % m.groups() if m else None


def _replay_locator(frame, timers):
    """timeline_lib.ts 给的是局内倒计时剩余值，不是录像已播时间。"""
    if not timers or frame not in timers:
        return {'round': None, 'remaining': None, 'elapsed': None, 'text': '局内时间未知'}
    rem, rd = timers[frame]
    if rem is None:
        return {'round': rd, 'remaining': None, 'elapsed': None, 'text': '局内时间未知'}
    elapsed = max(0.0, 99.0 - rem)
    round_txt = ('第%d局' % (rd + 1)) if isinstance(rd, int) else '回合未知'
    return {
        'round': rd,
        'remaining': rem,
        'elapsed': elapsed,
        'text': '%s 剩%.1f秒（已过%.1f秒）' % (round_txt, rem, elapsed),
    }


def _delay(option):
    m = re.search(r'（(\d+)\s*帧后）', str(option or ''))
    return int(m.group(1)) if m else None


def _target_cmd(option):
    s = str(option or '')
    m = re.search(r'打（([^）]+)）', s)
    if m:
        return m.group(1).split('/')[0].strip()
    if s.startswith('投'):
        return '投'
    return None


def _attacker_choice(option):
    """把采集到的后续指令/帧数映射到相克图里的攻击方分支。"""
    s = str(option or '')
    d = _delay(s)
    if s.startswith('投'):
        return '投（直接投）'
    if s.startswith('打'):
        if d is not None and d <= 1:
            return '压准打（卡第0帧）'
        if d is not None and d <= 4:
            return '加帧攻击（继续压）'
        return '延迟打' if d is not None else None
    if s.startswith('等'):
        return '骗（等一手，不出招）'
    if s.startswith('蹲') or s.startswith('拉后'):
        # 蹲防/拉后可能是“打拆预备”：不能只看第一个输入就判未匹配，
        # 要看后续有没有打/投，以及对手有没有真的投。
        return '骗投打拆预备'
    return None


def _defender_choice(reaction):
    s = str(reaction or '')
    if not s or s in ('—', '无输入数据', 'None'):
        return None
    if '延迟拆投' in s:
        return '延迟拆投'
    if '拆投' in s:
        return '即时拆投'
    if '凹' in s:
        return '凹（无敌技）'
    if '蓝防' in s:
        return '蓝防'
    if '迸发' in s:
        return '迸发'
    if '蹲防' in s:
        return '蹲防'
    if '抢' in s or '乱动' in s:
        return '起身乱动'
    if '按后' in s or '防住' in s:
        return '站防'
    if '完全不动' in s or s == '不动':
        return '不动等'
    return None


def _match_label(attacker, defender):
    if not attacker or not defender:
        return None
    if attacker in ('压准打（卡第0帧）', '加帧攻击（继续压）', '延迟打'):
        if defender in ('即时拆投', '延迟拆投'):
            return '打拆'
        if defender in ('抢招', '起身乱动'):
            return '打乱动'
    if attacker == '投（直接投）' and defender in ('站防', '蹲防', '不动等'):
        return '投吃防'
    if attacker == '骗（等一手，不出招）' and defender in ('凹（无敌技）', '抢招', '起身乱动'):
        return '骗凹/骗乱动'
    return None


def _seq(rows, frame, side, span=40):
    """接触后 span 帧内的输入/动作变化。只认采集帧，不猜。"""
    import timeline_lib
    if not (0 <= frame < len(rows or [])):
        return []
    base = rows[frame].get('p%d_pl_input_new' % side)
    prev_btns = {bit for bit, _n in BTN if isinstance(base, int) and base & bit}
    out = []
    for d in range(0, span + 1):
        i = frame + d
        if i >= len(rows):
            break
        v = rows[i].get('p%d_pl_input_new' % side)
        if not isinstance(v, int):
            continue
        btns = {bit for bit, _n in BTN if v & bit}
        new_btns = btns - prev_btns
        prev_btns = btns
        dirn = timeline_lib.dir_of(v, side, timeline_lib.face_of(rows, i, side))
        out.append({
            'd': d,
            'dir': dirn,
            'btns': sorted(new_btns),
            'names': [name for bit, name in BTN if bit in new_btns],
            'action': rows[i].get('p%d_action' % side),
            'guard': rows[i].get('p%d_guard_st' % side),
        })
    return out


def _is_attack(names):
    return any(n in ('LP', 'MP', 'HP', 'LK', 'MK', 'HK') for n in names)


def _is_throw(names):
    return 'LP' in names and 'LK' in names


def _sequence_label(rows, frame, me_side, reaction, span=40):
    """识别“蹲防/拉后是打拆预备”的完整序列，不能只看第一个输入。"""
    try:
        import timeline_lib
        jump_ids = timeline_lib.JUMP_IDS
    except Exception:
        jump_ids = {33, 34, 35, 36, 37, 38, 40, 41}
    me = _seq(rows, frame, me_side, span)
    op = _seq(rows, frame, 3 - me_side, span)
    me_atk = next((e for e in me if e['names'] and _is_attack(e['names'])), None)
    if not me_atk:
        return None
    bait = any(e['dir'] in ('1', '2', '4') and e['d'] < me_atk['d'] for e in me)
    if not bait:
        return None

    op_throw = any(_is_throw(e['names']) for e in op)
    op_atk = any(_is_attack(e['names']) and not _is_throw(e['names']) for e in op)
    op_jump = any(e['action'] in jump_ids for e in op)
    op_back = any(e['dir'] in ('1', '4') for e in op)
    op_input = any(e['dir'] != '5' or e['names'] for e in op)

    if op_throw:
        return '打拆（对手真的投了）'
    if op_atk:
        return '打乱动（对手抢招，我后续打了）'
    if op_jump:
        return '骗投未触发（对手跳脱）'
    if '出招' in str(reaction) or '收招' in str(reaction):
        return '打拆预备未触发（对手收招中，没投）'
    if op_back:
        return '打拆预备未触发（对手拉后不投）'
    if not op_input:
        return '打拆预备未触发（对手完全不动）'
    return '打拆预备未触发（对手没投）'


def _matrix(attacker, defender):
    try:
        import mixup_chart
        if attacker and defender and attacker in mixup_chart.MATRIX:
            hit = mixup_chart.MATRIX[attacker].get(defender)
            if hit:
                return {'outcome': hit[0], 'note': hit[1], 'source': hit[2]}
    except Exception:
        pass
    return {'outcome': None, 'note': '未匹配到相克图分支', 'source': '未知'}


def _event_at(events, frame):
    for e in events or []:
        if e.get('frame') == frame:
            return e
    return None


def _coord(row, side):
    if not row:
        return '坐标缺失'
    x1, x2 = row.get('p1_x'), row.get('p2_x')
    if x1 is None or x2 is None:
        return '坐标缺失'
    me = row.get('p%d_x' % side)
    op = row.get('p%d_x' % (3 - side))
    return 'x1=%s x2=%s（我=%s 对方=%s）' % (x1, x2, me, op)


def _library_check(char, target, adv):
    """格斗模型拿鱼脑帧数查库；库只核对旧数据，不覆盖采集事实。"""
    label = _plus_label(adv)
    if not target:
        return {'status': '库无对应招式', 'cap': None, 'delay': None,
                'source': None, 'text': '后续不是可查招式（投/防守/未出招），库核对跳过'}
    try:
        import okizeme_calc
        row = okizeme_calc.library_cap(char, target)
    except Exception as e:
        return {'status': '库核对失败', 'cap': None, 'delay': None,
                'source': None, 'text': '库核对失败：%s' % e}
    if not row:
        return {'status': '库无对应行', 'cap': None, 'delay': None,
                'source': None, 'text': '压起身时机库没有 %s，鱼脑 %s 不受影响' % (target, label)}
    cap, delay = row.get('cap'), row.get('delay')
    if cap == adv:
        status = '一致'
    elif cap is None:
        status = '库无可比数值'
    elif cap < adv:
        status = '库数据疑似旧/待更新'
    else:
        status = '库上限更高（可能未压准/延迟）'
    return {
        'status': status, 'cap': cap, 'delay': delay,
        'source': row.get('source') or '压起身时机库.md',
        'target': target,
        'text': '库上限 %s；鱼脑 %s：%s' % (_sign(cap), label, status),
    }


def _got_knockdown(events, rows, mix_recs, frame, me_side, me_cn):
    """帧数节点后续是否拿到对方倒地。只用采集事件/反应动作号。"""
    try:
        import mixup_lib
        kd_me = mixup_lib.knockdown_map(me_cn)
        rx_map, rx_by_frame = mixup_lib.reaction_kd_map(events, rows, me_side, kd_me)
        for e in events or []:
            if frame < e.get('frame', 0) <= frame + 80 and e.get('attacker') == '我' and e.get('hit'):
                rx = rx_by_frame.get(e['frame'])
                if rx_map.get(rx) is True:
                    return True, e
    except Exception:
        pass
    for r in mix_recs or []:
        if (frame < r.get('frame', 0) <= frame + 80 and r.get('side') == 'me'
                and r.get('mixup') and r.get('mixup_kind') == '倒地'):
            return True, r
    return False, None


def _advice(char, adv, need, match_label):
    label = _plus_label(adv)
    if not need:
        if match_label == '收益已兑现':
            return {'text': '无需建议（收益已兑现）', 'source': None}
        return {'text': '无需建议（后续选择已匹配）', 'source': None}
    parts = []
    try:
        import mixup_lib
        rows = mixup_lib.mixup_advice(adv, char)
        if rows:
            a = rows[0]
            gap = a.get('gap') or 0
            text = '打 %s / 投 %s / 三择 %s' % (
                a.get('attack'), a.get('throw'), a.get('tri'))
            if gap:
                text += '（差 %d 帧，仅参考）' % gap
            parts.append(text)
    except Exception:
        pass
    try:
        import field_lib
        opts = field_lib.okizeme_options(char, adv=adv)
        if opts:
            seen = []
            for r in opts[:4]:
                s = '%s：%s' % (r.get('type'), r.get('action'))
                if s not in seen:
                    seen.append(s)
            parts.append('；'.join(seen))
    except Exception:
        pass
    if not parts:
        return {'text': '库里没有 %s 档建议；采集未实测不填数' % label, 'source': None}
    return {'text': '库建议：' + '；'.join(parts), 'source': '打择投库.md / 起攻库.md（库建议）'}


def _candidates(events, rows, mix_recs, me_side):
    """候选节点只能来自鱼脑实测 adv_measured，库里的 kd_plus 不算事实。"""
    mix_by_frame = {r.get('frame'): r for r in (mix_recs or [])}
    out = []
    seen = set()
    for e in events or []:
        if e.get('attacker') != '我' or not e.get('hit'):
            continue
        frame = e.get('frame')
        adv = e.get('adv_measured')
        if not _valid_adv(adv) or frame in seen:
            continue
        seen.add(frame)
        r = mix_by_frame.get(frame) or {}
        opt = r.get('my_option')
        if not opt:
            try:
                import mixup_lib
                opt, _d = mixup_lib.option_after(
                    rows, frame, me_side, window=max(30, adv + 8))
            except Exception:
                opt = '等（采集后续输入不可用）'
        out.append({
            'frame': frame,
            'event': e,
            'mix_rec': r,
            'adv': adv,
            'option': opt or '等（没按新键）',
            'reaction': r.get('opp_reaction') or e.get('def_option'),
            'result': r.get('result'),
        })
    out.sort(key=lambda x: x['frame'])
    return out


def analyze_nodes(events, rows, mix_recs, me_cn, me_side, pluses=None,
                  timers=None, cap_path=None):
    """输出鱼脑实测帧数节点（默认平帧/+1~+5）；库值不算鱼脑事实。"""
    allowed = set(pluses) if pluses is not None else set(NODE_PLUSES)
    out = []
    for c in _candidates(events, rows, mix_recs, me_side):
        adv = c['adv']
        if adv not in allowed:
            continue
        e, r = c['event'], c['mix_rec']
        label = _plus_label(adv)
        opt = c['option']
        delay = _delay(opt)
        target = _target_cmd(opt)
        attacker = _attacker_choice(opt)
        defender = _defender_choice(c['reaction'])
        cm = _match_label(attacker, defender)
        seq_label = _sequence_label(rows, c['frame'], me_side, c['reaction'])
        mx = _matrix(attacker, defender)
        if seq_label:
            # 蹲防/拉后可能是打拆预备：完整采集序列优先于第一输入判定。
            cm = seq_label
            mx = {'outcome': None, 'note': seq_label, 'source': '采集序列'}
        lib = _library_check(me_cn, target, adv)
        got_kd, kd_evt = _got_knockdown(
            events, rows, mix_recs, c['frame'], me_side, me_cn)

        if got_kd:
            need_advice = False
            advice = _advice(me_cn, adv, False, '收益已兑现')
        elif cm:
            need_advice = False
            advice = _advice(me_cn, adv, False, cm)
        else:
            need_advice = True
            advice = _advice(me_cn, adv, True, None)

        row_at = rows[c['frame']] if 0 <= c['frame'] < len(rows or []) else None
        loc = _replay_locator(c['frame'], timers)
        node = {
            'frame': c['frame'],
            'stamp': loc['text'] if loc['remaining'] is not None else (e.get('stamp') or '局内时间未知'),
            'round': loc['round'],
            'remaining': loc['remaining'],
            'elapsed': loc['elapsed'],
            'cmd': r.get('cmd') or e.get('cmd'),
            'plus': adv,
            'plus_label': label,
            'fact_source': '鱼脑分析（采集 adv_measured=%s / 逐帧）' %
                           ('平帧(0)' if adv == 0 else '+%d' % adv),
            'dist': e.get('dist'),
            'coord': _coord(row_at, me_side),
            'my_option': opt,
            'delay': delay,
            'target': target,
            'opp_reaction': c['reaction'],
            'result': c['result'],
            'attacker_choice': attacker,
            'defender_choice': defender,
            'match_label': cm,
            'matrix_outcome': mx.get('outcome'),
            'matrix_note': mx.get('note'),
            'matrix_source': mx.get('source'),
            'got_knockdown': bool(got_kd),
            'knockdown_next': kd_evt.get('cmd') if isinstance(kd_evt, dict) else None,
            'need_advice': need_advice,
            'library': lib,
            'advice': advice,
        }
        if need_advice:
            node['report_advice_cell'] = advice['text']
        elif got_kd:
            node['report_advice_cell'] = '无需建议（后续拿到倒地）'
        else:
            node['report_advice_cell'] = '无需建议（%s）' % cm
        out.append(node)
    return out


def render_detail(nodes):
    if not nodes:
        return ['（本场没有鱼脑确认的帧数节点（平帧/+1~+5）；库值不算采集事实）']
    lines = []
    lines.append('| 时间戳 | 鱼脑事实 | 格斗模型库核对 | 后续选择（坐标/指令/帧数） | 猜拳匹配 | 结果 | 建议 |')
    lines.append('|---|---|---|---|---|---|---|')
    for n in nodes:
        follow = '%s；%s；距离 %s m；%s' % (
            n.get('my_option'), ('%d 帧后' % n['delay']) if n.get('delay') is not None else '帧未知',
            n.get('dist') if n.get('dist') is not None else '未知', n.get('coord'))
        match = n.get('match_label') or '未匹配'
        if n.get('matrix_outcome'):
            match += '（%s/%s）' % (n.get('matrix_note'), n.get('matrix_source'))
        elif not n.get('match_label') and n.get('matrix_note'):
            match += '（%s）' % n.get('matrix_note')
        result = ('后续拿到倒地%s' % ('：' + str(n['knockdown_next']) if n.get('knockdown_next') else '')) \
            if n.get('got_knockdown') else ('未拿到倒地；' + str(n.get('result') or '—'))
        lines.append('| `%s` | %s 命中，鱼脑 %s（采集实测） | %s | %s | %s | %s | %s |' % (
            _cell(n.get('stamp')), _cell(n.get('cmd')), _cell(n.get('plus_label')),
            _cell(n['library']['text']), _cell(follow), _cell(match), _cell(result),
            _cell(n['report_advice_cell'])))
    lines.append('')
    lines.append('> 时间戳 = 局内倒计时 `timer`（第N局 剩X秒 / 已过Y秒），来自采集；采集机写文件时间不是对局时间，不用于定位回放。')
    lines.append('> 鱼脑事实 = 采集 `adv_measured`，覆盖平帧/+1/+2/+3/+4/+5；库值不算采集事实。')
    lines.append('> 格斗模型库核对 = 拿鱼脑帧数去压起身时机库核对是否旧数据；不改写采集结论。')
    lines.append('> 后续选择 = 鱼脑按坐标 / 新输入 / 帧数识别；蹲防或拉后要看后续是否打/投以及对手是否真的投，不只看第一个输入。')
    lines.append('> 建议只在「没拿到倒地」且「后续选择一个也不匹配」时出现。')
    return lines


def render_summary(nodes):
    if not nodes:
        return ['（本场没有鱼脑确认的帧数节点（平帧/+1~+5））']
    lines = []
    for n in nodes:
        line = '- `%s` %s：鱼脑 %s → 库核对%s → 后续 %s（%s）' % (
            n.get('stamp'), n.get('cmd'), n.get('plus_label'), n['library']['status'],
            n.get('my_option'), n.get('match_label') or '未匹配')
        if n.get('got_knockdown'):
            line += ' → 后续拿到倒地，无需建议'
        elif n.get('need_advice'):
            line += ' → **%s**' % n['advice']['text']
        else:
            line += ' → 后续选择已匹配，无需建议'
        lines.append(line)
    return lines
