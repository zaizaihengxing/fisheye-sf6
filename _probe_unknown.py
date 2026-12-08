# -*- coding: utf-8 -*-
"""只读探针：扫回放里指定角色「未映射动作号」，输出时间戳供肉眼判定。

用法：
    python _probe_unknown.py <回放.jsonl> [角色key] [--min-frames N]

    - 角色key 默认 cammy（可用 ken/cammy/aki/luke/... 或 esf 键）
    - --min-frames N  只列持续 >= N 帧的动作段（默认 1，即全列）

输出：每个未映射动作段一行——
    [回放秒数] 游戏时钟剩余 动作号(持续帧数)

    - 回放秒数 = 相对回放第一帧的秒数（视频/回放条进度）
    - 游戏时钟 = 该段出现时 timer 字段（复盘里看的倒计时）

不写任何文件、不改任何数据。
"""
import sys, os, json
from collections import OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass
import action_lib as al


def main():
    args = [a for a in sys.argv[1:]]
    if not args:
        print('用法: python _probe_unknown.py <回放.jsonl> [角色key] [--min-frames N]')
        return 1
    path = args[0]
    char = 'cammy'
    min_frames = 1
    for a in args[1:]:
        if a == '--min-frames':
            min_frames = int(args[args.index(a) + 1])
        elif not a.startswith('--') and not a.isdigit():
            char = a

    rows = [json.loads(l) for l in open(path, encoding='utf-8') if l.strip()]
    if not rows:
        print('空回放')
        return 1
    head = rows[0] if rows[0].get('head') else {}
    data = rows[1:]
    if not data:
        print('无帧数据')
        return 1

    # 角色归属：head 里 char_id / p1 / p2
    p1 = head.get('p1', '')
    p2 = head.get('p2', '')
    # 目标角色在 p1 还是 p2
    side = None
    if _norm(p1) == _norm(char):
        side = 'p1'
    elif _norm(p2) == _norm(char):
        side = 'p2'
    else:
        # 都没对上，用 head 里 char_id 顺序猜：默认当 p2
        side = 'p2'
    action_field = '%s_action' % side

    # 游戏内 char_id → 角色名（尽力）
    def rolename():
        if side == 'p1':
            return p1 or char
        return p2 or char

    t0 = data[0].get('t') if data[0].get('t') is not None else None

    # 扫描，把连续相同动作号合并成段
    segments = []  # (start_idx, end_idx, action, start_timer, end_timer)
    cur_action = None
    cur_start = None
    for i, r in enumerate(data):
        a = r.get(action_field)
        if a is not None and a != -1 and str(a).strip() != '' and a != 'None':
            a = int(a)
        else:
            a = None
        if a != cur_action:
            if cur_action is not None:
                segments.append((cur_start, i - 1, cur_action))
            cur_action = a
            cur_start = i
    if cur_action is not None:
        segments.append((cur_start, len(data) - 1, cur_action))

    print('=== 回放: %s | 目标角色: %s (%s) | 未映射动作号时间戳 ===' % (os.path.basename(path), rolename(), side))
    print('（回放秒 = 相对首帧；时钟 = 游戏倒计时）')
    print()

    shown = 0
    for s, e, a in segments:
        n = e - s + 1
        if n < min_frames:
            continue
        kd, _ = al.kind(char, a)
        if kd != '未知':
            continue
        # 时间戳
        start_t = data[s].get('t')
        end_t = data[e].get('t')
        sec = None
        if t0 is not None and start_t is not None:
            sec = round(start_t - t0, 2)
        timer_s = data[s].get('timer')
        timer_e = data[e].get('timer')
        timer_str = ''
        if timer_s is not None:
            timer_str = ' 时钟[%s' % timer_s
            if timer_e is not None and timer_e != timer_s:
                timer_str += '→%s]' % timer_e
            else:
                timer_str += ']'
        sec_str = ('%6.2fs' % sec) if sec is not None else '   ??s'
        print('  %s%s  动作号 %4d  （持续 %d 帧）' % (sec_str, timer_str, a, n))
        shown += 1

    if shown == 0:
        print('  （未发现未映射动作号）')
    else:
        print()
        print('  共 %d 段未映射动作。对着回放秒/游戏时钟肉眼判定语义，攒够再定。' % shown)
    return 0


def _norm(s):
    return str(s or '').strip().lower()


if __name__ == '__main__':
    sys.exit(main())
