# -*- coding: utf-8 -*-
"""反应与被打归因：从采集数据算「为什么被打中」。

    python yunao.py react <采集文件>

原理（不需要画面）：
  · 找到血量下降的那一帧 = 被打中
  · 往前找对手这招的起手帧 → 起手到命中的帧数 = 对手用了几帧
  · 看这段时间里我方输入：
       有攻击/跳     → 乱动（被择中 / 抢招）
       有防御        → 防了但慢了
       什么都没按     → 没动
  · 命中瞬间我方处于防御硬直 → 被压（frame trap）
"""
import json
import os
import sys
from collections import Counter

STATE_IDS = {1, 2, 4, 5, 6, 7, 9, 10, 11, 13, 15, 17, 18, 33, 34, 35, 36, 37, 38, 40, 41,
             174, 175, 176, 855}

# 输入位
BIT_UP, BIT_DOWN, BIT_LEFT, BIT_RIGHT = 1, 2, 4, 8
# 攻击键位（SF6 常见编码：高位表示按键）
ATTACK_BITS = 0x100 | 0x200 | 0x400 | 0x800 | 0x1000 | 0x2000 | 0x4000 | 0x8000


def load(path):
    rows, head = [], {}
    prev = None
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
            continue
        k = {a: b for a, b in r.items() if a != 't'}
        if k == prev:
            continue    # 暂停/重复帧：去掉再分析
        prev = k
        rows.append(r)
    return rows, head


def action_start(rows, i, side):
    """从第 i 帧往前，找对手当前动作开始的那一帧"""
    key = 'p%d_action' % side
    a = rows[i].get(key)
    j = i
    while j > 0 and rows[j - 1].get(key) == a:
        j -= 1
    return j


def inputs_between(rows, a, b, side=1):
    key = 'p%d_pl_input_new' % side
    vals = []
    for k in range(max(0, a), min(len(rows), b + 1)):
        v = rows[k].get(key)
        if isinstance(v, int):
            vals.append(v)
    return vals


def classify(rows, i, opp_side=2):
    """判断第 i 帧被打中时的情形"""
    r = rows[i]
    atk = r.get('p%d_action' % opp_side)
    start = action_start(rows, i, opp_side)
    used = i - start               # 对手从起手到命中用了几帧
    ins = inputs_between(rows, start, i, 3 - opp_side)
    any_input = [v for v in ins if v]
    attacks = [v for v in ins if v & ATTACK_BITS]
    guards = [v for v in ins if (v & BIT_LEFT or v & BIT_RIGHT) and not (v & ATTACK_BITS)]
    jumps = [v for v in ins if v & BIT_UP]

    # 命中瞬间是否已在防御硬直里
    prev = rows[max(0, i - 1)]
    my = 3 - opp_side
    in_guard = (prev.get('p%d_guard_st' % my) or 0) != 0 or (prev.get('p%d_guard_time' % my) or 0) > 0
    my_act = prev.get('p%d_action' % my)
    my_attacking = isinstance(my_act, int) and my_act not in STATE_IDS

    if in_guard:
        kind = '被压（防御硬直中被二段/加帧打中）'
    elif attacks:
        kind = '乱动（对面出招时我按了攻击）'
    elif jumps:
        kind = '乱动（对面出招时我跳了）'
    elif guards:
        kind = '防晚了（按了防御但没赶上）'
    elif any_input:
        kind = '乱动（有输入但没防住）'
    else:
        kind = '没动（全程无输入）'

    return {
        'frame': i,
        'atk_action': atk,
        'used_frames': used,
        'my_action': my_act,
        'input_count': len([v for v in ins if v]),
        'kind': kind,
    }


def hp_drop_hits(rows, me_side):
    """血量下降 → 真实命中的帧号。
    口径（阿鬼场实测校准）：真命中 = 带顿帧且一次结算 ≥200；
    顿帧内每行只掉 1 血的是毒/刮血（观察最大 169），无顿帧 ≥500 的
    一次结算是投技——两者之外的小额掉血不计入归因。"""
    hp_key = 'p%d_vital_new' % me_side
    hs_key = 'p%d_hit_stop' % me_side
    hits = []
    for i in range(1, len(rows)):
        prev = rows[i - 1].get(hp_key)
        cur = rows[i].get(hp_key)
        if not (isinstance(prev, int) and isinstance(cur, int) and cur < prev):
            continue
        drop = prev - cur
        hs = max([v for v in (rows[i].get(hs_key), rows[i - 1].get(hs_key))
                  if isinstance(v, int)] or [0])
        if hs > 0:
            if drop >= 200:
                hits.append(i)
        elif drop >= 500:
            hits.append(i)
    return hits


def analyze(path):
    """返回结构化归因结果（供报告使用）。"""
    rows, head = load(path)
    ids = (head.get('char_id') or [None, None])
    me_side = 2 if ids[1] == 9 else 1
    hits = hp_drop_hits(rows, me_side)
    out = []
    for i in hits:
        info = classify(rows, i, 3 - me_side)
        out.append(info)
    return {'me_side': me_side, 'hits': out, 'rows': rows}


def main(argv):
    if not argv:
        print('用法：python yunao.py react <采集文件>')
        return 1
    path = argv[0]
    if not os.path.exists(path):
        print('文件不存在：%s' % path)
        return 1
    rows, head = load(path)
    if not rows:
        print('没有数据')
        return 1

    # 血量下降 = 我被打中（用角色 id 判断我是哪一侧）
    ids = (head.get('char_id') or [None, None])
    me_side = 2 if ids[1] == 9 else 1
    hits = hp_drop_hits(rows, me_side)

    print('```')
    print('采集文件   %s' % os.path.basename(path))
    print('总帧数     %d' % len(rows))
    print('我被打中   %d 次' % len(hits))
    print()

    if hits:
        kinds = Counter()
        for i in hits[:12]:
            info = classify(rows, i, 3 - me_side)
            kinds[info['kind']] += 1
            print('【第 %d 帧】对手动作 %s，起手到命中 %d 帧' % (
                info['frame'], info['atk_action'], info['used_frames']))
            print('  我方动作 %s，这段时间输入 %d 帧' % (info['my_action'], info['input_count']))
            print('  归因     %s' % info['kind'])
        print()
        print('归因汇总：')
        for k, v in kinds.most_common():
            print('  %-34s %d 次' % (k, v))
    else:
        print('这段数据里我没有掉血')
    print('```')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
