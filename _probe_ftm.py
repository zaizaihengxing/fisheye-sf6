# -*- coding: utf-8 -*-
"""只读探针：验证 free_to_move 等「自由行动」字段能否稳定读到非空值。不改任何设置。"""
import sys, os, json, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from yuyan import Bridge
try: sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception: pass

b = Bridge()
FIELDS = ['free_to_move', 'incapacitated', 'kizetsu_timer', 'damage_sleep',
          'sukari_time', 'no_escape_time', 'reversal_time', 'cmd_ng_time',
          'input_mask_timer', 'pl_cmd_wait', 'z_move_free', 'guard_time']

print('=== 每字段连续读 10 帧，看是否有非空值 ===')
for f in FIELDS:
    vals = []
    for _ in range(10):
        r = b.req({'op': 'field.get', 'h': b.players[0], 'name': f})
        v = b.val(r)
        vals.append(v)
        time.sleep(0.01)
    nonempty = [v for v in vals if v not in (None,)]
    print('  %-18s 样例=%r 非空=%d/10' % (f, vals[0], len(nonempty)))

print()
print('=== 单帧全字段快照（P1 vs P2）===')
for i in (0, 1):
    row = {}
    for f in FIELDS:
        row[f] = b.val(b.req({'op': 'field.get', 'h': b.players[i], 'name': f}))
    print('  P%d: %s' % (i+1, json.dumps(row, ensure_ascii=False)))
