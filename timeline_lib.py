# -*- coding: utf-8 -*-
"""事件时间线：把一次采集变成带时间戳的事件表。

    python yunao.py timeline <采集文件>

每条事件都含：
  · 时间戳（帧号 / 秒 / 分:秒）
  · 谁先动手、攻击是否有效（扣血）
  · 破防原因（下段 / 中段 / 跳入 / 投技）
  · 防御节点 + 之后的帧数 + 反打建议
  · 挥空节点 + 可不可以差合（含人体反应极限判断）
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

STATE_IDS = {1, 2, 4, 5, 6, 7, 9, 10, 11, 13, 15, 17, 18, 33, 34, 35, 36, 37, 38, 40, 41,
             174, 175, 176, 855}
JUMP_IDS = {33, 34, 35, 36, 37, 38, 40, 41}
# 状态/姿态动作号按角色各一张表（采集实证，不猜）：防御、受击硬直、斗气招架
# 都不是招式——旧的全局 STATE_IDS 不含它们，曾被「输入重建」读成 4LP 之类的假招名。
CHAR_STATE = {
    'ken': {154: '防御', 271: '受击硬直', 480: '斗气招架', 484: '招架格挡'},
    'cammy': {201: '受击硬直', 480: '斗气招架', 489: '招架格挡', 500: '招架格挡'},
}


def states_for(ch):
    return STATE_IDS | set(CHAR_STATE.get(ch or '', {}))


def _frames_trusted(mv):
    """招式帧数据只在原生表（src=原生，已对表校准）时可信；
    第三方帧表有过错值，按规矩宁可「—」也不用。"""
    fr = (mv.get('frame') or {}) if mv else {}
    return fr if (fr.get('src') or '') == '原生' else None


def _parse_stun(v):
    """解析游戏帧数表 StunFrame：'-2帧'→-2，'2帧'→2，'--'/None→None。"""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return int(v)
    s = str(v).strip().replace('帧', '').replace('+', '')
    if s in ('', '--', 'None'):
        return None
    try:
        return int(float(s))
    except Exception:
        return None
# 人体反应极限：从看到动作到按下按键，约 12~14 帧（200~230ms）
HUMAN_REACTION = 13


def load(path):
    rows, head = [], {}
    for line in open(path, encoding='utf-8', errors='ignore'):
        line = line.strip()
        if not line.startswith('{'):
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get('head'):
            head = r
        else:
            rows.append(r)
    return rows, head


def _int(v):
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    if isinstance(v, str):
        try:
            return int(v.strip().replace('+', ''))
        except Exception:
            return None
    return None


class Ctx:
    def __init__(self):
        import sf6db
        self.idm = sf6db.idmap_compat()
        self.attr = {}
        try:
            rows = sf6db.knowledge('招式总表.md') or []
            if rows:
                hdr = rows[0]['header']
                ci, ni, ai = hdr.index('指令'), hdr.index('名称'), hdr.index('属性')
                for r in rows:
                    c = r['cells']
                    if len(c) > max(ci, ni, ai):
                        self.attr.setdefault(c[ci].strip(), c[ai].strip())
        except Exception:
            pass

    def move(self, ch, aid):
        key = 'A%d' % aid
        mv = ((self.idm.get(ch) or {}).get('moves') or {}).get(key)
        if not mv:
            return None
        return mv

    def move_attr(self, cmd):
        return self.attr.get(cmd, '')


def build_timers(rows):
    """每个帧号对应：游戏内倒计时剩余秒数（含小数）+ 回合号。
    游戏计时器在顿帧/演出期间暂停：外推限制在 1 秒内（一个 tick 周期），
    避免长暂停把 T 拉得过低；同回合内再用运行最小值钳制，保证 T 单调不增。"""
    out = {}
    last_t, last_i, last_round = None, 0, None
    prev_rem = None
    for i, r in enumerate(rows):
        t = r.get('timer')
        rd = r.get('round')
        if t != last_t:
            last_t, last_i = t, i
        if rd != last_round:
            last_round = rd
            prev_rem = None
        if isinstance(t, int):
            off = min((i - last_i) / 60.0, 1.0)
            rem = max(0.0, t - off)
            if prev_rem is not None:
                rem = min(rem, prev_rem)
            prev_rem = rem
            out[i] = (rem, rd)
        else:
            out[i] = (None, rd)
    return out


def ts(i, timers=None):
    """时间戳：游戏内倒计时秒数（99 秒制），只显示秒"""
    if timers and i in timers:
        rem, rd = timers[i]
        if rem is not None:
            return '%.1f秒' % rem
    return '%.1f秒' % (i / 60.0)


def classify_cause(ctx, mvinfo, was_airborne, dist, rows=None, i=None, dfd_side=None):
    """破防原因：下段 / 中段 / 跳入 / 投技；库查不到时用受击前姿态推定（标注）。"""
    if was_airborne:
        return '跳入攻击'
    cmd = (mvinfo.get('command') or '') if mvinfo else ''
    attr = ctx.move_attr(cmd) if mvinfo else ''
    if 'throw' in attr:
        return '投技'
    if 'low' in attr and 'high' not in attr:
        return '下段'
    if 'high' in attr and 'low' not in attr:
        return '中段（overhead）'
    if 'low/high' in attr:
        return '中段（站立/蹲下都能打）'
    # 通用招名规约（全角色成立）：2LP/2LK/2HK=下段，2MP/2HP=中段
    if cmd.startswith('2') and cmd[1:] in ('LP', 'LK', 'HK'):
        return '下段'
    if cmd in ('2MP', '2HP'):
        return '中段（站立/蹲下都能打）'
    # 受击前 6 帧的姿态/方向（受击帧本身已是硬直动作，不能用）
    if rows is not None and i is not None and dfd_side:
        downs = backs = 0
        n = 0
        for k in range(max(0, i - 6), i):
            v = rows[k].get('p%d_pl_input_new' % dfd_side)
            if not isinstance(v, int):
                continue
            d = dir_of(v, dfd_side, face_of(rows, k, dfd_side))
            n += 1
            if d in ('1', '2', '3'):
                downs += 1
            if d in ('4', '1', '7'):
                backs += 1
        if n:
            crouch = downs * 2 >= n
            guarding = backs * 2 >= n
            if guarding:
                return '下段或投（蹲防被破）' if crouch else '中段或投（站防被破）'
            a = rows[max(0, i - 1)].get('p%d_action' % dfd_side)
            if isinstance(a, int) and a not in STATE_IDS and a not in (174, 175, 176):
                return '未防御（出招/收招中被打）'
            return '未防御（没拉防）'
    return '判定不明'


# 原始输入位 = 屏幕绝对方向（实测校准：P1 前走=8，P2 前走=4）。
# 转成 numpad 记法要按朝向：P1 朝右直接用，P2 朝左右镜像。
DIR_P1 = {0: '5', 1: '8', 2: '2', 4: '4', 8: '6',
          5: '7', 9: '9', 6: '1', 10: '3'}
DIR_P2 = {0: '5', 1: '8', 2: '2', 4: '6', 8: '4',
          5: '9', 9: '7', 6: '3', 10: '1'}


def dir_of(raw, side, face=None):
    """转 numpad 记法。face=该帧朝向（1 朝右 / -1 朝左），实测校准：换边后
    原始位是屏幕绝对方向（1=上 2=下 4=左 8=右），必须按朝向镜像；
    face 缺失（旧采集）时退回按 side 假定（P1 朝右 / P2 朝左）。"""
    if not isinstance(raw, int):
        return '5'
    if isinstance(face, (int, float)):
        m = DIR_P1 if face > 0 else DIR_P2
    else:
        m = DIR_P1 if side == 1 else DIR_P2
    return m.get(raw % 16, '5')


def face_of(rows, k, side):
    """该帧朝向（p%d_face：1 朝右 / -1 朝左）；旧采集没有该字段时返回 None。"""
    if 0 <= k < len(rows):
        v = rows[k].get('p%d_face' % side)
        if isinstance(v, (int, float)):
            return v
    return None
BTN_BITS = [(0x10, 'LP'), (0x20, 'MP'), (0x40, 'HP'),
            (0x80, 'LK'), (0x100, 'MK'), (0x200, 'HK')]


def _sw_of(row, side):
    """按键位：优先 pl_sw_new；旧采集没有时取 pl_input_new 高位
    （实测校准：2LK→LK、236MK→MK、5HP→HP 等 10 招全对齐）。"""
    sw = row.get('p%d_pl_sw_new' % side)
    if isinstance(sw, int):
        return sw
    v = row.get('p%d_pl_input_new' % side)
    return (v & ~0xF) if isinstance(v, int) else None


_KNOWN_MOTIONS = None
_KNOWN_COMMANDS = None
_CHAR_SETS = {}


def _char_sets(ch):
    """该角色已知的指令/摇招集合（校验输入重建用）。ch 未知时退回全角色并集。
    必须按角色校验：别的角色的真招（如 46HP）不该给阿鬼的重建结果背书。"""
    global _KNOWN_MOTIONS, _KNOWN_COMMANDS
    key = ch or '__all__'
    if key in _CHAR_SETS:
        return _CHAR_SETS[key]
    motions = {'1', '2', '3', '4', '6', '7', '8', '9',
               '236', '214', '623', '421', '624', '426', '22', '26', '24'}
    cmds = set()
    try:
        import sf6db
        idm = sf6db.idmap_compat()
        chars = [ch] if ch else list((idm or {}).keys())
        for c2 in chars:
            for mv in ((idm.get(c2) or {}).get('moves') or {}).values():
                c = mv.get('command') or ''
                cmds.add(c)
                d = ''.join(t for t in c if t.isdigit())
                if len(d) >= 2:
                    motions.add(d)
    except Exception:
        pass
    if not ch:
        _KNOWN_MOTIONS, _KNOWN_COMMANDS = motions, cmds
    _CHAR_SETS[key] = (motions, cmds)
    return motions, cmds


def known_motions():
    if _KNOWN_MOTIONS is None:
        _char_sets(None)
    return _KNOWN_MOTIONS


def known_commands():
    if _KNOWN_COMMANDS is None:
        _char_sets(None)
    return _KNOWN_COMMANDS


def guess_cmd(rows, i, side, ch=None):
    """未识别动作 → 用起始前 18 帧输入重建指令（如 236HK / 2LP）。
    按键来源见 _sw_of（新旧采集都支持）。
    口径参考 SF6_FrameAdv.lua 的 cmd_string（方向去重 + 首个新按键）。
    """
    a = rows[i].get('p%d_action' % side)
    s = i
    while s > 0 and rows[s - 1].get('p%d_action' % side) == a:
        s -= 1
    if _sw_of(rows[s], side) is None:
        return None
    # 起手时在空中：跳跃弧线会把 9/6/2 之类的方向混进窗口（实测出过 962HP 这种
    # 假指令），空中招没有摇杆指令，只保留按键。
    try:
        ay = rows[s].get('p%d_y' % side)
        airborne = isinstance(ay, (int, float)) and ay > 0
    except Exception:
        airborne = False
    toks = []
    prev = None
    first_btn = None
    prev_sw = 0
    for k in range(max(0, s - 18), s + 2):
        din = rows[k].get('p%d_pl_input_new' % side)
        sw = _sw_of(rows[k], side)
        if not isinstance(din, int):
            continue
        d = dir_of(din, side, face_of(rows, k, side))
        if d != prev:
            toks.append(d)
            prev = d
        if isinstance(sw, int):
            if first_btn is None:
                new = [n for bit, n in BTN_BITS if (sw & bit) and not (prev_sw & bit)]
                if new:
                    first_btn = ''.join(new)
            prev_sw = sw
    while toks and toks[-1] == '5':
        toks.pop()
    dirstr = '' if airborne else ''.join(toks).replace('5', '')
    if not first_btn:
        return None
    motions, cmds = _char_sets(ch)
    g = (dirstr + first_btn) if dirstr else first_btn
    if g in cmds:
        return g
    if dirstr and dirstr not in motions:
        # 路径里混进了走位/跳跃杂帧：取尾部最长的已知摇招，取不到就只报按键
        best = ''
        for L in range(2, len(dirstr)):
            if dirstr[-L:] in motions:
                best = dirstr[-L:]
        dirstr = best
    return (dirstr + first_btn) if dirstr else first_btn


def analyze(path):
    """结构化分析：返回事件列表（供报告生成使用）。"""
    rows, head = load(path)
    ctx = Ctx()
    ids = (head.get('char_id') or [None, None])
    p1n = head.get('p1') or head.get('me') or '?'
    p2n = head.get('p2') or head.get('opp') or '?'
    me_side = 2 if ids[1] == 9 else 1
    try:
        from punish_calc import options as punish_options
    except Exception:
        punish_options = None

    contacts, prev = [], 0
    for i, r in enumerate(rows):
        hs = max([v for v in (r.get('p1_hit_stop'), r.get('p2_hit_stop')) if isinstance(v, int)] or [0])
        if hs > prev and prev == 0:
            contacts.append(i)
        prev = hs

    timers = build_timers(rows)
    claimed_dr = set()
    events = []
    for i in contacts:
        r = rows[i]
        prevr = rows[max(0, i - 1)]
        a1, a2 = r.get('p1_action'), r.get('p2_action')
        g1, g2 = r.get('p1_guard_st') or 0, r.get('p2_guard_st') or 0
        hp1, hp2 = r.get('p1_vital_new'), r.get('p2_vital_new')
        ph1, ph2 = prevr.get('p1_vital_new'), prevr.get('p2_vital_new')
        x1, x2 = r.get('p1_x'), r.get('p2_x')
        dist = round(abs((x2 or 0) - (x1 or 0)) / 100.0, 2) if x1 and x2 else None

        if isinstance(hp1, int) and isinstance(ph1, int) and hp1 < ph1:
            atk, dfd = 2, 1
        elif isinstance(hp2, int) and isinstance(ph2, int) and hp2 < ph2:
            atk, dfd = 1, 2
        elif g1:
            atk, dfd = 2, 1
        elif g2:
            atk, dfd = 1, 2
        else:
            continue

        atk_a = a1 if atk == 1 else a2
        atk_ch = 'cammy' if atk == me_side else (p1n if atk == 2 else p2n)
        mv = ctx.move(atk_ch, atk_a)
        cmd = (mv.get('command') or '') if mv else '?'
        cmd_src = 'idmap'
        if not cmd or cmd == '?':
            st_name = CHAR_STATE.get(atk_ch or '', {}).get(atk_a)
            if st_name:
                cmd, cmd_src = st_name, '状态'
            else:
                g = guess_cmd(rows, i, atk, atk_ch)
                if g:
                    cmd = g
                    cmd_src = '输入重建'
        dhp_now = hp2 if atk == 1 else hp1
        dhp_prev = ph2 if atk == 1 else ph1
        hit = isinstance(dhp_now, int) and isinstance(dhp_prev, int) and dhp_now < dhp_prev
        dmg = (dhp_prev - dhp_now) if hit else 0
        was_air = False
        for back in range(1, 8):
            j = max(0, i - back)
            key = 'p1_action' if atk == 1 else 'p2_action'
            if rows[j].get(key) in JUMP_IDS:
                was_air = True
                break
        cause = classify_cause(ctx, mv, was_air, dist, rows, i, dfd) if hit else ''
        mvfr = _frames_trusted(mv)
        ob = _int(mvfr.get('block')) if mvfr else None
        advice = []
        if not hit and dfd == me_side and ob is not None and ob < 0 and punish_options:
            for o in (punish_options(-ob) or []):
                if (o.get('damage') or 0) > 0:
                    rmax = None
                    fr2 = ((ctx.idm.get('cammy') or {}).get('moves') or {}).get(o.get('aid') or '')
                    if fr2:
                        rmax = (fr2.get('frame') or {}).get('range_max')
                    if dist is None or rmax is None or dist <= float(rmax) + 0.05:
                        advice.append('%s（%s 伤害，%s 帧）' % (o['cmd'], o['damage'], o['startup']))
                    if len(advice) >= 3:
                        break

        follow = [c for c in contacts if i < c <= i + 40]
        hs_now = max([v for v in (r.get('p1_hit_stop'), r.get('p2_hit_stop'))
                      if isinstance(v, int)] or [0])

        # 后续动作（取消/连段）与绿冲识别
        atk_focus_key = 'p1_focus_new' if atk == 1 else 'p2_focus_new'
        atk_act_key = 'p1_action' if atk == 1 else 'p2_action'
        follow_cmd = None
        dr = False
        for k in range(i, min(len(rows), i + 40)):
            fa = rows[k].get(atk_act_key)
            if fa is not None and fa != atk_a and fa not in states_for(atk_ch):
                fmv = ctx.move(atk_ch, fa) if atk_ch else None
                if fmv:
                    follow_cmd = fmv.get('command') or None
                    break
        for k in range(max(1, i - 30), min(len(rows), i + 30)):
            f_prev = rows[k - 1].get(atk_focus_key)
            f_now = rows[k].get(atk_focus_key)
            if isinstance(f_prev, int) and isinstance(f_now, int) and (f_prev - f_now) >= 25000:
                if k not in claimed_dr:
                    claimed_dr.add(k)
                    dr = True
                break

        # 实测硬直差（真源，优先级从高到低）：
        #  1) 游戏帧数表 stun_frame —— 游戏本体算好的帧差，最干净（新采集才有）。
        #     口径：官方视角，正=攻击方有利，负=攻击方不利。字符串「-2帧」需解析。
        #  2) guard_time —— 防御方硬直真源（实测 5LP 被防 = 8 = 官方 blockstun），
        #     攻击方恢复帧用 act_st 变化估算。
        # 不再用 act_st 单独去猜「能行动」帧。
        adv_measured = None
        adv_src = None
        try:
            # 真源 1：帧数表 StunFrame（游戏本体帧差）
            stun = r.get('p%d_stun_frame' % atk) if r.get('p%d_stun_frame' % atk) is not None \
                else r.get('p%d_stun_frame' % dfd)
            if stun is not None:
                v = _parse_stun(stun)
                if v is not None:
                    adv_measured = v
                    adv_src = '帧数表StunFrame真源（%s）' % stun
            if adv_measured is None:
                # 真源 2：guard_time 防御硬直 + act_st 定位双方「恢复帧号」，
                # 帧差 = 攻击方恢复帧号 − 防御方恢复帧号（正=攻方先动=有利）。
                # ⚠ 不能拿「接触帧→恢复」的绝对帧数去减 guard_time（会混入 hitstop）。
                g_dfd = r.get('p%d_guard_time' % dfd)
                if isinstance(g_dfd, int) and g_dfd >= 0:
                    dfd_free = None
                    for k2 in range(i, min(len(rows), i + 70)):
                        if (rows[k2].get('p%d_guard_time' % dfd) or 0) == 0:
                            dfd_free = k2
                            break
                    st_atk = r.get('p%d_act_st' % atk)
                    atk_free = None
                    for k2 in range(i + 1, min(len(rows), i + 70)):
                        if rows[k2].get('p%d_act_st' % atk) != st_atk:
                            atk_free = k2
                            break
                    if dfd_free is not None and atk_free is not None:
                        v = dfd_free - atk_free
                        if abs(v) <= 40:
                            adv_measured = v
                            adv_src = 'guard_time真源（防方恢复idx%d − 攻方恢复idx%d）' % (dfd_free, atk_free)
        except Exception:
            pass

        events.append({
            'frame': i, 'sec': round(i / 60.0, 2),
            'stamp': ts(i, timers),
            'timer': timers.get(i, (None, None))[0],
            'attacker': '我' if atk == me_side else '对手',
            'atk_name': p1n if atk == 1 else p2n,
            'action': atk_a, 'cmd': cmd, 'cmd_src': cmd_src, 'dist': dist,
            'hit': hit, 'damage': dmg, 'cause': cause,
            'block_frames': ob, 'advice': advice,
            'follow_in': (follow[0] - i) if follow else None,
            'hitstop': hs_now,
            'contact_ok': hs_now > 0,
            'adv_measured': adv_measured,
            'adv_src': adv_src,
            'opp_reaction': classify_reaction(rows, i, 3 - atk, hit),
            'def_option': classify_option(
                rows, i, 3 - atk, hit,
                4 if (((rows[i].get('p1_x') or 0) < (rows[i].get('p2_x') or 0))
                      == (atk == 2)) else 8),
            'follow_cmd': follow_cmd,
            'dr': dr,
            'adv_hit': _int(mvfr.get('hit')) if mvfr else None,
            'adv_block': ob,
        })

    # ---- 投技 / 拆投（无顿帧，接触检测看不见，补扫）----
    # 成功投 = 无顿帧 + 扣血>=500（排除刮血/演出）；攻方动作号由此实证收集
    # 拆投 = 防守方 LP+LK 新按 + 对方动作∈投技集 + 按压者±12帧无扣血
    throw_acts = set()
    throw_raw = []
    for i in range(1, len(rows)):
        hs = max([v for v in (rows[i].get('p1_hit_stop'), rows[i].get('p2_hit_stop'))
                  if isinstance(v, int)] or [0])
        if hs != 0:
            continue
        for dfd in (1, 2):
            atk = 3 - dfd
            hp = rows[i].get('p%d_vital_new' % dfd)
            ph = rows[i - 1].get('p%d_vital_new' % dfd)
            if isinstance(hp, int) and isinstance(ph, int) and hp < ph and ph - hp >= 500:
                a = rows[i].get('p%d_action' % atk)
                if isinstance(a, int) and a > 0:
                    throw_acts.add(a)
                    throw_raw.append((i, atk, dfd, ph - hp, True))
    last_tech = {}
    for i in range(1, len(rows)):
        for s in (1, 2):
            v = rows[i].get('p%d_pl_input_new' % s)
            pv = rows[i - 1].get('p%d_pl_input_new' % s)
            if not (isinstance(v, int) and isinstance(pv, int)):
                continue
            if (v & 0x90) != 0x90 or (pv & 0x90) == 0x90:
                continue
            other = 3 - s
            oa = rows[i].get('p%d_action' % other)
            if oa not in throw_acts:
                continue
            # 同一次投里的连按拆投合并成一次尝试（30 帧内）
            if i - last_tech.get(other, -999) < 30:
                continue
            dropped = False
            for k in range(max(1, i - 12), min(len(rows), i + 13)):
                hp = rows[k].get('p%d_vital_new' % s)
                ph = rows[k - 1].get('p%d_vital_new' % s)
                if isinstance(hp, int) and isinstance(ph, int) and hp < ph:
                    dropped = True
                    break
            if dropped:
                continue
            last_tech[other] = i
            # 拆投成功与否：之后 60 帧内投方是否落地投伤害
            landed_later = any(r[0] > i and r[0] <= i + 60 and r[1] == other and r[4]
                               for r in throw_raw)
            throw_raw.append((i, other, s, 0, False, not landed_later))
    for raw in throw_raw:
        if len(raw) == 5:
            (i, atk, dfd, dmg, landed) = raw
            tech_ok = None
        else:
            (i, atk, dfd, dmg, landed, tech_ok) = raw
        if any(e['frame'] == i and e.get('is_throw') for e in events):
            continue
        x1, x2 = rows[i].get('p1_x'), rows[i].get('p2_x')
        dist = round(abs((x2 or 0) - (x1 or 0)) / 100.0, 2) if x1 and x2 else None
        delay = 0
        if not landed:
            oa = rows[i].get('p%d_action' % atk)
            k = i
            while k > 0 and rows[k - 1].get('p%d_action' % atk) == oa:
                k -= 1
            delay = i - k
        events.append({
            'frame': i, 'sec': round(i / 60.0, 2),
            'stamp': ts(i, timers),
            'timer': timers.get(i, (None, None))[0],
            'attacker': '我' if atk == me_side else '对手',
            'atk_name': p1n if atk == 1 else p2n,
            'action': rows[i].get('p%d_action' % atk),
            'cmd': '投' if landed else ('投（被拆）' if tech_ok else '投（拆投未遂）'),
            'cmd_src': '实测', 'dist': dist,
            'hit': landed, 'damage': dmg,
            'cause': '投技' if landed else '拆投',
            'block_frames': None, 'advice': [],
            'follow_in': None, 'hitstop': 0, 'contact_ok': False,
            'adv_measured': None,
            'opp_reaction': None,
            'def_option': ('拆投（%d 帧）' % delay) if not landed and delay <= 8
                          else ('延迟拆投 %d 帧' % delay) if not landed else '被投',
            'follow_cmd': None, 'dr': False,
            'adv_hit': None, 'adv_block': None,
            'is_throw': True,
        })
    events.sort(key=lambda e: e['frame'])

    # 挥空
    segs = {'p1_action': [], 'p2_action': []}
    for key in segs:
        cur, start = None, 0
        for i, r in enumerate(rows):
            a = r.get(key)
            if a != cur:
                if cur is not None:
                    segs[key].append((start, i - 1, cur))
                cur, start = a, i
        if cur is not None:
            segs[key].append((start, len(rows) - 1, cur))

    whiffs = []
    for key, side in (('p1_action', 1), ('p2_action', 2)):
        for (s, e, a) in segs[key]:
            if not isinstance(a, int):
                continue
            ch = 'cammy' if side == me_side else (p1n if side == 1 else p2n)
            if a in states_for(ch):
                continue
            if any(s - 1 <= c <= e + 1 for c in contacts):
                continue
            dur = e - s + 1
            if dur < 4:
                continue
            mv = ctx.move(ch, a)
            if not mv:
                continue
            fr = _frames_trusted(mv)
            rec = _int(fr.get('recovery')) if fr else None
            src = '原生'
            if rec is None:
                rec, src = dur, '估算'
            x1, x2 = rows[s].get('p1_x'), rows[s].get('p2_x')
            dist = round(abs((x2 or 0) - (x1 or 0)) / 100.0, 2) if x1 and x2 else None
            need = HUMAN_REACTION + 5
            if rec >= need:
                verdict = '可差合'
            elif rec >= HUMAN_REACTION:
                verdict = '勉强（要预判）'
            else:
                verdict = '超出人体极限'
            whiffs.append({'frame': s, 'stamp': ts(s, timers),
                           'who': '我' if side == me_side else '对手',
                           'cmd': mv.get('command') or '?', 'dur': dur,
                           'dist': dist, 'recovery': rec, 'src': src, 'verdict': verdict})

    return {'rows': rows, 'head': head, 'events': events, 'whiffs': whiffs, 'timers': timers,
            'me': 'cammy' if me_side == 2 else p1n, 'me_side': me_side,
            'p1': p1n, 'p2': p2n}


BTN = [(0x10, 'LP'), (0x20, 'MP'), (0x40, 'HP'), (0x80, 'LK'), (0x100, 'MK'), (0x200, 'HK')]


def inputs_after(rows, k, side, span=30):
    """接触后对方的输入序列"""
    key = 'p%d_pl_input_new' % side
    out = []
    for j in range(k, min(len(rows), k + span)):
        v = rows[j].get(key)
        if isinstance(v, int):
            out.append((j - k, v))
    return out


def classify_option(rows, k, dfd_side, hit, back_bit):
    """用输入位+动作号判断防守方选项：拆投/蓝防/迸发/跳/凹/抢/防（含延迟帧数）。"""
    seq = inputs_after(rows, k, dfd_side)
    if not seq:
        return '无输入数据'

    # 跳：窗口内防守方动作进入跳跃状态
    for d in range(1, 31):
        i = k + d
        if i >= len(rows):
            break
        a = rows[i].get('p%d_action' % dfd_side)
        if a in JUMP_IDS:
            return '跳（%d 帧）' % d

    first_any = None
    first_btn = None
    first_back = None
    dirs = []
    for d, v in seq:
        if v and first_any is None:
            first_any = d
        btns = [name for bit, name in BTN if v & bit]
        if btns and first_btn is None:
            first_btn = (d, btns, v)
        if (v & back_bit) and first_back is None:
            first_back = d
        dn = dir_of(v, dfd_side, face_of(rows, k + d, dfd_side))
        if not dirs or dirs[-1] != dn:
            dirs.append(dn)

    if first_btn:
        d, btns, v = first_btn
        if 'LP' in btns and 'LK' in btns:
            return ('延迟拆投 %d 帧' % d) if d else '拆投（0 帧）'
        if 'MP' in btns and 'MK' in btns:
            return '蓝防（%d 帧）' % d
        if 'HP' in btns and 'HK' in btns:
            return '迸发（%d 帧）' % d
        if len(btns) >= 2:
            return '多键 %s（%d 帧）' % ('+'.join(btns), d)
        # 凹：623 指令（P1: 6>2>3，P2 镜像 4>2>1）+ 按键
        motion = ['6', '2', '3'] if dfd_side == 1 else ['4', '2', '1']
        ds = ''.join(dirs)
        if ''.join(motion) in ds:
            return '凹（623，%d 帧）' % d
        if first_back is not None and first_back == 0 and hit:
            return '按后 %d 帧 + 抢 %s（被打中）' % (first_back, btns[0])
        return '抢 %s（%d 帧）' % (btns[0], d)

    if first_back is not None:
        if hit:
            a = rows[k].get('p%d_action' % dfd_side)
            # 当时在出招/收招里 → 防不了，这不是「防守选项」
            if isinstance(a, int) and a not in STATE_IDS and a not in (174, 175, 176):
                return '出招/收招中被打（防不了）'
            return '按后 %d 帧但被打穿' % first_back
        return '按后防住（%d 帧）' % first_back
    if first_any is not None:
        return '有输入但非防（%d 帧）' % first_any
    return '完全不动'


def classify_reaction(rows, k, dfd_side, hit):
    """防守方在我（或对方）出招后做了什么（猜拳里按了什么）。"""
    act_key = 'p%d_action' % dfd_side
    st_key = 'p%d_act_st' % dfd_side
    g_key = 'p%d_guard_st' % dfd_side
    base_a = rows[k].get(act_key)
    base_st = rows[k].get(st_key)
    saw_guard = False
    new_move = None
    jumped = False
    for j in range(k, min(len(rows), k + 26)):
        a = rows[j].get(act_key)
        if a in (174, 175, 176) or (rows[j].get(g_key) or 0) != 0:
            saw_guard = True
        if a in JUMP_IDS:
            jumped = True
        if a != base_a and a not in STATE_IDS and new_move is None:
            new_move = a
        if j > k and rows[j].get(st_key) != base_st and new_move is None and a not in STATE_IDS:
            new_move = a
    if hit:
        # 掉血 = 没防住；如果他在出招就是被打康
        return '抢招（被打康）' if new_move is not None else '没防住（挨打）'
    if jumped:
        return '跳（没防住）'
    if saw_guard:
        return '防住后反击' if new_move is not None else '防住'
    if new_move is not None:
        return '出招抢（没被康）'
    return '不动'


def main(argv):
    if not argv:
        print('用法：python yunao.py timeline <采集文件>')
        return 1
    path = argv[0]
    if not os.path.exists(path):
        print('文件不存在：%s' % path)
        return 1
    rows, head = load(path)
    if not rows:
        print('没有数据')
        return 1

    ctx = Ctx()
    timers = build_timers(rows)
    ids = (head.get('char_id') or [None, None])
    p1n = head.get('p1') or head.get('me') or '?'
    p2n = head.get('p2') or head.get('opp') or '?'
    try:
        from punish_calc import options as punish_options
    except Exception:
        punish_options = None

    # 我 = 嘉米
    me_side = 2 if ids[1] == 9 else 1
    me_name = p2n if me_side == 2 else p1n
    opp_name = p1n if me_side == 2 else p2n

    # 接触事件
    contacts, prev = [], 0
    for i, r in enumerate(rows):
        hs = max([v for v in (r.get('p1_hit_stop'), r.get('p2_hit_stop')) if isinstance(v, int)] or [0])
        if hs > prev and prev == 0:
            contacts.append(i)
        prev = hs

    # 结构化事件（用于「谁先攻击到」和接触确认）
    ev_all = analyze(path)['events']

    # 动作段（用于挥空检测）
    segs = {'p1_action': [], 'p2_action': []}
    for key in segs:
        cur, start = None, 0
        for i, r in enumerate(rows):
            a = r.get(key)
            if a != cur:
                if cur is not None:
                    segs[key].append((start, i - 1, cur))
                cur, start = a, i
        if cur is not None:
            segs[key].append((start, len(rows) - 1, cur))

    print('```')
    print('时间线   %s' % os.path.basename(path))
    try:
        _zh = json.load(open(os.path.join(HERE, 'names-zh.json'), encoding='utf-8'))
    except Exception:
        _zh = {}
    me_key = 'cammy'
    opp_key = p1n if me_side == 2 else p2n
    print('对局     我方（%s） vs 对方（%s）' % (
        _zh.get(me_key, me_key), _zh.get(opp_key, opp_key)))
    print('总帧数   %d（%.1f 秒）' % (len(rows), len(rows) / 60.0))
    print('接触     %d 次' % len(contacts))
    print()

    # ---- 交换划分：相隔 > 45 帧算新回合 ----
    exchanges = []
    for c in contacts:
        if not exchanges or c - exchanges[-1][-1] > 45:
            exchanges.append([c])
        else:
            exchanges[-1].append(c)

    print('════════ 交手记录 ════════')
    for xi, ex in enumerate(exchanges, 1):
        first = ex[0]
        r0 = rows[first]
        x1, x2 = r0.get('p1_x'), r0.get('p2_x')
        d0 = round(abs((x2 or 0) - (x1 or 0)) / 100.0, 2) if x1 and x2 else None
        # 谁先攻击到：看这一回合第一次「接触」是谁打谁
        ev0 = next((e for e in ev_all if e['frame'] == first), None)
        if ev0:
            first_by = ('我方' if ev0['attacker'] == '我' else '对手') + '（%s）' % (
                ev0['atk_name'])
            res0 = ('命中，扣血 %d' % ev0['damage']) if ev0['hit'] else '被防'
            contact_txt = '已接触（顿帧 %d）' % ev0['hitstop']
        else:
            first_by, res0, contact_txt = '不清楚', '—', '未检测到接触'
        print()
        print('【交手 %d】%s   距离 %s 米' % (xi, ts(first, timers), d0))
        print('    先攻击到: %s   第一击: %s   %s' % (first_by, res0, contact_txt))

        for ci, i in enumerate(ex, 1):
            r = rows[i]
            prevr = rows[max(0, i - 1)]
            a1, a2 = r.get('p1_action'), r.get('p2_action')
            g1, g2 = r.get('p1_guard_st') or 0, r.get('p2_guard_st') or 0
            hp1, hp2 = r.get('p1_vital_new'), r.get('p2_vital_new')
            ph1, ph2 = prevr.get('p1_vital_new'), prevr.get('p2_vital_new')
            x1, x2 = r.get('p1_x'), r.get('p2_x')
            dist = round(abs((x2 or 0) - (x1 or 0)) / 100.0, 2) if x1 and x2 else None

            # 攻防判定
            if isinstance(hp1, int) and isinstance(ph1, int) and hp1 < ph1:
                atk, dfd = 2, 1
            elif isinstance(hp2, int) and isinstance(ph2, int) and hp2 < ph2:
                atk, dfd = 1, 2
            elif g1:
                atk, dfd = 2, 1
            elif g2:
                atk, dfd = 1, 2
            else:
                continue
            atk_a = a1 if atk == 1 else a2
            atk_name = p1n if atk == 1 else p2n
            dfd_name = p1n if dfd == 1 else p2n
            atk_ch = 'cammy' if atk == me_side else (opp_name if opp_name != '?' else None)
            mv = ctx.move(atk_ch, atk_a) if atk_ch else None
            cmd = (mv.get('command') or '') if mv else '?'

            # 命中 or 被防
            dhp_now = hp2 if atk == 1 else hp1
            dhp_prev = ph2 if atk == 1 else ph1
            hit = isinstance(dhp_now, int) and isinstance(dhp_prev, int) and dhp_now < dhp_prev
            dmg = (dhp_prev - dhp_now) if hit else 0

            # 空中？
            was_air = any(rows[max(0, i - 6)][k] in JUMP_IDS for k in ('p1_action', 'p2_action')
                          if atk == (1 if k == 'p1_action' else 2))

            who = '我 → 对手' if atk == me_side else '对手 → 我'
            print()
            print('  %s  [%s]  %s  动作号 %s%s  距离 %s' % (
                ts(i, timers), who, atk_name, atk_a, (' = ' + cmd) if cmd != '?' else '', dist))
            if hit:
                print('      攻击有效：扣血 %d（%s 血量 %d）' % (dmg, dfd_name, dhp_now))
                if atk == me_side:
                    cause = classify_cause(ctx, mv, was_air, dist)
                    print('      破防原因：%s' % cause)
                else:
                    cause = classify_cause(ctx, mv, was_air, dist)
                    print('      我被破防：%s' % cause)
                # 后续压制
                nxt = [c for c in contacts if i < c <= i + 40]
                if nxt:
                    print('      后续 %d 帧内再次接触（压制/连段延续）' % (nxt[0] - i))
                else:
                    print('      后续 40 帧内没有再次接触（这一下打停）')
            else:
                print('      攻击无效：被防住（%s 没掉血）' % dfd_name)
                if dfd == me_side:
                    ob = _int((mv.get('frame') or {}).get('block')) if mv else None
                    print('      防御节点：%s' % ts(i, timers))
                    if ob is not None:
                        print('      防御后帧数：被防 %+d（我 %d 帧后才能动）' % (ob, max(0, -ob)))
                        if ob < 0 and punish_options:
                            opts = [o for o in (punish_options(-ob) or [])
                                    if (o.get('damage') or 0) > 0][:3]
                            if opts:
                                print('      反打建议：%s' % '；'.join(
                                    '%s（%s 伤害，发生 %s 帧）' % (o['cmd'], o['damage'], o['startup'])
                                    for o in opts))
                            else:
                                print('      反打建议：窗口 %d 帧，我没有够快的招' % (-ob))
                        else:
                            print('      反打建议：不可确反')
                else:
                    print('      对手防住了我的招')

    # ---- 挥空检测 ----
    print()
    print('════════ 挥空节点（可差合）════════')
    whiffs = 0
    for key, side in (('p1_action', 1), ('p2_action', 2)):
        for (s, e, a) in segs[key]:
            if not isinstance(a, int):
                continue
            ch = 'cammy' if side == me_side else (opp_name if opp_name != '?' else None)
            if a in states_for(ch):
                continue
            if any(s - 1 <= c <= e + 1 for c in contacts):
                continue
            mv = ctx.move(ch, a) if ch else None
            if not mv:
                continue
            fr = _frames_trusted(mv)
            rec = _int(fr.get('recovery')) if fr else None
            dur = e - s + 1
            if dur < 4:
                continue          # 1~3 帧的动作段是闪烁，不算挥空
            if rec is None:
                rec = dur         # 没写收招就先用动作长度兜底
            dist = None
            try:
                x1, x2 = rows[s].get('p1_x'), rows[s].get('p2_x')
                dist = round(abs((x2 or 0) - (x1 or 0)) / 100.0, 2)
            except Exception:
                pass
            whiffs += 1
            who = '我' if side == me_side else '对手'
            print()
            print('  %s  [%s 挥空] 动作号 %s = %s  持续 %d 帧  距离 %s' % (
                ts(s, timers), who, a, mv.get('command') or '?', dur, dist))
            if who == '对手':
                need = HUMAN_REACTION + 5      # 反应 + 最快的确反招（623LK 5 帧）
                print('      收招 %d 帧（%s）' % (rec, '原生帧表' if fr.get('recovery') else '用动作长度估算'))
                if rec >= need:
                    print('      可差合：%d 帧 ≥ 反应 %d + 出招 5 = %d' % (rec, HUMAN_REACTION, need))
                elif rec >= HUMAN_REACTION:
                    print('      勉强：%d 帧，要预判才能差合（纯反应需要 %d）' % (rec, need))
                else:
                    print('      超出人体极限：%d 帧 < 反应 %d 帧' % (rec, HUMAN_REACTION))
            else:
                print('      我挥空，对手可罚（收招 %d 帧）' % rec)

    if whiffs == 0:
        print('  这段数据里没有挥空')

    print()
    print('════════ 汇总 ════════')
    print('  交手回合 %d 个，接触 %d 次' % (len(exchanges), len(contacts)))
    print('```')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
