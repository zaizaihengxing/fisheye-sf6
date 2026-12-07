# -*- coding: utf-8 -*-
"""用帧数模型推算「绿冲取消」后的帧数。

依据（全部来自库/帧表，不猜）：
  · 模型公式：被防 = 防御硬直 − (持续 + 收招)
    → 反推：防御硬直 = 被防 + 持续 + 收招
  · Drive Rush Cancel：起手 9 帧、收招 15 帧（招式总表 DRIVE 段）
  · 取消时机：在判定帧（active）第一帧取消，剩余判定与收招全部作废

推算：
  取消瞬间，防守方剩余硬直 = 防御硬直 − 已过帧数（取消发生在第 1 判定帧 → 剩 blockstun）
  攻方要花：DR 起手 9 帧 + 后续招起手 N 帧
  优势 = 防守方剩余 − 攻方剩余
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DR_STARTUP = 9      # Drive Rush Cancel 起手（招式总表）


def load():
    return json.load(open(os.path.join(HERE, 'idmap-master.json'), encoding='utf-8'))


def find(ch, cmd):
    """先查 idmap，再查统一帧模型（data/framemodel.json）"""
    m = load()
    for v in ((m.get(ch) or {}).get('moves') or {}).values():
        if (v.get('command') or '').strip() == cmd:
            return v.get('frame') or {}
    # 回退：统一模型
    fp = os.path.join(HERE, 'data', 'framemodel.json')
    if os.path.exists(fp) and ch:
        model = json.load(open(fp, encoding='utf-8'))
        rec = model.get('%s|%s' % (ch, cmd))
        if rec:
            out = {}
            for k in ('startup', 'active', 'recovery', 'hit', 'block', 'damage', 'range'):
                vals = rec.get(k) or []
                if vals:
                    out[k] = vals[0][0]
            return out
    return None


def calc(ch, cmd, follow_cmd, cancel_offset=0, hit=False):
    fr = find(ch, cmd)
    if not fr:
        return None
    blk = fr.get('hit') if hit else fr.get('block')
    act = fr.get('active')
    rec = fr.get('recovery')
    if None in (blk, act, rec):
        return None
    blockstun = blk + act + rec
    # 取消发生在判定帧的第 cancel_offset+1 帧
    elapsed = cancel_offset
    def_left = blockstun - elapsed
    ff = find(ch, follow_cmd) if follow_cmd else None
    follow_startup = (ff or {}).get('startup') if ff else 0
    atk_cost = DR_STARTUP + (follow_startup or 0)
    adv = def_left - atk_cost
    # 用实测校准修正（以回放显示为准）
    offset = 0
    try:
        import drcalib_lib
        offset, _note = drcalib_lib.get_offset(cmd, follow_cmd)
    except Exception:
        pass
    return {
        'cmd': cmd, 'block': blk, 'active': act, 'recovery': rec,
        'blockstun': blockstun, 'dr': DR_STARTUP,
        'follow': follow_cmd, 'follow_startup': follow_startup,
        'adv_model': adv, 'offset': offset, 'adv': adv + offset,
    }


def main(argv):
    ch = 'cammy'
    pairs = [('2MK', '5LP'), ('2MP', '2HP'), ('5HP', '2HP'), ('5MK', '5HK'), ('2LP', '5LP')]
    print('```')
    print('绿冲取消后的帧数（模型推算）')
    print('公式：防御硬直 = 被防 + 持续 + 收招；优势 = 防御硬直 − (DR 9 + 后续招起手)')
    print()
    print('%-6s %-6s %-6s %-8s %-8s %-6s' % ('招', '被防', '持续', '防御硬直', 'DR+后续', '推算优势'))
    for cmd, follow in pairs:
        r = calc(ch, cmd, follow)
        if not r:
            continue
        print('%-6s %-6s %-6s %-8s %-8s %+d 帧' % (
            r['cmd'], '%+d' % r['block'], r['active'], r['blockstun'],
            '%d+%d' % (r['dr'], r['follow_startup']), r['adv']))
    print()
    print('说明：按「判定第一帧就取消」推算；取消越晚，优势越小。')
    print('```')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
