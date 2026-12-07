# -*- coding: utf-8 -*-
"""从采集里学参数，再把参数喂给帧数模型。

架构（按用户要求）：
  采集器（主）→ 观测事实 → 校准表 → 模型用校准值推算

观测到的事实（全部来自游戏内存，不是表）：
  · 发生帧  = 接触时的 ActionFrame + 1
  · 顿帧    = 接触瞬间的最大 HitStop
  · 有利帧  = 双方 act_st 变化之差（都能在 40 帧内回到可行动时才算）
  · 结果    = 防守方掉血（命中）/ 没掉血（被防）

    python learn_lib.py captures/*.jsonl      # 学
    python learn_lib.py --show 2MK            # 看某招学到的值
"""
import glob
import json
import os
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
STORE = os.path.join(HERE, 'data', 'calibration.json')
GUARD = {174, 175, 176, 177, 178, 179, 180, 181, 182}


def load_store():
    if os.path.exists(STORE):
        try:
            return json.load(open(STORE, encoding='utf-8'))
        except Exception:
            return {}
    return {}


def save_store(d):
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    json.dump(d, open(STORE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


def load_rows(path):
    rows = []
    for line in open(path, encoding='utf-8', errors='ignore'):
        line = line.strip()
        if not line.startswith('{') or '"head"' in line:
            continue
        try:
            rows.append(json.loads(line))
        except Exception:
            continue
    return rows


def resolve(ch, aid):
    idm = json.load(open(os.path.join(HERE, 'idmap-master.json'), encoding='utf-8'))
    mv = ((idm.get(ch) or {}).get('moves') or {}).get('A%d' % aid)
    return (mv or {}).get('command')


def observe(path, store):
    rows = load_rows(path)
    if not rows:
        return 0, 0
    head = {}
    for line in open(path, encoding='utf-8', errors='ignore'):
        if '"head"' in line:
            try:
                head = json.loads(line)
            except Exception:
                pass
            break
    ids = head.get('char_id') or [None, None]
    me_side = 2 if ids[1] == 9 else 1
    names = {1: head.get('p1'), 2: head.get('p2')}
    names[me_side] = 'cammy'

    contacts, prev = [], 0
    for i, r in enumerate(rows):
        hs = max([v for v in (r.get('p1_hit_stop'), r.get('p2_hit_stop')) if isinstance(v, int)] or [0])
        if hs > prev and prev == 0:
            contacts.append(i)
        prev = hs

    learned = 0
    measured = 0
    for k in contacts:
        r = rows[k]
        pr = rows[k - 1] if k else r
        a1, a2 = r.get('p1_action'), r.get('p2_action')
        # 攻防：谁掉血谁是防守方；都不掉血看防御标志
        d1 = r.get('p1_vital_new') != pr.get('p1_vital_new')
        d2 = r.get('p2_vital_new') != pr.get('p2_vital_new')
        if d1:
            atk, dfd, hit = 2, 1, True
        elif d2:
            atk, dfd, hit = 1, 2, True
        elif (r.get('p1_guard_st') or 0):
            atk, dfd, hit = 2, 1, False
        elif (r.get('p2_guard_st') or 0):
            atk, dfd, hit = 1, 2, False
        else:
            continue

        aid = a1 if atk == 1 else a2
        ch = names.get(atk)
        cmd = resolve(ch, aid) if ch else None
        if not cmd:
            continue
        key = '%s|%s' % (ch, cmd)
        rec = store.setdefault(key, {})

        # 发生帧（接触帧动作号 + 1）
        af = r.get('p%d_aframe' % atk)
        if isinstance(af, int) and af >= 0:
            rec.setdefault('startup', []).append(af + 1)

        # 顿帧
        hs = max([v for v in (r.get('p1_hit_stop'), r.get('p2_hit_stop')) if isinstance(v, int)] or [0])
        if hs > 0:
            rec.setdefault('hitstop', []).append(hs)

        # 有利帧（act_st 判定）
        st_a = r.get('p%d_act_st' % atk)
        st_d = r.get('p%d_act_st' % dfd)
        af_free = df_free = None
        for j in range(k + 1, min(len(rows), k + 60)):
            if af_free is None and rows[j].get('p%d_act_st' % atk) != st_a:
                af_free = j
            if df_free is None and rows[j].get('p%d_act_st' % dfd) != st_d:
                df_free = j
            if af_free and df_free:
                break
        adv = None
        if af_free and df_free and (af_free - k) <= 40 and (df_free - k) <= 40:
            v = df_free - af_free
            if abs(v) <= 40:
                adv = v
                measured += 1
        if adv is not None:
            rec.setdefault('adv_hit' if hit else 'adv_block', []).append(adv)

        learned += 1
    return learned, measured


def get_value(ch, cmd, field):
    """取校准值：返回 (值, 样本数)。样本 >=2 需众数占比 >= 0.5"""
    store = load_store()
    rec = store.get('%s|%s' % (ch, cmd)) or {}
    vals = rec.get(field) or []
    if not vals:
        return None, 0
    c = Counter(vals)
    val, n = c.most_common(1)[0]
    if len(vals) == 1:
        return val, 1
    if n / len(vals) >= 0.5:
        return val, len(vals)
    return None, len(vals)


def summarize(store, fields=('startup', 'hitstop', 'adv_hit', 'adv_block')):
    print('```')
    print('校准表（采集学到的，非帧表）')
    n = 0
    for key, rec in store.items():
        parts = []
        for f in fields:
            vals = rec.get(f) or []
            if vals:
                c = Counter(vals)
                best = c.most_common(1)[0]
                parts.append('%s=%s(%d/%d)' % (f, best[0], best[1], len(vals)))
        if parts:
            n += 1
            if n <= 20:
                print('  %-18s %s' % (key, '  '.join(parts)))
    print()
    print('共 %d 条招式有校准值' % sum(1 for k, v in store.items()
                                  if any(v.get(f) for f in fields)))
    print('```')


def main(argv):
    store = load_store()
    if '--show' in argv:
        cmd = argv[argv.index('--show') + 1]
        hits = {k: v for k, v in store.items() if k.split('|')[-1] == cmd}
        print('```')
        for k, v in hits.items():
            print('  %s' % k)
            for f, vals in v.items():
                c = Counter(vals)
                print('      %-10s %s' % (f, dict(c)))
        print('```')
        return 0

    files = [a for a in argv if a.endswith('.jsonl')]
    if not files:
        files = sorted(glob.glob(os.path.join(HERE, 'captures', '*.jsonl')))
    total_l = total_m = 0
    for f in files:
        try:
            l, m = observe(f, store)
            total_l += l
            total_m += m
        except Exception as e:
            print('跳过 %s：%s' % (os.path.basename(f), e))
    save_store(store)
    print('学会了 %d 次接触，其中 %d 次量到有利帧' % (total_l, total_m))
    summarize(store)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
