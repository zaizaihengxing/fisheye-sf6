# -*- coding: utf-8 -*-
"""防住反打全记录：每个「对手出招+我防住」逐条算窗口、最优反打、我实际做了什么、漏掉损失。

口径（只信采集实测，缺了就标「未知」，不猜）：
  窗口：只用 adv_measured（顿帧实测）。街霸6有卡帧机制——表值算负、最速操作
       实际能卡出 +1——所以 adv_block（原生表）只能作参照展示，绝不进判定。
       采集缺失 = 窗口未知，不判可反打、不算漏、不算损失。
       采集为正 = 对手有利帧，明确显示，不丢成「—」。
  最优反打：统一走 punish_window.is_punishable（起手 + 射程过滤）；
       伤害与起手帧各自带来源：实测=确定值，原生=对表校准，帧表=仅参考/待实测。
       起手帧来自帧表或来源未知的招只进「参考」，不进正式推荐。
  我实际做了什么：窗口内（或略宽）我方下一个交手事件，
       命中 = 正确反打；没中 = 抢了但没中；起手晚于窗口 = 反打了但慢；没有 = 没还手。
  漏的原因（只对可反打但没抓住的）：没还手=不知道能反；反打了但慢=按晚了；
       抢了没中=按错了。三类对应不同训练方法，不许混成一个「漏 N 次」。
"""
import sf6db

REACT_GRACE = 12  # 窗口结束后再多看这么多帧，分辨「慢了」还是「根本没还手」


def _move_sources(best):
    """最优招的伤害 / 起手帧来源，各自独立。查不到标「未知」，不猜。"""
    if not best:
        return '未知', '未知'
    aid = str(best.get('aid') or '').lstrip('A')
    m = ((sf6db.chars().get('cammy') or {}).get('moves') or {}).get(aid) or {}
    frames = m.get('frames') or {}
    return (m.get('damage_source') or '未知',
            frames.get('source') or m.get('startup_source') or '未知')


def _src_mark(src, kind):
    """来源 -> 显示标注。kind: 'damage' | 'startup'。"""
    if src == '实测':
        return ''
    if src in ('原生', '原生表'):
        return '（对表）'
    if src == '帧表':
        return '（帧表，仅参考）' if kind == 'damage' else '（帧表，待实测）'
    return '（来源未知）'


