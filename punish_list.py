# -*- coding: utf-8 -*-
"""防住反打全记录：每个「对手出招+我防住」逐条算窗口、最优反打、我实际做了什么、漏掉损失。

口径（只信两类来源，缺了就标「未知」，不猜）：
  窗口：adv_measured（顿帧实测）优先；其次 adv_block（原生表，已对表校准）。
       第三方帧表在 timeline_lib 里就进不了 adv_block，宁缺毋滥。
  最优反打：统一走 punish_window.is_punishable（起手 + 射程过滤）；
       伤害若来自帧表（damage_source=帧表）标「仅参考」。
  我实际做了什么：窗口内（或略宽）我方下一个交手事件，
       命中 = 正确反打；没中 = 抢了但没中；起手晚于窗口 = 反打了但慢；没有 = 没还手。
"""
import sf6db

REACT_GRACE = 12  # 窗口结束后再多看这么多帧，分辨「慢了」还是「根本没还手」


def _damage_mark(best):
    """最优招的伤害来源标注：帧表来源不能当真值。"""
    if not best:
        return ''
    aid = str(best.get('aid') or '').lstrip('A')
    m = ((sf6db.chars().get('cammy') or {}).get('moves') or {}).get(aid) or {}
    return '（帧表，仅参考）' if (m.get('damage_source') or '') == '帧表' else ''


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
        adv = ms if isinstance(ms, int) else e.get('adv_block')
        adv_src = ('实测' if isinstance(ms, int)
                   else ('原生表' if isinstance(adv, int) else '未知'))
        window = -adv if isinstance(adv, int) and adv < 0 else None
        ok, best, why = False, None, '窗口未知'
        if window:
            from punish_window import is_punishable
            ok, best, why = is_punishable(adv, e.get('dist'))
            if not ok:
                best, why = None, why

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

        loss = None
        if ok and not (my_after and my_after.get('hit')):
            loss = best.get('damage') or 0
        rows.append({
            'stamp': e['stamp'], 'frame': e['frame'],
            'cmd': cmd if cmd != '?' else '（未识别）',
            'adv': adv, 'adv_src': adv_src, 'window': window,
            'dist': e.get('dist'), 'ok': ok, 'why': why,
            'best': best, 'mark': _damage_mark(best) if best else '',
            'did': did, 'loss': loss,
        })

    n_ok = sum(1 for r in rows if r['ok'])
    n_taken = sum(1 for r in rows if r['did'].startswith('正确反打'))
    missed = [r for r in rows if r['ok'] and not r['did'].startswith('正确反打')]
    summary = {
        'blocked': len(rows),
        'punishable': n_ok,
        'taken': n_taken,
        'missed': len(missed),
        'loss': sum(r['loss'] or 0 for r in missed),
        'loss_marks': any(r['mark'] for r in missed),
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
    out.write('防住 %d 次，可反打 %d，抓住 %d，漏 %d，损失约 %d\n\n' % (
        s['blocked'], s['punishable'], s['taken'], s['missed'], s['loss']))
    for r in rows:
        out.write('%s %s 窗口%s(%s) 距离%s 可反打%s 我:%s 损失%s\n' % (
            r['stamp'], r['cmd'], r['window'], r['adv_src'], r['dist'],
            '是' if r['ok'] else '否', r['did'],
            (str(r['loss']) + r['mark']) if r['loss'] else '—'))
    out.close()
    print('written punish_list_out.txt')
    return 0


if __name__ == '__main__':
    import sys
    sys.exit(main(sys.argv[1:]))
