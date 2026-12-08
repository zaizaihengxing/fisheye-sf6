# -*- coding: utf-8 -*-
"""L2 时间片占比：这一局实际打了多少秒，我有多少时间比对面有利。

口径（全部来自采集，不依赖帧数判定）：
  * 对局帧 = situation_lib 的 gameplay 帧（已剔除回合结算待机 412/413）
             且 双方 vital > 0（剔除 KO 之后的演出 / 胜利待机）。
  * 局面归类直接取 situation_lib 的 `situation`，它只按**双方状态类**判定
    （不可动 / 有利 / 被压 / 不利 / 均势 / 演出 / 待确认），**不用 adv 数值**，
    所以不受相对帧数口径问题影响。
  * 秒数 = 帧数 / 60（采集 60fps）。

红线路线：本模块只做“时间占比”这一层统计，不判定帧数、不给建议。
相对帧数分布另见 situation_lib.adv_slice()。
"""
import situation_lib as S

FPS = 60.0
ORDER = ['有利', '均势', '不利', '被压', '不可动', '演出', '待确认']


def load(path):
    """读采集并建 L1 局面。返回 (head, rows, res)。"""
    head, rows = S.load_capture(path)
    res = S.build(rows, head=head)
    return head, rows, res


def is_live(row, frame):
    """有效对局帧：L1 判为对局，且双方都还没 KO。"""
    if not frame.get('gameplay'):
        return False
    v1 = row.get('p1_vital_new')
    v2 = row.get('p2_vital_new')
    if v1 is not None and v1 <= 0:
        return False
    if v2 is not None and v2 <= 0:
        return False
    return True


def _pack(counts, n_live, n_ko, n_result):
    secs = {k: round(v / FPS, 1) for k, v in counts.items()}
    ratio = {k: round(v / n_live, 4) if n_live else 0.0 for k, v in counts.items()}
    return {
        'n_live': n_live,
        'seconds': round(n_live / FPS, 1),
        'counts': dict(counts),
        'secs': secs,
        'ratio': ratio,
        'n_ko_excluded': n_ko,
        'n_result_excluded': n_result,
    }


def slice_overall(rows, res):
    """整场时间片（剔除结算待机与 KO 后帧）。"""
    frames = res['frames']
    counts = {k: 0 for k in ORDER}
    n_live = n_ko = n_result = 0
    for row, f in zip(rows, frames):
        if not f.get('gameplay'):
            n_result += 1
            continue
        if not is_live(row, f):
            n_ko += 1
            continue
        n_live += 1
        counts[f['situation']] = counts.get(f['situation'], 0) + 1
    return _pack(counts, n_live, n_ko, n_result)


def slice_by_round(rows, res):
    """按局拆分。round 字段来自采集（0 起），报告里写“第N局”。"""
    frames = res['frames']
    acc = {}
    for row, f in zip(rows, frames):
        rd = row.get('round')
        a = acc.setdefault(rd, {'counts': {k: 0 for k in ORDER},
                                'n_live': 0, 'n_ko': 0, 'n_result': 0})
        if not f.get('gameplay'):
            a['n_result'] += 1
            continue
        if not is_live(row, f):
            a['n_ko'] += 1
            continue
        a['n_live'] += 1
        a['counts'][f['situation']] = a['counts'].get(f['situation'], 0) + 1
    out = {}
    for rd, a in sorted(acc.items(), key=lambda x: (x[0] is None, x[0])):
        out[rd] = _pack(a['counts'], a['n_live'], a['n_ko'], a['n_result'])
    return out


def summary_line(pack):
    """一句话结论：多少秒里我方有利多少秒。"""
    s = pack['secs']
    return '有效对局 %.1f 秒：我方有利 %.1f 秒（%.0f%%），对手有利 %.1f 秒（%.0f%%），我方不可动 %.1f 秒（%.0f%%）' % (
        pack['seconds'],
        s.get('有利', 0), 100 * pack['ratio'].get('有利', 0),
        s.get('不利', 0) + s.get('被压', 0),
        100 * (pack['ratio'].get('不利', 0) + pack['ratio'].get('被压', 0)),
        s.get('不可动', 0), 100 * pack['ratio'].get('不可动', 0))


def render(overall, by_round=None):
    """报告用 markdown。"""
    lines = []
    lines.append('| 局面 | 帧数 | 秒 | 占比 |')
    lines.append('|---|---|---|---|')
    for k in ORDER:
        c = overall['counts'].get(k, 0)
        if not c:
            continue
        lines.append('| %s | %d | %.1f | %.1f%% |' % (
            k, c, overall['secs'].get(k, 0), 100 * overall['ratio'].get(k, 0)))
    lines.append('')
    lines.append('> 有效对局 **%.1f 秒**（%d 帧 @60fps）。已剔除：回合结算待机 %d 帧、KO 之后 %d 帧。' % (
        overall['seconds'], overall['n_live'],
        overall['n_result_excluded'], overall['n_ko_excluded']))
    lines.append('> 局面按**双方状态类**归类（不可动 / 有利 / 被压 / 不利 / 均势 / 演出 / 待确认），不依赖相对帧数数值。')
    lines.append('> 「有利」= 对手不可动，或我方出招而对手在防御 / 中立；「不可动」= 我方处于受击 / 倒地 / 硬直。')
    if by_round:
        lines.append('')
        lines.append('**按局拆分**')
        lines.append('')
        lines.append('| 局 | 有效对局 | 有利 | 均势 | 不利 | 被压 | 不可动 | 演出 | 待确认 |')
        lines.append('|---|---|---|---|---|---|---|---|---|')
        for rd, p in by_round.items():
            label = ('第%d局' % (rd + 1)) if isinstance(rd, int) else '回合未知'
            cells = []
            for k in ORDER:
                c = p['counts'].get(k, 0)
                cells.append('%.1fs' % p['secs'].get(k, 0) if c else '—')
            lines.append('| %s | %.1fs | %s |' % (label, p['seconds'], ' | '.join(cells)))
    return lines


if __name__ == '__main__':
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else 'captures/auto_045905.jsonl'
    head, rows, res = load(path)
    ov = slice_overall(rows, res)
    br = slice_by_round(rows, res)
    print(summary_line(ov))
    print()
    for ln in render(ov, br):
        print(ln)
