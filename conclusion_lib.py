# -*- coding: utf-8 -*-
"""从数据自动生成结论（不依赖任何人的主观判断）。

规则示例：
  · 统计防守选项占比 → 对手最常用什么 → 建议用克制它的招
  · 我出手被防后负得最多的招 → 最危险的招
  · 我防住且可确反但没反打的次数/伤害 → 漏了多少
  · 被打归因占比 → 最该改的习惯

每条结论都必须带上产生它的数字。
"""
from collections import Counter


def _bucket(opt):
    """把防守选项归类（排除「结果」类的描述）"""
    if not opt:
        return None
    if '防不了' in opt or '被打穿' in opt:
        return None               # 这不是选项，是结果
    if opt.startswith('按后'):
        return '按住后退防守'
    if opt.startswith('抢'):
        return '抢招'
    if '拆投' in opt:
        return '拆投'
    if '多键' in opt:
        return '多键（拆投/特殊）'
    if opt.startswith('完全不动'):
        return '完全不动'
    return None


def _safe_fast_moves(n=3, char='cammy'):
    """从帧表取「最快且被防安全」的招，替代硬编码"""
    import json
    import os
    HERE = os.path.dirname(os.path.abspath(__file__))
    try:
        idm = json.load(open(os.path.join(HERE, 'idmap-master.json'), encoding='utf-8'))
    except Exception:
        return []
    out = []
    for v in ((idm.get(char) or {}).get('moves') or {}).values():
        fr = v.get('frame') or {}
        su, blk = fr.get('startup'), fr.get('block')
        if isinstance(su, int) and isinstance(blk, int) and blk >= -2:
            out.append((su, v.get('command'), blk, fr.get('damage')))
    out.sort(key=lambda x: (x[0], str(x[1])))
    seen, res = set(), []
    for su, cmd, blk, dmg in out:
        if cmd in seen:
            continue
        seen.add(cmd)
        res.append('%s(%d帧)' % (cmd, su))
        if len(res) >= n:
            break
    return res


def _reaction_frames():
    """反应帧：优先用采集实测，没有则用默认常数（并标注）"""
    import json
    import os
    HERE = os.path.dirname(os.path.abspath(__file__))
    default = 13
    try:
        cal = json.load(open(os.path.join(HERE, 'data', 'calibration.json'), encoding='utf-8'))
        # 预留：如果有实测反应数据，从这里取
        r = cal.get('__reaction__')
        if isinstance(r, list) and r:
            return int(sum(r) / len(r)), '实测 %d 次' % len(r)
    except Exception:
        pass
    return default, '默认常数（未实测）'


def conclusions(events, whiffs, reactions, me='我'):
    """返回 [(结论文字, 依据文字), ...]"""
    out = []
    from punish_window import is_punishable

    # 1) 对手防守选项分布（只统计真正的选项）
    opts = Counter()
    unblockable = 0
    for e in events:
        if e['attacker'] != me:
            continue
        o = (e.get('def_option') or '')
        b = _bucket(o)
        if b:
            opts[b] += 1
        elif '防不了' in o or '被打穿' in o:
            unblockable += 1
    total = sum(opts.values())
    if total:
        top, n = opts.most_common(1)[0]
        pct = n * 100 // total
        fast = _safe_fast_moves(3)
        fast_txt = '、'.join(fast) if fast else '（帧表里没有可用招）'
        advice = {
            '抢招': '建议用能打康的中速招；你手上最快且被防安全的是 %s' % fast_txt,
            '按住后退防守': '建议用被防安全的招继续压：%s' % fast_txt,
            '拆投': '建议用打康的 7~8 帧招，或先防一手罚他的拆',
            '完全不动': '建议直接用最快的确反招打他：%s' % fast_txt,
        }.get(top, '按分布选择对策')
        out.append(('对手最常用「%s」（%d/%d，%d%%），%s' % (top, n, total, pct, advice),
                    '依据：%d 次我出手后的防守选项统计' % total))
    if unblockable:
        out.append(('另有 %d 次打中时我在出招/收招中（防不了，不是防守选择）' % unblockable,
                    '依据：命中瞬间的动作号不是待机/防御'))

    # 2) 我最危险的招（被防负得最多且用得最多）
    danger = Counter()
    for e in events:
        if e['attacker'] != me or e['hit']:
            continue
        b = e.get('adv_block')
        if isinstance(b, int) and b < 0:
            danger[e['cmd']] += 1
    if danger:
        cmd, n = danger.most_common(1)[0]
        blocks = [e.get('adv_block') for e in events
                  if e['attacker'] == me and e['cmd'] == cmd and isinstance(e.get('adv_block'), int)]
        worst = min(blocks) if blocks else None
        out.append(('%s 被防后被罚最大（%+d 帧），本场被防 %d 次' % (cmd, worst, n),
                    '依据：该招所有被防记录的帧表值'))

    # 3) 漏确反
    opp_blocks = [e for e in events if e['attacker'] != me and not e['hit']]
    pun = []
    for e in opp_blocks:
        ok, best, why = is_punishable(e.get('adv_block'), e.get('dist'))
        if ok:
            pun.append((e, best, why))
    if opp_blocks:
        from punish_window import module_ok, last_error
        if not module_ok():
            out.append(('⚠ 确反判据模块不可用（%s），本场「可确反」统计不可信' % last_error(),
                        '依据：punish_calc 导入或执行失败'))
        out.append(('我防住 %d 次，其中可确反 %d 次'
                    % (len(opp_blocks), len(pun)),
                    '依据：被防为负 且 存在射程够、起手够快的招'))

    # 4) 被打归因
    if reactions:
        kinds = Counter(r['kind'] for r in reactions)
        top, n = kinds.most_common(1)[0]
        out.append(('被打最多的是「%s」（%d/%d）' % (top, n, len(reactions)),
                    '依据：逐次被打的输入位归因'))

    # 5) 挥空机会
    theirs = [w for w in whiffs if w['who'] != '我']
    good = [w for w in theirs if w['verdict'] == '可差合']
    if theirs:
        rf, rsrc = _reaction_frames()
        out.append(('对手挥空 %d 次，其中 %d 次我可以差合'
                    % (len(theirs), len(good)),
                    '依据：收招 >= 反应 %d 帧（%s）+ 出招 5 帧' % (rf, rsrc)))

    return out


def render(out):
    lines = []
    for i, (text, basis) in enumerate(out, 1):
        lines.append('%d. %s' % (i, text))
        lines.append('   > %s' % basis)
    return lines