def analyze(ev):
    """返回 (rows, summary)。rows 每条一个防住节点；summary 汇总。"""
    rows = []
    for e in ev:
        if e['attacker'] != '对手' or e['hit']:
            continue
        cmd = e.get('cmd') or '?'
        if cmd.startswith('投'):
            continue
        if not (e.get('opp_reaction') or '').startswith('防住'):
            continue    # 挥空/我没防的归 1.6 差合，不在这里混
        ms = e.get('adv_measured')
        # 只用采集实测；原生表只作参照展示，绝不进判定（卡帧会让表值结论反向）
        adv = ms if isinstance(ms, int) and not isinstance(ms, bool) else None
        ref = e.get('adv_block')  # 原生表参照值，仅展示
        if adv is None:
            adv_src = '采集缺失'
            why = '采集帧数缺失，窗口未知'
        elif adv > 0:
            adv_src = '采集（对手有利 +%d）' % adv
            why = '对手有利帧，不可确反'
        elif adv == 0:
            adv_src = '采集（平帧）'
            why = '平帧，不可确反'
        else:
            adv_src = '采集实测'
            why = '窗口待判'
        window = -adv if isinstance(adv, int) and adv < 0 else None
        ok, best = False, None
        if window:
            from punish_window import is_punishable
            ok, best, why = is_punishable(adv, e.get('dist'))
            if not ok:
                best = None

        scan_end = e['frame'] + ((window or 0) + REACT_GRACE if window else 25)
        my_after = None
        for x in ev:
            if x['attacker'] == '我' and e['frame'] < x['frame'] <= scan_end:
                my_after = x
                break
        did = '—'
        if my_after:
            delay = my_after['frame'] - e['frame']
            mcmd = my_after.get('cmd') or '?'
            if my_after.get('hit'):
                did = '正确反打（%s，%d 伤害）' % (mcmd, my_after.get('damage') or 0)
            elif window and delay > window:
                did = '反打了（%s）但慢 %d 帧' % (mcmd, delay - window)
            else:
                did = '抢了 %s（晚 %d 帧），没中' % (mcmd, delay) if window else '抢了 %s，没中' % mcmd
        elif window:
            did = '没还手'

        # 漏的原因：只对「可反打但没抓住」归类，三类对应不同练法
        missed = ok and not (my_after and my_after.get('hit'))
        miss_kind = ''
        if missed:
            if not my_after:
                miss_kind = '不知道能反'
            elif window and delay > window:
                miss_kind = '按晚了'
            else:
                miss_kind = '按错了'

        dmg_src, start_src = _move_sources(best)

        # 来源未知的损失不填数，宁可空着；帧表来源带标注填「仅参考」
        loss = None
        if missed and dmg_src != '未知':
            loss = best.get('damage') or 0

        # 起手帧只有实测/原生才进正式推荐；帧表或未知降级为参考
        trusted = ok and start_src in ('实测', '原生', '原生表')
        rows.append({
            'stamp': e['stamp'], 'frame': e['frame'],
            'cmd': cmd if cmd != '?' else '（未识别）',
            'adv': adv, 'adv_src': adv_src, 'adv_ref': ref, 'window': window,
            'dist': e.get('dist'), 'ok': ok, 'why': why,
            'best': best, 'trusted': trusted,
            'dmg_src': dmg_src, 'start_src': start_src,
            'dmg_mark': _src_mark(dmg_src, 'damage') if best else '',
            'start_mark': _src_mark(start_src, 'startup') if best else '',
            'did': did, 'miss_kind': miss_kind, 'loss': loss,
        })

    n_ok = sum(1 for r in rows if r['ok'])
    n_taken = sum(1 for r in rows if r['did'].startswith('正确反打'))
    missed = [r for r in rows if r['ok'] and not r['did'].startswith('正确反打')]
    miss_kinds = {}
    for r in missed:
        k = r['miss_kind'] or '未知'
        miss_kinds[k] = miss_kinds.get(k, 0) + 1
    summary = {
        'blocked': len(rows),
        'punishable': n_ok,
        'taken': n_taken,
        'missed': len(missed),
        'miss_kinds': miss_kinds,
        'loss': sum(r['loss'] or 0 for r in missed),
        'loss_marks': any(r['dmg_src'] == '帧表' for r in missed),
        'loss_unknown': sum(1 for r in missed if r['dmg_src'] == '未知'),
        'trusted': sum(1 for r in rows if r['trusted']),
        'pending': sum(1 for r in rows if r['ok'] and not r['trusted']),
        'unmeasured': sum(1 for r in rows if r['adv_src'] == '采集缺失'),
    }
    return rows, summary


def main(argv):
    import sys
    if not argv:
        print(__doc__)
        return 1
    import timeline_lib
    a = timeline_lib.analyze(argv[0])
    rows, s = analyze(a['events'])
    import io
    out = io.open('punish_list_out.txt', 'w', encoding='utf-8')
    k = s['miss_kinds']
    out.write('防住 %d 次（采集缺失 %d），可反打 %d（扎实 %d / 待实测 %d），抓住 %d，漏 %d（不知道能反 %d / 按晚了 %d / 按错了 %d），损失约 %d\n\n' % (
        s['blocked'], s['unmeasured'], s['punishable'], s['trusted'], s['pending'],
        s['taken'], s['missed'],
        k.get('不知道能反', 0), k.get('按晚了', 0), k.get('按错了', 0), s['loss']))
    for r in rows:
        ref = ('原生参照 %+d（不计入判定）' % r['adv_ref']) if isinstance(r['adv_ref'], int) else ''
        out.write('%s %s 窗口%s(%s%s) 距离%s 可反打%s 我:%s 漏因:%s 损失%s\n' % (
            r['stamp'], r['cmd'], r['window'] if r['window'] else '未知',
            r['adv_src'], ('；' + ref) if ref else '', r['dist'],
            '是' if r['ok'] else '否', r['did'], r['miss_kind'] or '—',
            (str(r['loss']) + r['dmg_mark']) if r['loss'] else '—'))
    out.close()
    print('written punish_list_out.txt')
    return 0


if __name__ == '__main__':
    import sys
    sys.exit(main(sys.argv[1:]))
