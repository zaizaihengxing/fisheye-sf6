# -*- coding: utf-8 -*-
"""生成嘉米全面报告（实战最前，全部带时间戳）。

    python _build_report.py <采集文件> [--out reports/xxx.md]
"""
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import timeline_lib  # noqa


def load(name):
    return json.load(io.open(os.path.join(HERE, name), encoding='utf-8'))


def cmd_unknown(e):
    return not e.get('cmd') or e.get('cmd') == '?'


def build(cap_path, out_path):
    a = timeline_lib.analyze(cap_path)
    ev = a['events']
    idm = load('idmap-master.json')
    cam = (idm.get('cammy') or {}).get('moves') or {}

    import hashlib
    with io.open(cap_path, 'rb') as f:
        match_id = hashlib.sha1(f.read()).hexdigest()[:16]
    cap_name = os.path.basename(cap_path)

    mine = [e for e in ev if e['attacker'] == '我']
    opp = [e for e in ev if e['attacker'] == '对手']
    my_hits = [e for e in mine if e['hit']]
    my_blocks = [e for e in mine if not e['hit']]
    opp_hits = [e for e in opp if e['hit']]
    my_blocks2 = [e for e in opp if not e['hit']]
    whiffs = a['whiffs']

    L = []
    L.append('# 嘉米（Cammy）防守反击全面报告')
    L.append('')
    L.append('> 采集文件：`%s`' % os.path.basename(cap_path))
    zh = load('names-zh.json')
    me_cn = zh.get(a['me']) or a['me']
    opp_key = a['p1'] if a['me_side'] == 2 else a['p2']
    opp_cn = zh.get(opp_key) or opp_key
    L.append('> 对局：**我方（%s）** vs **对方（%s）**' % (me_cn, opp_cn))
    L.append('> 总帧数：%d（%.1f 秒）' % (len(a['rows']), len(a['rows']) / 60.0))
    L.append('> 生成工具：鱼眼 `yuyan.py` 采集 → 鱼脑 `yunao.py timeline` 分析')
    try:
        import native_hits_lib
        _st = native_hits_lib.status()
        L.append('> 命中的数据源：**%s**（%d 条）' % (_st['source'], _st['count']))
        for _w in _st.get('warnings') or []:
            L.append('> ⚠ 命中数据：%s' % _w)
    except Exception:
        pass
    L.append('')
    L.append('---')
    L.append('')

    # ================= 一、实战 =================
    L.append('## 一、实战复盘')
    L.append('')
    L.append('### 1.1 总览')
    L.append('')
    L.append('| 项 | 次数 |')
    L.append('|---|---|')
    L.append('| **我出手** | **%d** |' % len(mine))
    L.append('| 　破防| %d |' % len(my_hits))
    L.append('| 　打防 | %d |' % len(my_blocks))
    L.append('| **对手出手** | **%d** |' % len(opp))
    L.append('| 　我防住 | %d |' % len(my_blocks2))
    L.append('| 　我被破防 | %d |' % len(opp_hits))
    L.append('| 挥空 | %d 次 |' % len(whiffs))
    L.append('')
    # 伤害总量：以血量差为准（精确）；事件归因用于细分，核对细节见 yunao.py hp
    try:
        import hp_lib
        tot = hp_lib.totals(a['rows'])
        L.append('**我造成的伤害：%d** ｜ **我受到的伤害：%d**' % (tot['dealt'], tot['taken']))
    except Exception:
        L.append('**我造成的总伤害：%d** ｜ **我受到的伤害：%d**' % (
            sum(e['damage'] for e in my_hits), sum(e['damage'] for e in opp_hits)))
    L.append('')

    # 局面分布 + 时间片占比（L1 局面状态机 → L2 时间片，复盘主线：我靠什么放倒对手）
    try:
        import timeslice_lib as tsl
        _head, _rows, _res = tsl.load(cap_path)
        _ov = tsl.slice_overall(_rows, _res)
        _br = tsl.slice_by_round(_rows, _res)
        L.append('**局面时间片（复盘主线）**')
        L.append('')
        L.append('> %s' % tsl.summary_line(_ov))
        for _ln in tsl.render(_ov, _br):
            L.append(_ln)
    except Exception as _e:
        L.append('> （局面时间片分析不可用：%s）' % _e)
    L.append('')

    # 猜拳分析（一击一次，按帧索引）
    mix_recs, mix_by_frame = [], {}
    try:
        import mixup_lib
        mix_recs = mixup_lib.analyze(ev, a['rows'], char=me_cn,
                                     opp_char=opp_cn, me_side=a['me_side'])
        mix_by_frame = {r['frame']: r for r in mix_recs}
    except Exception as _e:
        L.append('> （猜拳分析不可用：%s）' % _e)
        L.append('')

    # 帧数节点：鱼眼采集 → 鱼脑得到平帧/+1~+5 → 格斗模型库核对 → 后续选择/建议
    frame_nodes, frame_by_frame, onx = [], {}, None
    try:
        import okizeme_node_lib as onx
        frame_nodes = onx.analyze_nodes(ev, a['rows'], mix_recs, me_cn, a['me_side'],
                                        timers=a['timers'], cap_path=cap_path)
        frame_by_frame = {n['frame']: n for n in frame_nodes}
    except Exception as _e:
        L.append('> （帧数节点分析不可用：%s）' % _e)
        L.append('')

    def who_cn(e):
        return ('我方（%s）' % me_cn) if e['attacker'] == '我' else ('对方（%s）' % opp_cn)

    def follow_of(e):
        parts = []
        if e.get('dr'):
            parts.append('复合绿冲')
        if e.get('follow_cmd'):
            parts.append('接 %s' % e['follow_cmd'])
        return '；'.join(parts) if parts else '—'

    def adv_txt_of(e):
        if e['cmd'] == '投' and e['hit']:
            side = a['me_side'] if e['attacker'] == '我' else 3 - a['me_side']
            a0 = a['rows'][e['frame']].get('p%d_action' % side)
            for d2 in range(1, 91):
                j = e['frame'] + d2
                if j >= len(a['rows']):
                    break
                av = a['rows'][j].get('p%d_action' % side)
                if isinstance(av, int) and av != a0:
                    return '**%d 帧后脱手**（实测，期间按键无效）' % d2
            return '脱手帧未采集到'
        adv = e.get('adv_hit') if e['hit'] else e.get('adv_block')
        measured = e.get('adv_measured')
        calib_val, calib_n = (None, 0)
        try:
            import learn_lib
            ch_c = 'cammy' if e['attacker'] == '我' else (opp_key or None)
            if ch_c and e['cmd'] and e['cmd'] != '?':
                calib_val, calib_n = learn_lib.get_value(
                    ch_c, e['cmd'], 'adv_hit' if e['hit'] else 'adv_block')
        except Exception:
            pass
        if isinstance(measured, int):
            return '**%+d 帧**（实测）' % measured
        if isinstance(calib_val, int):
            return '**%+d 帧**（采集 %d 次）' % (calib_val, calib_n)
        if e.get('dr'):
            try:
                import drcalc_lib
                ch_key = 'cammy' if e['attacker'] == '我' else (opp_key or None)
                r = drcalc_lib.calc(ch_key, e['cmd'], e.get('follow_cmd'), hit=e['hit']) if ch_key else None
            except Exception:
                r = None
            if r:
                src = '实测校准' if r.get('offset') else '模型'
                return '绿冲取消 **%+d 帧**（%s）' % (r['adv'], src)
            return '绿冲取消（数据不足）'
        return '—'

    L.append('### 1.2 交手回合')
    L.append('')
    exchanges = []
    for e in ev:
        if not exchanges or e['frame'] - exchanges[-1][-1]['frame'] > 45:
            exchanges.append([e])
        else:
            exchanges[-1].append(e)
    L.append('| 回合 | 时间戳 | 先攻 | 第一击 | 是否破防 | 后续 | 帧数 | 是否支持猜拳 | 猜拳方式 | 猜拳结果 | 对手是否倒地 |')
    L.append('|---|---|---|---|---|---|---|---|---|---|---|')
    for i, ex in enumerate(exchanges, 1):
        e0 = ex[0]
        mx = mix_by_frame.get(e0['frame']) or {}
        kd = '是' if mx.get('mixup_kind') == '倒地' else '否'
        L.append('| %d | `%s` | %s | %s | %s | %s | %s | %s | %s | %s | %s |' % (
            i, e0['stamp'], who_cn(e0), e0['cmd'],
            '是' if e0['hit'] else '否',
            follow_of(e0), adv_txt_of(e0),
            ('是（%s）' % mx.get('mixup_kind') if mx.get('kd_plus') is None
             else '是（%s +%s）' % (mx.get('mixup_kind'), mx.get('kd_plus')))
                if mx.get('mixup') else '否',
            mx.get('my_option') or '—',
            mx.get('result') or '—',
            kd))
    L.append('')
    L.append('')
    L.append('### 1.3 交手明细')
    L.append('')
    L.append('| 时间戳 | 先攻 | 第一击 | 是否破防 | 后续 | 双方距离 | 帧数 | 是否支持猜拳 | 猜拳方式 | 对手猜拳反应（采集器采集） | 对手是否倒地 | 猜拳结果 | 经数据库分析建议 |')
    L.append('|---|---|---|---|---|---|---|---|---|---|---|---|---|')
    for e in ev:
        mx = mix_by_frame.get(e['frame']) or {}
        react = e.get('def_option') or e.get('opp_reaction') or '—'
        if e['attacker'] != '我':
            react = '（我）' + react
        kd = '是' if mx.get('mixup_kind') == '倒地' else '否'
        if mx.get('mixup'):
            plus_txt2 = ('+%s' % mx.get('kd_plus')) if mx.get('kd_plus') is not None else '未知'
            sup = '是（%s %s）' % (mx.get('mixup_kind'), plus_txt2)
        else:
            sup = '否'
        adv_txt = ''
        n4 = frame_by_frame.get(e['frame'])
        if n4:
            adv_txt = n4['report_advice_cell']
        elif mx.get('advice'):
            a0 = mx['advice'][0]
            adv_txt = '打 %s ｜ 投 %s ｜ 三择 %s' % (a0['attack'], a0['throw'], a0['tri'])
            gap = a0.get('gap') or 0
            if gap:
                adv_txt += '（差 %d 帧，仅参考）' % gap
        elif mx.get('mixup'):
            adv_txt = ('库里没有 +%s 的方案' % mx.get('kd_plus')
                       if mx.get('kd_plus') is not None else '击倒+帧未知（未实测），暂无库方案')
        else:
            adv_txt = '—'
        L.append('| `%s` | %s | %s | %s | %s | %s m | %s | %s | %s | %s | %s | %s | %s |' % (
            e['stamp'], who_cn(e), e['cmd'],
            '是' if e['hit'] else '否',
            follow_of(e),
            e['dist'] if e['dist'] is not None else '未知',
            adv_txt_of(e), sup,
            mx.get('my_option') or '—', react, kd,
            mx.get('result') or '—', adv_txt))
    L.append('')
    L.append('> 帧数 = 出招方打中/被防后的硬直差（正=有利，负=不利）。')
    L.append('> 部分招名由输入指令重建（方向序列+按键），非招式库原文。')
    L.append('> 是否支持猜拳：击倒招（倒地起攻库/收尾选择表）或 命中 +3 帧以上且距离 ≤1.5m。')
    L.append('> 猜拳方式 = 攻击方之后新按下的键（这一击本身的按键不算）。')
    L.append('> 对手猜拳反应 = 防守方的应对；「对手是否倒地」也指防守方。先攻是对方时，这两列的角色互换。')
    L.append('> 经数据库分析建议 = 打择投库中与有利帧最接近的方案（±3 帧，超出标差距）。')
    L.append('')

    # ---- 1.3b 猜拳局面 ----
    mix_rows = [r for r in mix_recs if r['mixup']]
    L.append('### 1.3b 猜拳局面（%d 次击倒）' % len(mix_rows))
    L.append('')
    if mix_rows:
        L.append('| 时间戳 | 击倒招 | 倒地+ | 我选了 | 对手反应 | 结果 | 库里怎么说 |')
        L.append('|---|---|---|---|---|---|---|')
        for r in mix_rows:
            adv_txt = ''
            n4 = frame_by_frame.get(r['frame'])
            if n4:
                adv_txt = n4['report_advice_cell']
            elif r['advice']:
                a0 = r['advice'][0]
                gap = a0.get('gap') or 0
                adv_txt = '打 %s ｜ 投 %s ｜ 三择 %s' % (
                    a0['attack'], a0['throw'], a0['tri'])
                if gap:
                    adv_txt += '（差 %d 帧，仅参考）' % gap
            else:
                adv_txt = ('库里没有 +%s 的方案' % r['kd_plus']
                           if r['kd_plus'] is not None else '击倒+帧未知（未实测），暂无库方案')
            plus_txt = ('+%d' % r['kd_plus']) if r['kd_plus'] is not None else '未知'
            L.append('| %s | %s | %s | %s | %s | %s | %s |' % (
                timeline_lib.ts(r['frame'], a['timers']), r['cmd'], plus_txt,
                r['my_option'] or '—',
                r['opp_reaction'] or '—', r['result'] or '—', adv_txt))
        L.append('')
        L.append('> 我选了 = 击倒后的新按键或持续方向（拉后/蹲防算防守选择，不算「等」）。')
        L.append('> 库里怎么说 = 打择投库中与倒地帧最接近的方案（±3 帧）；平帧/+1~+5 节点按新顺序处理。')
    else:
        L.append('（本场没有击倒招命中）')
    L.append('')

    # ---- 1.3c 帧数节点：新顺序的报告输出 ----
    L.append('### 1.3c 帧数节点（平帧/+1~+5，鱼脑事实 → 库核对 → 后续选择）')
    L.append('')
    if onx:
        L.extend(onx.render_detail(frame_nodes))
    else:
        L.append('（帧数节点分析不可用）')
    L.append('')

    L.append('### 1.4 我被破防的 %d 次（原因）' % len(opp_hits))
    L.append('')
    L.append('| 时间戳 | 对手招式 | 距离 | 破防原因 | 后续 |')
    L.append('|---|---|---|---|---|')
    for e in opp_hits:
        L.append('| `%s` | %s | %s m | **%s** | %s |' % (
            e['stamp'], e['cmd'], e['dist'], e['cause'],
            ('%d 帧后继续压' % e['follow_in']) if e['follow_in'] else '打停'))
    L.append('')

    L.append('### 1.5 防住反打全记录（防住 %d 次）' % len(my_blocks2))
    L.append('')
    pl_rows, pl_sum = [], {}
    try:
        import punish_list
        pl_rows, pl_sum = punish_list.analyze(ev)
    except Exception as _e:
        L.append('（防住反打模块不可用：%s）' % _e)
        L.append('')
    if pl_rows:
        mk = pl_sum['miss_kinds']
        L.append('> 防住 %d 次：可反打 **%d**（扎实 %d / 待实测 %d），抓住 **%d**，漏掉 **%d** —— 不知道能反 %d / 按晚了 %d / 按错了 %d（约损失 %s 伤害）；另有 **%d** 次采集帧数缺失，窗口未知、不判可反打' % (
            pl_sum['blocked'], pl_sum['punishable'], pl_sum['trusted'], pl_sum['pending'],
            pl_sum['taken'], pl_sum['missed'], mk.get('不知道能反', 0),
            mk.get('按晚了', 0), mk.get('按错了', 0),
            pl_sum['loss'] if pl_sum['loss'] else '0', pl_sum['unmeasured']))
        if pl_sum['loss_marks']:
            L.append('> ⚠ 损失里含帧表来源的估算伤害，仅参考。')
        if pl_sum.get('loss_unknown'):
            L.append('> ⚠ 有 %d 条漏掉的招伤害来源未知，未填损失数字（宁可空着不猜）。' % pl_sum['loss_unknown'])
        L.append('')
        L.append('| 时间戳 | 对手招式 | 距离 | 窗口 | 可反打 | 最优反打（来源） | 我做了什么 | 漏的原因 | 漏掉损失 |')
        L.append('|---|---|---|---|---|---|---|---|---|')
        for r in pl_rows:
            if r['window']:
                win = '%d 帧（%s）' % (r['window'], r['adv_src'])
            else:
                win = r['adv_src']   # 采集缺失 / 对手有利 / 平帧，都明确说出来
            if isinstance(r.get('adv_ref'), int):
                win += '；原生参照 %+d（仅比对）' % r['adv_ref']
            best_txt = '—'
            if r['ok'] and r['best']:
                best_txt = '%s（伤害 %s%s，%s 帧%s）' % (
                    r['best'].get('cmd'), r['best'].get('damage'),
                    r['dmg_mark'], r['best'].get('startup'), r['start_mark'])
                if not r['trusted']:
                    best_txt += '〔参考〕'
            elif r['window']:
                best_txt = '不可确反'
            L.append('| `%s` | %s | %s m | %s | %s | %s | %s | %s | %s |' % (
                r['stamp'], r['cmd'], r['dist'] if r['dist'] is not None else '未知',
                win, '是' if r['ok'] else '否', best_txt, r['did'],
                r['miss_kind'] or '—',
                (str(r['loss']) + (r['dmg_mark'] or '')) if r['loss'] else '—'))
        L.append('')
        L.append('> 窗口 = 对手这招被防后的硬直差取反，**只认采集顿帧实测**。街霸6可卡帧（同一招表值算负、最速操作实际为正），原生表值只作参照比对，绝不进判定。')
        L.append('> 最优反打 = 窗口内起手装得下 + 当时距离够得着的单招最高伤害；伤害与起手帧各带来源：实测=确定值，原生=（对表），帧表=仅参考/待实测，未知不填数。')
        L.append('> 起手帧来自帧表或来源未知的招标〔参考〕，不进正式推荐：照着练可能差两帧。大窗口应走连段，处方里会给路线。')
        L.append('> 漏的原因：不知道能反（没按）= 不知道有窗口；按晚了 = 知道该反但时机没到；按错了 = 按了别的招没中。三种练法不同。')
        L.append('> 「我做了什么」只看窗口内（略宽 12 帧）我方下一个交手事件；防住反打模块有异常会明示，不静默。')
        L.append('')
    else:
        L.append('（本场没有「我防住对方招」的节点）')
        L.append('')

    L.append('### 1.6 挥空节点与差合判断')
    L.append('')
    L.append('| 时间戳 | 谁 | 招式 | 距离 | 收招 | 来源 | 判断 |')
    L.append('|---|---|---|---|---|---|---|')
    for w in whiffs:
        if w['who'] == '我':
            v = ('对手可差合' if w['recovery'] >= 18 else
                 ('对手勉强' if w['recovery'] >= 13 else '安全'))
        else:
            v = w['verdict']
        src = w['src'] + ('（可能不准）' if w['src'] == '估算' and w['recovery'] > 60 else '')
        L.append('| `%s` | %s | %s | %s m | %s 帧 | %s | **%s** |' % (
            w['stamp'], ('我方（%s）' % me_cn) if w['who'] == '我' else ('对方（%s）' % opp_cn),
            w['cmd'], w['dist'], w['recovery'], src, v))
    L.append('')
    L.append('> 判断口径：可差合 = 收招 ≥ 反应 13 帧 + 出招 5 帧（18）；'
             '勉强 = 13~17 帧（要预判）；超出人体极限 = < 13 帧。')
    L.append('')

    L.append('### 1.7 被打归因')
    L.append('')
    try:
        import react_lib
        rr = react_lib.analyze(cap_path)
        kinds = {}
        for info in rr['hits']:
            kinds[info['kind']] = kinds.get(info['kind'], 0) + 1
        L.append('| 时间戳 | 对手招式 | 起手→命中 | 归因 |')
        L.append('|---|---|---|---|')
        opp_moves = (idm.get(opp_key) or {}).get('moves') or {}
        opp_aid2cmd = {}
        for aid, v in opp_moves.items():
            try:
                opp_aid2cmd[int(str(aid).lstrip('A'))] = v.get('command') or '未知招式'
            except ValueError:
                pass
        for info in rr['hits']:
            fr = info['frame']
            mv_name = opp_aid2cmd.get(info['atk_action'], '未知招式')
            L.append('| %s | %s | %s 帧 | **%s** |' % (
                timeline_lib.ts(fr, a['timers']), mv_name, info['used_frames'], info['kind']))
        L.append('')
        L.append('**归因汇总**：' + '；'.join(
            '%s %d 次' % (k, v) for k, v in sorted(kinds.items(), key=lambda x: -x[1])))
    except Exception as e:
        L.append('（归因模块不可用：%s）' % e)
    L.append('')

    # ---- 1.8 对手习惯画像（格斗模型决策层） ----
    habit_profs = {}
    try:
        import habit_lib
        import counter_lib
        habit_profs = habit_lib.profile(ev, opp=opp_key or '?')
        if habit_profs:
            L.append('### 1.8 对手习惯画像（贴身/被防局面下的防守选项分布）')
            L.append('')
            L.append('| 局面 | 样本 | 主导选项 | 占比 | 置信度 | 分布 |')
            L.append('|---|---|---|---|---|---|')
            zh_cat = {'tech_delayed': '延迟拆投', 'tech_instant': '即时拆投', 'parry': '蓝防', 'impact': '迸发', 'jump': '跳', 'reversal': '凹',
                      'mash': '抢招', 'block': '按住后退', 'block_late': '防晚',
                      'multi': '多键'}
            zh_sk = {'throw_mixup': '投择局面', 'close_pressure': '贴身压制(≤0.9m)', 'my_blocked': '我出手被防'}
            for sk, p in sorted(habit_profs.items()):
                dist = '、'.join('%s×%d' % (zh_cat.get(c, c), n)
                                 for c, n in sorted(p['cats'].items(), key=lambda x: -x[1]))
                L.append('| %s | %d | %s | %.0f%% | %s | %s |' % (
                    zh_sk.get(sk, sk), p['n'], zh_cat.get(p['dominant'], p['dominant']),
                    p['share'] * 100, p['confidence'], dist))
            L.append('')
            advs = counter_lib.advise(habit_profs)
            for adv in advs:
                L.append('> **对策建议：%s** — %s' % (adv['title'], adv['phenomenon']))
                L.append('> 　练法：%s' % adv['drill'])
            L.append('')
            L.append('> 置信口径：n≥5 且占比≥60%=癖；n≥3=倾向；其余=样本不足。只统计防守选项，不含「防不了」.')
            L.append('')
    except Exception as e:
        L.append('（习惯画像不可用：%s）' % e)
        L.append('')

    # ---- 1.9 赛前侦察（跨场累积，非本场单场画像）----
    try:
        import scout_lib
        _sc = scout_lib.sheet(opp_key or '?')
        if _sc:
            L.append('### 1.9 赛前侦察：%s（跨场累积 %d 场 / %d 样本）' % (_sc['name'], _sc['matches'], _sc['samples']))
            L.append('')
            L.append('| 局面 | 样本 | 最爱 | 占比 | 置信 | 完整分布 |')
            L.append('|---|---:|---|---:|---|---|')
            _zh_cat = {'tech_delayed': '延迟拆投', 'tech_instant': '即时拆投', 'parry': '蓝防', 'impact': '迸发',
                       'jump': '跳', 'reversal': '凹', 'mash': '抢招', 'block': '按住后退', 'block_late': '防晚', 'multi': '多键'}
            _zh_sk = {'throw_mixup': '投择局面', 'close_pressure': '贴身压制(≤0.9m)', 'my_blocked': '我出手被防', 'knockdown': '击倒起攻'}
            for _sk in ('throw_mixup', 'close_pressure', 'my_blocked', 'knockdown'):
                _r = _sc['rows'].get(_sk)
                if not _r:
                    continue
                _dist = '、'.join('%s×%d' % (_zh_cat.get(c, c), n)
                                  for c, n in sorted((_r.get('cats') or {}).items(), key=lambda x: -x[1]))
                L.append('| %s | %d | %s | %.0f%% | %s | %s |' % (
                    _zh_sk.get(_sk, _sk), _r.get('n', 0), _zh_cat.get(_r.get('dominant'), _r.get('dominant')),
                    (_r.get('share') or 0) * 100, _r.get('confidence'), _dist))
            if _sc.get('advice'):
                L.append('')
                for _adv in _sc['advice']:
                    L.append('> **对策：%s** — %s（练法：%s）' % (_adv.get('title'), _adv.get('phenomenon'), _adv.get('drill')))
            L.append('')
        else:
            L.append('### 1.9 赛前侦察')
            L.append('')
            L.append('> 还没有 %s 的跨场习惯数据——多喂几场他的回放，打完自动累积。' % (_sc and _sc['name'] or '对手'))
            L.append('')
    except Exception as e:
        L.append('（赛前侦察不可用：%s）' % e)
        L.append('')

    # ================= 七、行动 =================
    L.append('## 二、结论与行动')
    L.append('')
    rr2 = {}
    try:
        import conclusion_lib
        try:
            import react_lib
            rr2 = react_lib.analyze(cap_path)
        except Exception:
            rr2 = {}
        items = conclusion_lib.conclusions(ev, whiffs, rr2.get('hits') or [])
        for line in conclusion_lib.render(items):
            L.append(line)
    except Exception as e:
        L.append('（结论模块不可用：%s）' % e)
    L.append('')
    L.append('---')
    L.append('')
    L.append('## 三、跨场趋势（KPI 累积）')
    L.append('')
    try:
        import kpi_lib
        row = kpi_lib.compute(ev, (rr2 or {}).get('hits') or [], whiffs,
                              head={'p1': a.get('p1'), 'opp': opp_key,
                                    'match_id': match_id, 'capture': cap_name,
                                    'me_side': a.get('me_side'),
                                    'online': (a.get('head') or {}).get('online')},
                              rows=a['rows'])
        kpi_lib.append(row)
        L.append('| 指标 | 数值 |')
        L.append('|---|---|')
        L.append('| 交手接触 | %d |' % row['contacts'])
        L.append('| 我出手 / 命中 / 被防 | %d / %d / %d |' % (row['my_attacks'], row['my_hits'], row['my_blocks']))
        L.append('| 对手出手 / 我防住 / 我被打中 | %d / %d / %d |' % (row['opp_attacks'], row['i_blocks'], row['i_get_hit']))
        L.append('| **可确反 / 实际确反** | %d / %d |' % (row['punishable'], row['punished']))
        L.append('| **漏掉伤害（估计）** | %d |' % row['lost_damage'])
        L.append('| 对手挥空 / 我可差合 | %d / %d |' % (row['opp_whiffs'], row['my_punishable_whiffs']))
        L.append('| **实际差合 / 漏掉差合** | %d / %d |' % (row['my_whiff_punished'], row['missed_whiffs']))
        L.append('| 对手拆投尝试 / 我确反到 | %d / %d |' % (row['opp_tech_attempts'], row['tech_punished']))
        if habit_profs:
            try:
                import habit_lib
                habit_lib.merge_store(habit_profs, match_id=match_id)
            except Exception as e:
                L.append('（习惯累积失败：%s）' % e)
        L.append('')
        L.append('历次对比：')
        L.append('')
        for line in kpi_lib.render_trend():
            L.append(line)
    except Exception as e:
        L.append('（KPI 模块不可用：%s）' % e)
    # ================= 九、本场处方 =================
    L.append('')
    L.append('---')
    L.append('')
    L.append('## 四、本场处方（只一条，可执行 + 可验收）')
    L.append('')
    p = None
    ev_check = None
    comm = None
    try:
        import prescription_lib
        krow = locals().get('row') or {}
        # 上一条处方的验收
        ev_check = prescription_lib.evaluate(krow)
        if ev_check:
            p_old = ev_check['prescription']
            L.append('**上一条处方的验收**：%s' % ev_check['verdict'])
            L.append('')
            L.append('> 上条：%s' % (p_old.get('phenomenon') or '')[:60])
            L.append('')
        p = prescription_lib.build(ev, (rr2 or {}).get('hits') or [], whiffs, krow)
        if p:
            try:
                import community_lib
                if p.get('route'):
                    comm = community_lib.cite(p['route'])
                else:
                    cs = community_lib.suggest(a['me'], p.get('kind'), n=1)
                    if cs:
                        comm = community_lib.cite(cs[0])
            except Exception as e:
                print('[warn] community combo reference unavailable: %s' % e)
        dummy_cite = None
        if p and p.get('dummy'):
            try:
                import dummy_lib
                dummy_cite = dummy_lib.cite(p['dummy'])
            except Exception as e:
                print('[warn] dummy reference unavailable: %s' % e)
        if p:
            L.append('```')
            L.append('【本场最该改的一件事】')
            L.append('  现象：%s' % p['phenomenon'])
            if p.get('loss'):
                L.append('  损失：%d 伤害' % p['loss'])
            L.append('  处方：%s' % p['drill'])
            if p.get('route_note'):
                L.append('  收益：%s' % p['route_note'])
            L.append('  验收：%s' % p['accept_text'])
            if comm:
                L.append('  参考连段：%s' % comm)
            if dummy_cite:
                L.append('  参考木人：%s' % dummy_cite)
            L.append('```')
            prescription_lib.record(p, extra={'capture': cap_name,
                                              'match_id': match_id,
                                              'opp': opp_key})
        else:
            L.append('（本场没有明显可改进项）')
    except Exception as e:
        L.append('（处方模块不可用：%s）' % e)
    L.append('')
    L.append('---')
    L.append('')
    L.append('**复现命令**：`python yunao.py timeline %s`' % os.path.basename(cap_path))

    # 全量明细 → 副文件；主报告 = 一屏 slim
    import lang
    detail_path = os.path.splitext(out_path)[0] + ('_detail.md' if lang.get_lang() == 'en' else '_明细.md')
    io.open(detail_path, 'w', encoding='utf-8').write(lang.tr('\n'.join(L)))

    S = []
    S.append('# %s vs %s · 复盘' % (me_cn, opp_cn))
    S.append('')
    S.append('## 本场处方')
    S.append('')
    if ev_check:
        S.append('上场处方：**%s**' % ev_check['verdict'])
        S.append('')
    if p:
        S.append('- 现象：%s' % p['phenomenon'])
        if p.get('loss'):
            S.append('- 损失：%d 伤害' % p['loss'])
        S.append('- **处方：%s**' % p['drill'])
        if p.get('route_note'):
            S.append('- 收益：%s' % p['route_note'])
        S.append('- 验收：%s' % p['accept_text'])
        if comm:
            S.append('- 参考连段：%s' % comm)
        if dummy_cite:
            S.append('- 参考木人：%s' % dummy_cite)
    else:
        S.append('（本场没有明显可改进项）')
    S.append('')

    # 帧数节点：主报告只给结论，事实/库核对/建议分层
    S.append('## 帧数节点（平帧/+1~+5）')
    S.append('')
    if onx:
        S.extend(onx.render_summary(frame_nodes))
    else:
        S.append('（帧数节点分析不可用）')
    S.append('')

    krow = locals().get('row') or {}
    if krow:
        S.append('## 关键数字')
        S.append('')
        S.append('| 项 | 值 |')
        S.append('|---|---|')
        tot = locals().get('tot') or {}
        dealt = tot.get('dealt', sum(e['damage'] for e in my_hits))
        taken = tot.get('taken', sum(e['damage'] for e in opp_hits))
        S.append('| 我出手 / 命中 | %d / %d |' % (krow['my_attacks'], krow['my_hits']))
        S.append('| 造成 / 受到伤害 | %d / %d |' % (dealt, taken))
        S.append('| 可确反 / 实际确反 | %d / %d |' % (krow['punishable'], krow['punished']))
        pl_s = locals().get('pl_sum') or {}
        if pl_s.get('blocked'):
            pmk = pl_s.get('miss_kinds') or {}
            S.append('| 防住反打 | 可 %d（扎实 %d）/ 抓住 %d；漏 %d（不知道 %d / 按晚 %d / 按错 %d），损失约 %s%s |' % (
                pl_s['punishable'], pl_s.get('trusted', 0), pl_s['taken'], pl_s['missed'],
                pmk.get('不知道能反', 0), pmk.get('按晚了', 0), pmk.get('按错了', 0),
                pl_s['loss'] if pl_s['loss'] else '0',
                '（仅参考）' if pl_s.get('loss_marks') else ''))
        S.append('| 漏掉差合 | %d |' % krow.get('missed_whiffs', 0))
        S.append('| 对手拆投 / 我确反到 | %d / %d |' % (
            krow.get('opp_tech_attempts', 0), krow.get('tech_punished', 0)))
        late_n = (krow.get('reaction_kinds') or {}).get('防晚了（按了防御但没赶上）', 0)
        S.append('| 防晚 | %d 次 |' % late_n)
        S.append('')

    if habit_profs:
        S.append('## 对手习惯')
        S.append('')
        zh_cat = {'tech_delayed': '延迟拆投', 'tech_instant': '即时拆投', 'parry': '蓝防', 'impact': '迸发', 'jump': '跳', 'reversal': '凹',
                  'mash': '抢招', 'block': '按住后退', 'block_late': '防晚', 'multi': '多键'}
        zh_sk = {'throw_mixup': '投择局面', 'close_pressure': '贴身压制', 'my_blocked': '我被防后'}
        for sk, hp in sorted(habit_profs.items()):
            S.append('- %s（n=%d）：%s %.0f%%，置信「%s」' % (
                zh_sk.get(sk, sk), hp['n'], zh_cat.get(hp['dominant'], hp['dominant']),
                hp['share'] * 100, hp['confidence']))
        try:
            import counter_lib
            for adv in counter_lib.advise(habit_profs):
                S.append('- **对策：%s** — %s' % (adv['title'], adv['phenomenon']))
        except Exception:
            pass
        S.append('')

    # 最值得看的瞬间：漏确反 top2 + 被打最痛 top2 + 漏差合 top2 + 击倒择 top2
    S.append('## 最值得看的瞬间')
    S.append('')
    moments = []
    try:
        from punish_window import is_punishable
        missed_p = []
        for e in my_blocks2:
            ms = e.get('adv_measured')
            # 只用采集实测；原生表值不进判定（卡帧会让表值结论反向，宁可不报）
            if not isinstance(ms, int) or isinstance(ms, bool) or ms >= 0:
                continue
            ok, best, _why = is_punishable(ms, e.get('dist'))
            if not ok:
                continue
            if any(x['attacker'] == '我' and e['frame'] < x['frame'] <= e['frame'] + 25
                   for x in ev):
                continue    # 还手了就不算漏
            missed_p.append((e, best))
        for e, best in sorted(missed_p, key=lambda t: -(t[1].get('damage') or 0))[:2]:
            moments.append('漏确反 %s：对手 %s 被防住（可确反）没还手，错过 %s（%s 伤害）' % (
                e['stamp'], e['cmd'], best.get('cmd'), best.get('damage')))
    except Exception:
        pass
    for e in sorted(opp_hits, key=lambda x: -(x['damage'] or 0))[:2]:
        moments.append('被打最痛 %s：%s %s，%d 伤害（%s）' % (
            e['stamp'], e['cmd'], e.get('cause') or '', e['damage'],
            e.get('def_option') or e.get('opp_reaction') or ''))
    my_hit_frames = [e['frame'] for e in ev
                     if e['attacker'] == '我' and e['hit'] and not e.get('is_throw')]
    missed_w = [w for w in whiffs if w['who'] != '我' and w['verdict'] == '可差合'
                and not any(w['frame'] < f <= w['frame'] + w.get('dur', 0) + 10
                            for f in my_hit_frames)]
    for w in sorted(missed_w, key=lambda x: -x['recovery'])[:2]:
        moments.append('漏差合 %s：对手 %s 挥空，收招 %d 帧够打' % (
            w['stamp'], w['cmd'], w['recovery']))
    for r in sorted(mix_rows, key=lambda x: -(x['kd_plus'] or 0))[:2]:
        plus_txt = ('+%d' % r['kd_plus']) if r['kd_plus'] is not None else '有利帧未知'
        moments.append('击倒择 %s：%s 击倒（%s）→ 我选 %s，%s' % (
            timeline_lib.ts(r['frame'], a['timers']), r['cmd'], plus_txt,
            r.get('my_option') or '—', r.get('result') or '—'))
    for node in frame_nodes:
        if node.get('need_advice'):
            moments.append('%s 没兑现 %s：后续 %s 未匹配打拆/打乱动 → %s' % (
                node.get('plus_label') or '帧数节点', node.get('stamp') or '未知',
                node.get('my_option') or '—', node['advice']['text']))
    for m in moments[:8]:
        S.append('- %s' % m)
    if not moments:
        S.append('（本场没有突出瞬间）')
    S.append('')

    try:
        import kpi_lib
        S.append('## 趋势')
        S.append('')
        for line in kpi_lib.render_trend(last=5):
            S.append(line)
        S.append('')
    except Exception:
        pass
    S.append('> 完整时间线 / 招式表 / 数据可信度：`%s`' % os.path.basename(detail_path))

    io.open(out_path, 'w', encoding='utf-8').write(lang.tr('\n'.join(S)))
    print('已写 %s（%d 行）+ 明细 %d 行' % (out_path, len(S), len(L)))
    return 0


if __name__ == '__main__':
    cap = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'captures', 'replay2.jsonl')
    if '--out' in sys.argv:
        out = sys.argv[sys.argv.index('--out') + 1]
    else:
        import time as _t
        desk = os.path.join(os.path.expanduser('~'), 'Desktop', '回放分析报告')
        os.makedirs(desk, exist_ok=True)
        base = os.path.splitext(os.path.basename(cap if len(sys.argv) > 1 else 'capture'))[0]
        out = os.path.join(desk, '%s_%s.md' % (base, _t.strftime('%m%d_%H%M')))
    sys.exit(build(cap, out))
