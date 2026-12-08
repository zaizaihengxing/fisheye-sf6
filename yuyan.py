# -*- coding: utf-8 -*-
"""鱼眼（yuyan）— SF6 数据工具，单一入口。

用法：
    python yuyan.py verify                  # 检查字段是否可读
    python yuyan.py collect [--seconds 60] [--out f.jsonl]
    python yuyan.py hits [--out hitdata.json]
    python yuyan.py measure 5MK [--no-pad]  # 测单招（动作帧/顿帧/被防）
    python yuyan.py label                   # 打印已知动作号表
    python yuyan.py read <文件>             # 分析 Lua 采集的 framerec / hitdata

设计原则：
  · 连接、字段、手柄只实现一次
  · 手柄在进程内只创建一次（避免反复插拔导致游戏认不到）
  · 输出统一 JSONL / JSON，落在 captures/ 或 data/
"""
import ctypes
import io
import json
import os
import sys
import time
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
GAME = r"D:\Program Files (x86)\Steam\steamapps\common\Street Fighter 6"
PAIR = os.path.join(GAME, 'reframework', 'data', 'sf6-web-bridge', 'pairing.txt')
CAP = os.path.join(HERE, 'captures')
DATA = os.path.join(HERE, 'data')
PORT = 47821

# ---------- 字段表（唯一来源）----------
P_FIELDS = [
    'vital_new', 'vital_max', 'focus_new', 'focus_max',
    'pl_input_new', 'pl_sw_new', 'act_st', 'act_dir', 'rl_dir',
    'combo_cnt', 'guard_st', 'guard_time', 'sp_armor', 'pl_jump_st',
    'hit_stop', 'catch_flag', 'muteki_time',
    # 打康 / 确反（2026-12-09 补）：counter_dm_flag=打康, counter_fw_flag=确反(惩罚康),
    # counter_trg=触发计数, damage_type/dmg_attr=伤害属性, just_dm_flag=精准格挡
    'counter_dm_flag', 'counter_fw_flag', 'counter_trg',
    'damage_type', 'dmg_attr', 'just_dm_flag',
]
NUMERIC = {'System.Int32', 'System.UInt32', 'System.Int16', 'System.UInt16',
           'System.Byte', 'System.SByte', 'System.Single', 'System.Int64', 'System.Boolean'}

# ---------- 帧数表（游戏本体帧差真源）----------
# 路径由 _probe_framemeter.py / _calib_adv.py 验证：训练房开「帧数表显示」后，
# TrainingManager → _tCommon → SnapShotDatas[0] → _DisplayData → FrameMeterSSData → MeterDatas[i]
#   MeterDatas[0]=P1  [1]=P2
#   StunFrame=硬直差（帧差真源）  ApperFrame=发生  WholeFrame=总帧  MeatyFrame=压起身
# 这是游戏自己算好的帧差，**不是推算值**——分析层应优先读它，读不到才退化为推算。
METER_PATH = [('_tCommon', None), ('SnapShotDatas', 0), ('_DisplayData', None),
              ('FrameMeterSSData', None), ('MeterDatas', None)]
METER_SCALARS = ['PrevFrameType', 'StartFrameData', 'WholeFrame', 'MainGauge',
                 'EndGauge', 'IsChangeSkill', 'ApperFrame', 'MeatyFrame',
                 'StunFrame', 'HighAndLowType']


def _meter_handle(b):
    """帧数表 MeterDatas 数组句柄；不在训练房/没开帧数表显示时抛异常。"""
    tm = b.req({'op': 'singleton.get', 'name': 'app.training.TrainingManager'})
    h = (tm.get('result') or {}).get('h')
    if not h:
        raise RuntimeError('TrainingManager 拿不到（不在训练房？）')
    for name, idx in METER_PATH:
        r = b.req({'op': 'field.get', 'h': h, 'name': name})
        res = r.get('result')
        if not (isinstance(res, dict) and res.get('h')):
            raise RuntimeError('帧数表路径断在 %s' % name)
        h = res['h']
        if idx is not None:
            els = (b.req({'op': 'array.get', 'h': h, 'index': idx}).get('result') or {}).get('values') or []
            if not els:
                raise RuntimeError('帧数表 %s 数组为空（帧数表显示开了吗？）' % name)
            h = els[idx].get('h')
    return h


def _read_meter(b, mh, i):
    """读某一方（i=0 P1 / 1 P2）的帧数表标量。无数据返回 None。"""
    it = b.req({'op': 'method.call', 'h': mh, 'name': 'get_Item',
                'sig': ['System.Int32'], 'args': [i]})
    ih = (it.get('result') or {}).get('h')
    if not ih:
        return None
    vals = {}
    for f in METER_SCALARS:
        vals[f] = b.val(b.req({'op': 'field.get', 'h': ih, 'name': f}))
    return vals

# 已知非招式动作号
STATE_IDS = {1: '站立', 2: '待机', 4: '站立(P2)', 5: '蹲', 6: '落地硬直', 7: '落地硬直B',
             9: '前走', 10: '前走被顶', 11: '无输入位移', 13: '后退起手', 15: '蹲/过渡',
             17: '前冲', 18: '后撤步', 33: '前跳前摇', 34: '前跳', 35: '后跳',
             37: '前跳空中', 38: '后跳空中', 40: '前跳落地', 41: '后跳落地',
             174: '防御(站)', 175: '防御(蹲)', 176: '防御(空)', 855: 'LB键动作'}
MOVE_IDS = {'600': '5LP', '604': '5MP', '606': '5HP', '609': '5LK', '612': '5MK',
            '615': '5HK', '618': '2LP', '622': '2MP', '628': '2LK', '632': '2MK'}

# ---------- 手柄（进程内唯一）----------
_PAD = None


def pad():
    global _PAD
    if _PAD is None:
        import vgamepad as vg
        _PAD = vg.VX360Gamepad()
        time.sleep(2.0)          # 等游戏枚举设备
    return _PAD


def focus_game():
    u = ctypes.windll.user32
    hits = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(h, l):
        n = u.GetWindowTextLengthW(h)
        if n:
            t = ctypes.create_unicode_buffer(n + 2)
            u.GetWindowTextW(h, t, n + 2)
            if 'Street Fighter 6' in t.value:
                hits.append(h)
        return True

    u.EnumWindows(cb, None)
    if hits:
        u.ShowWindow(hits[0], 9)
        time.sleep(0.2)
        u.SetForegroundWindow(hits[0])
        time.sleep(0.4)
        return True
    return False


# ---------- 桥（唯一连接层）----------
class Bridge:
    def __init__(self):
        code = io.open(PAIR, encoding='utf-8').read().strip()
        self.ws = websocket_client().create_connection('ws://127.0.0.1:%d' % PORT, timeout=10)
        self.ws.send(json.dumps({'op': 'hello', 'code': code}))
        r = json.loads(self.ws.recv())
        if not r.get('ok'):
            raise RuntimeError('配对失败：%s' % r)
        self._meter = None          # 惰性：帧数表句柄（训练房开帧数表显示才可用）
        self.resolve()

    def meter(self):
        """帧数表 MeterDatas 句柄（游戏本体帧差真源）。惰性解析，失败返回 None。

        训练房开「帧数表显示」且出过招后，StunFrame 才是有效值；
        没开显示/不在训练房时返回 None，调用方应降级为推算，不抛错。
        """
        if self._meter is None:
            try:
                self._meter = _meter_handle(self)
            except Exception:
                self._meter = False      # 标记「不可用」，避免每帧重试
        return self._meter or None

    def meter_row(self):
        """读双方帧数表标量 {p1: {...}, p2: {...}}；不可用时返回 None。"""
        mh = self.meter()
        if not mh:
            return None
        try:
            return {'p1': _read_meter(self, mh, 0), 'p2': _read_meter(self, mh, 1)}
        except Exception:
            return None

    def resolve(self):
        self.battle = self.hg({'op': 'type.find', 'name': 'gBattle'})
        self.splayer = self.hg({'op': 'field.get', 'h': self.battle, 'name': 'Player'})
        self.round = self.hg({'op': 'field.get', 'h': self.battle, 'name': 'Round'})
        self.judge = self.hg({'op': 'field.get', 'h': self.battle, 'name': 'Judge'})
        arr = self.hg({'op': 'field.get', 'h': self.splayer, 'name': 'mcPlayer'})
        vals = (self.req({'op': 'array.get', 'h': arr, 'index': 0}).get('result') or {}).get('values') or []
        self.players = [v['h'] for v in vals[:2]]
        self.body = [None, None]
        self.hx = [None, None]
        self.hy = [None, None]
        for i, p in enumerate(self.players):
            aP = self.hg({'op': 'field.get', 'h': p, 'name': 'mpActParam'})
            if aP:
                self.body[i] = self.hg({'op': 'field.get', 'h': aP, 'name': 'Body'})
            pos = self.hg({'op': 'field.get', 'h': p, 'name': 'pos'})
            if pos:
                self.hx[i] = self.hg({'op': 'field.get', 'h': pos, 'name': 'x'})
                self.hy[i] = self.hg({'op': 'field.get', 'h': pos, 'name': 'y'})
        self.char_id = [None, None]
        # 队伍对象（SA 槽挂在队伍上：app.cTeam.mSuperGauge）
        self.team = [None, None]
        for i, p in enumerate(self.players):
            try:
                t = self.hg({'op': 'field.get', 'h': p, 'name': 'mpTeam'})
                if t:
                    self.team[i] = t
            except Exception:
                pass
        self.online = None
        self.gamemode = None
        try:
            setting = self.hg({'op': 'field.get', 'h': self.battle, 'name': 'Setting'})
            if setting:
                self.online = self.val(self.req({'op': 'field.get', 'h': setting, 'name': 'IsOnline'}))
                self.gamemode = self.val(self.req({'op': 'field.get', 'h': setting, 'name': 'GameMode'}))
        except Exception:
            pass
        self.hf = [None, None]
        for i, p in enumerate(self.players):
            if self.body[i]:
                self.hf[i] = self.hg({'op': 'field.get', 'h': self.body[i], 'name': 'ActionFrame'})
        self.char_name = [None, None]
        try:
            r = self.req({'op': 'training.summary'})
            res = r.get('result') or {}
            if res.get('inTraining'):
                self.char_id[0] = res.get('p1FighterId')
                self.char_id[1] = res.get('p2FighterId')
                self.char_name = [_id_to_name(i) for i in self.char_id]
        except Exception:
            pass

    def req(self, o):
        self.ws.send(json.dumps(o))
        return json.loads(self.ws.recv())

    def hg(self, o):
        r = self.req(o)
        res = r.get('result')
        return res.get('h') if isinstance(res, dict) else None

    def val(self, r):
        res = r.get('result') if isinstance(r, dict) else None
        if isinstance(res, dict):
            for k in ('value', 'v'):
                if k in res:
                    return res[k]
            return None
        return res

    def action(self, i):
        if not self.body[i]:
            return None
        v = self.val(self.req({'op': 'field.get', 'h': self.body[i], 'name': 'ActionID'}))
        if v in (None, -1):
            # 句柄可能已失效（回放切场景时会换对象）→ 重新解析一次
            self.refresh_chain(i)
            if self.body[i]:
                v = self.val(self.req({'op': 'field.get', 'h': self.body[i], 'name': 'ActionID'}))
        return v

    def refresh_chain(self, i):
        try:
            p = self.players[i]
            aP = self.hg({'op': 'field.get', 'h': p, 'name': 'mpActParam'})
            if aP:
                body = self.hg({'op': 'field.get', 'h': aP, 'name': 'Body'})
                if body:
                    self.body[i] = body
            pos = self.hg({'op': 'field.get', 'h': p, 'name': 'pos'})
            if pos:
                hx = self.hg({'op': 'field.get', 'h': pos, 'name': 'x'})
                if hx:
                    self.hx[i] = hx
        except Exception:
            pass

    def action_frame(self, i):
        if not self.body[i]:
            return None
        hf = self.hg({'op': 'field.get', 'h': self.body[i], 'name': 'ActionFrame'})
        if not hf:
            return None
        v = self.val(self.req({'op': 'field.get', 'h': hf, 'name': 'v'}))
        return round(v / 65536.0) if isinstance(v, (int, float)) else None

    def x(self, i):
        if not self.hx[i]:
            return None
        v = self.val(self.req({'op': 'field.get', 'h': self.hx[i], 'name': 'v'}))
        return round(v / 65536.0, 2) if isinstance(v, (int, float)) else None

    def frame_row(self):
        row = {'t': round(time.time(), 4)}
        reqs = []
        for i in (0, 1):
            for f in P_FIELDS:
                reqs.append({'op': 'field.get', 'h': self.players[i], 'name': f})
        for i in (0, 1):
            if self.body[i]:
                reqs.append({'op': 'field.get', 'h': self.body[i], 'name': 'ActionID'})
        for i in (0, 1):
            hf = self.hf[i] if hasattr(self, 'hf') else None
            if hf:
                reqs.append({'op': 'field.get', 'h': hf, 'name': 'v'})
        for i in (0, 1):
            if self.hx[i]:
                reqs.append({'op': 'field.get', 'h': self.hx[i], 'name': 'v'})
        for i in (0, 1):
            hy = self.hy[i] if getattr(self, 'hy', None) else None
            if hy:
                reqs.append({'op': 'field.get', 'h': hy, 'name': 'v'})
        reqs.append({'op': 'field.get', 'h': self.round, 'name': 'RoundNo'})
        reqs.append({'op': 'field.get', 'h': self.round, 'name': 'play_timer'})
        # SA 槽（挂队伍上）
        for i in (0, 1):
            if getattr(self, 'team', [None, None])[i]:
                reqs.append({'op': 'field.get', 'h': self.team[i], 'name': 'mSuperGauge'})
                reqs.append({'op': 'field.get', 'h': self.team[i], 'name': 'mSuperGaugeMax'})
        for q in reqs:
            self.ws.send(json.dumps(q))
        res = [json.loads(self.ws.recv()) for _ in reqs]
        n = len(P_FIELDS)
        k = 0
        for i in (0, 1):
            for f in P_FIELDS:
                row['p%d_%s' % (i + 1, f)] = self.val(res[k])
                k += 1
        for i in (0, 1):
            row['p%d_action' % (i + 1)] = self.val(res[k]) if self.body[i] else None
            k += 1 if self.body[i] else 0
        for i in (0, 1):
            if hasattr(self, 'hf') and self.hf[i]:
                v = self.val(res[k]); k += 1
                row['p%d_aframe' % (i + 1)] = round(v / 65536.0) if isinstance(v, (int, float)) else None
            else:
                row['p%d_aframe' % (i + 1)] = None
        for i in (0, 1):
            if self.hx[i]:
                v = self.val(res[k]); k += 1
                row['p%d_x' % (i + 1)] = round(v / 65536.0, 2) if isinstance(v, (int, float)) else None
            else:
                row['p%d_x' % (i + 1)] = None
        for i in (0, 1):
            hy = self.hy[i] if getattr(self, 'hy', None) else None
            if hy:
                v = self.val(res[k]); k += 1
                row['p%d_y' % (i + 1)] = round(v / 65536.0, 2) if isinstance(v, (int, float)) else None
            else:
                row['p%d_y' % (i + 1)] = None
        # 朝向：游戏没有直接字段，按 x 相对位置推导（标注为推导值）
        try:
            x1, x2 = row.get('p1_x'), row.get('p2_x')
            if isinstance(x1, (int, float)) and isinstance(x2, (int, float)) and x1 != x2:
                row['p1_face'] = 1 if x1 < x2 else -1     # 1=朝右, -1=朝左
                row['p2_face'] = -row['p1_face']
            else:
                row['p1_face'] = row['p2_face'] = None
        except Exception:
            row['p1_face'] = row['p2_face'] = None
        row['round'] = self.val(res[k])
        row['timer'] = self.val(res[k + 1])
        k += 2
        for i in (0, 1):
            if getattr(self, 'team', [None, None])[i]:
                row['p%d_sa' % (i + 1)] = self.val(res[k])
                row['p%d_sa_max' % (i + 1)] = self.val(res[k + 1])
                k += 2
            else:
                row['p%d_sa' % (i + 1)] = None
                row['p%d_sa_max' % (i + 1)] = None
        # 帧数表帧差真源（训练房开了帧数表显示才有；否则 None，调用方降级推算）
        m = self.meter_row()
        for i, key in ((0, 'p1'), (1, 'p2')):
            rec = (m or {}).get(key) or {}
            for f, out in (('StunFrame', 'stun_frame'), ('ApperFrame', 'apper_frame'),
                           ('WholeFrame', 'whole_frame'), ('MeatyFrame', 'meaty_frame')):
                row['%s_%s' % (key, out)] = rec.get(f)
        return row


def websocket_client():
    import websocket
    return websocket


def _norm(name):
    return ''.join(ch for ch in (name or '').lower() if ch.isalnum())


def _id_to_name(fid):
    """ESF 编号 → idmap 角色键（如 9 → cammy）"""
    if not isinstance(fid, int):
        return None
    path = os.path.join(HERE, 'chars-esf.json')
    if not os.path.exists(path):
        return None
    try:
        m = json.load(io.open(path, encoding='utf-8'))
    except Exception:
        return None
    full = m.get('ESF_%03d' % fid)
    if not full:
        return None
    want = _norm(full)
    idmap = os.path.join(HERE, 'idmap-master.json')
    if os.path.exists(idmap):
        try:
            keys = json.load(io.open(idmap, encoding='utf-8')).keys()
            for k in keys:
                if _norm(k) == want:
                    return k
        except Exception:
            pass
    return full


# ---------- 指令实现 ----------
def cmd_verify(argv):
    b = Bridge()
    print('```')
    print('gBattle / Player / mcPlayer / Round / Judge  全部解析成功')
    print('P1 动作号 = %s   P2 动作号 = %s' % (b.action(0), b.action(1)))
    ok = 0
    for f in P_FIELDS:
        v = b.val(b.req({'op': 'field.get', 'h': b.players[0], 'name': f}))
        if v is not None:
            ok += 1
    print('可读字段: %d / %d' % (ok, len(P_FIELDS)))
    print('坐标: P1=%s P2=%s' % (b.x(0), b.x(1)))
    # SA 槽（队伍对象）
    try:
        tm = getattr(b, 'team', [None, None])
        if tm[0] or tm[1]:
            sa1 = b.val(b.req({'op': 'field.get', 'h': tm[0], 'name': 'mSuperGauge'})) if tm[0] else None
            sa2 = b.val(b.req({'op': 'field.get', 'h': tm[1], 'name': 'mSuperGauge'})) if tm[1] else None
            mx = b.val(b.req({'op': 'field.get', 'h': tm[0], 'name': 'mSuperGaugeMax'})) if tm[0] else None
            print('SA 槽: P1=%s P2=%s  上限=%s（单位待实测）' % (sa1, sa2, mx))
        else:
            print('SA 槽: mpTeam 取不到（该模式可能没有队伍对象）')
    except Exception as e:
        print('SA 槽: 读取失败 %s' % str(e)[:40])
    try:
        import native_hits_lib
        _st = native_hits_lib.status()
        print('命中数据源: %s（%d 条）' % (_st['source'], _st['count']))
        for _w in _st.get('warnings') or []:
            print('⚠ 命中数据: %s' % _w)
    except Exception:
        print('命中数据源: 不可用')
    print('```')
    return 0


def cmd_collect(argv):
    secs = float(argv[argv.index('--seconds') + 1]) if '--seconds' in argv else 60
    opp = argv[argv.index('--opp') + 1] if '--opp' in argv else None
    me = argv[argv.index('--me') + 1] if '--me' in argv else 'cammy'
    out = argv[argv.index('--out') + 1] if '--out' in argv else os.path.join(CAP, 'collect_%s.jsonl' % time.strftime('%H%M%S'))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    b = Bridge()
    print('开始采集 %.0f 秒 → %s' % (secs, os.path.basename(out)), flush=True)
    f = io.open(out, 'w', encoding='utf-8')
    f.write(json.dumps({'head': True,
                        'p1': b.char_name[0] or me,
                        'p2': b.char_name[1] or opp,
                        'char_id': b.char_id,
                        'online': b.online,
                        'gamemode': b.gamemode}, ensure_ascii=False) + '\n')
    t0 = time.time()
    n = 0
    while time.time() - t0 < secs:
        row = b.frame_row()
        f.write(json.dumps(row, ensure_ascii=False) + '\n')
        n += 1
        if n % 30 == 0:
            f.flush()
    f.close()
    print('采到 %d 帧' % n)
    return 0


def cmd_hits(argv):
    out = argv[argv.index('--out') + 1] if '--out' in argv else os.path.join(DATA, 'hitdata_%s.json' % time.strftime('%H%M%S'))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    b = Bridge()
    result = {}
    for fname in ('mpHitDataAddressCommon', 'mpHitDat2AddressCommon'):
        d = b.hg({'op': 'field.get', 'h': b.splayer, 'name': fname})
        if not d:
            continue
        cnt = b.req({'op': 'method.call', 'h': d, 'name': 'get_Count', 'sig': []}).get('result')
        if not isinstance(cnt, int) or cnt <= 0:
            result[fname] = {}
            continue
        hk = b.hg({'op': 'method.call', 'h': d, 'name': 'get_Keys', 'sig': []})
        arr = b.hg({'op': 'array.create', 'element': 'System.Int32', 'length': cnt})
        b.req({'op': 'method.call', 'h': hk, 'name': 'CopyTo',
               'sig': ['System.Int32[]', 'System.Int32'], 'args': [{'h': arr}, 0]})
        keys = b.req({'op': 'array.get', 'h': arr, 'index': 0}).get('result', {}).get('values') or []
        entries = {}
        for key in keys:
            item = b.req({'op': 'method.call', 'h': d, 'name': 'get_Item',
                          'sig': ['System.Int32'], 'args': [key]})
            hv = (item.get('result') or {}).get('h') if isinstance(item.get('result'), dict) else None
            if not hv:
                continue
            e = {}
            for sub in ('param', 'common'):
                ha = b.hg({'op': 'field.get', 'h': hv, 'name': sub})
                if not ha:
                    continue
                elems = (b.req({'op': 'array.get', 'h': ha, 'index': 0}).get('result') or {}).get('values') or []
                arr_out = []
                for el in elems[:12]:
                    d2 = b.req({'op': 'object.describe', 'h': el['h']}).get('result') or {}
                    rec = {}
                    for fd in (d2.get('fields') or []):
                        if str(fd.get('type')) in NUMERIC:
                            rec[fd['name']] = b.val(b.req({'op': 'field.get', 'h': el['h'], 'name': fd['name']}))
                    arr_out.append(rec)
                e[sub] = arr_out
            entries[str(key)] = e
        result[fname] = entries
        print('%s: %d 条' % (fname, len(entries)))
    io.open(out, 'w', encoding='utf-8').write(json.dumps(result, ensure_ascii=False, indent=1))
    print('已写 %s' % out)
    return 0


MOVE_INPUT = {
    '5LP': ([], ['X'], False), '5MP': ([], ['Y'], False), '5HP': ([], ['RB'], False),
    '5LK': ([], ['A'], False), '5MK': ([], ['B'], False), '5HK': ([], [], True),
    '2LP': ([('D', 3)], ['X'], False), '2MP': ([('D', 3)], ['Y'], False),
    '2MK': ([('D', 3)], ['B'], False), '2HK': ([('D', 3)], [], True),
    '236MK': ([('D', 3), ('R', 3)], ['B'], False),
    '623HK': ([('R', 3), ('D', 3), ('R', 2)], [], True),
    '214HK': ([('D', 3), ('L', 3)], [], True),
}
DIRBTN = {'U': 'UP', 'D': 'DOWN', 'L': 'LEFT', 'R': 'RIGHT'}


def cmd_measure(argv):
    move = argv[0] if argv and not argv[0].startswith('--') else '5MK'
    if move not in MOVE_INPUT:
        print('不认识的招式：%s' % move)
        return 1
    dirs, btns, trig = MOVE_INPUT[move]

    b = Bridge()
    before = b.action(0)
    focus_game()
    p = pad()

    import vgamepad as vg
    dirmap = {'U': vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_UP, 'D': vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_DOWN,
              'L': vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_LEFT, 'R': vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_RIGHT}
    btnmap = {'X': vg.XUSB_BUTTON.XUSB_GAMEPAD_X, 'Y': vg.XUSB_BUTTON.XUSB_GAMEPAD_Y,
              'A': vg.XUSB_BUTTON.XUSB_GAMEPAD_A, 'B': vg.XUSB_BUTTON.XUSB_GAMEPAD_B,
              'RB': vg.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_SHOULDER}

    held = []
    for d, frames in dirs:
        btn = dirmap[d]
        for h in list(held):
            if h != btn:
                p.release_button(button=h); held.remove(h)
        if btn not in held:
            p.press_button(button=btn); held.append(btn)
        p.update()
        for _ in range(frames):
            time.sleep(1 / 60.0)
    for n in btns:
        p.press_button(button=btnmap[n])
    if trig:
        p.right_trigger(value=255)
    p.update()
    time.sleep(4 / 60.0)
    for n in btns:
        p.release_button(button=btnmap[n])
    if trig:
        p.right_trigger(value=0)
    p.update()
    for h in held:
        p.release_button(button=h)
    p.update()

    rows = []
    t0 = time.time()
    while time.time() - t0 < 2.0:
        rows.append((time.time() - t0, b.action(0), b.action_frame(0),
                     b.action(1), b.action_frame(1),
                     b.val(b.req({'op': 'field.get', 'h': b.players[0], 'name': 'hit_stop'}))))
        time.sleep(0.004)

    # 找主动作号（排除状态号；招式号不算排除项）
    ids = [r[1] for r in rows if isinstance(r[1], int)]
    new = [a for a in dict.fromkeys(ids) if a not in STATE_IDS]
    main = new[0] if new else (ids[0] if ids else None)

    seg = [r for r in rows if r[1] == main]
    contact = next((r for r in seg if (r[5] or 0) > 0), None)
    max_frame = max((r[2] or 0) for r in seg) if seg else 0
    action_end = seg[-1][0] if seg else None

    exp, fr = None, {}
    idm = json.load(io.open(os.path.join(HERE, 'idmap-master.json'), encoding='utf-8'))
    for v in ((idm.get('cammy') or {}).get('moves') or {}).values():
        if (v.get('command') or '').strip() == move:
            fr = v.get('frame') or {}
            exp = fr.get('total') or sum(x for x in (fr.get('startup'), fr.get('active'), fr.get('recovery')) if x)
            break

    print()
    print('```')
    print('招式        %s' % move)
    print('按下前      %s' % before)
    print('动作号      %s%s' % (main, '（' + MOVE_IDS.get(str(main), '') + '）' if str(main) in MOVE_IDS else ''))
    print()
    print('【依据】')
    if contact:
        print('  接触行: 动作帧=%s 顿帧=%s  P2动作=%s' % (contact[2], contact[5], contact[3]))
        print('  发生帧   = 接触时动作帧 + 1 = %s（游戏从 0 数，帧表从 1 数）' % ((contact[2] or 0) + 1))
        print('  顿帧     = %s' % contact[5])
        if fr.get('startup') is not None:
            print('  帧表发生 = %s  → %s' % (fr.get('startup'),
                  '一致 ✅' if (contact[2] or 0) + 1 == fr.get('startup') else '不一致 ❌'))
    else:
        print('  没有接触（空挥或没打中），无法确认发生帧')
    print('  动作号最长帧 = %s' % max_frame)
    print('  动作号结束   = %.2f 秒' % action_end if action_end else '  动作号结束   = —')
    print()
    print('【口径说明】')
    print('  · 动作号结束 ≠ 收招结束，不能用来算不利帧')
    print('  · 帧表总帧 %s 是招式帧，不是动作号存活时长' % (exp if exp else '—'))
    print('```')
    return 0


def cmd_label(argv):
    print('```')
    print('已确认动作号：')
    for k in sorted(STATE_IDS):
        print('  %-4s %s' % (k, STATE_IDS[k]))
    print('已确认招式：')
    for k, v in sorted(MOVE_IDS.items(), key=lambda x: int(x[0])):
        print('  %-4s %s' % (k, v))
    print('```')
    return 0


def cmd_read(argv):
    """分析 Lua 采集到的文件。自动识别格式。

        python yuyan.py read <文件>
    """
    if not argv:
        print('用法: python yuyan.py read <文件>')
        return 1
    path = argv[0]
    if not os.path.exists(path):
        print('文件不存在: %s' % path)
        return 1

    if path.endswith('.jsonl'):
        rows = []
        for line in io.open(path, encoding='utf-8', errors='ignore'):
            p = line.split()
            if len(p) >= 9:
                try:
                    rows.append([int(x) for x in p[:9]])
                except ValueError:
                    continue
        if not rows:
            print('这个 jsonl 不是逐帧记录格式')
            return 1
        return read_framerec(rows)

    data = json.load(io.open(path, encoding='utf-8'))
    return read_hits(data)


def read_framerec(rows):
    """帧号 P1动作 P1帧 P1防御 P1顿帧 P2动作 P2帧 P2防御 P2顿帧"""
    print('```')
    print('逐帧记录：%d 帧' % len(rows))
    # 找 P1 的招式段（非状态号）
    segs = []
    cur = None
    for r in rows:
        a = r[1]
        if a in STATE_IDS or a < 0:
            if cur:
                segs.append(cur)
                cur = None
            continue
        if cur is None:
            cur = {'id': a, 'start': r[0], 'end': r[0], 'f0': r[2], 'fmax': r[2],
                   'contact': None, 'hs': 0, 'def': None, 'def_fmax': None}
        cur['end'] = r[0]
        cur['fmax'] = max(cur['fmax'] or 0, r[2] or 0)
        if r[4] > 0 and cur['contact'] is None:
            cur['contact'] = r[0]
            cur['hs'] = r[4]
        if r[5] in (174, 175, 176):
            cur['def'] = r[5]
            cur['def_fmax'] = max(cur['def_fmax'] or 0, r[6] or 0)
    if cur:
        segs.append(cur)

    print('P1 招式段：%d 个' % len(segs))
    for s in segs:
        name = MOVE_IDS.get(str(s['id']), '')
        print('  动作 %-4d %-6s 帧 %d~%d  动作帧 %s~%s  接触帧=%s 顿帧=%s  对方防御=%s(%s)' % (
            s['id'], name, s['start'], s['end'], s['f0'], s['fmax'],
            s['contact'], s['hs'], s['def'], s['def_fmax']))
    print('```')
    return 0


def read_hits(data):
    # 兼容两种结构：{表名: {键: 条目}} 或 {"slots":[{slot, entries}]}
    tables = {}
    if isinstance(data.get('slots'), list):
        for s in data['slots']:
            ents = s.get('entries') or {}
            if ents:
                tables['slot%d' % s.get('slot')] = ents
    else:
        for k, v in data.items():
            if isinstance(v, dict):
                tables[k] = v

    print('```')
    total, with_dmg = 0, 0
    for table, entries in tables.items():
        dmg = 0
        for k, e in entries.items():
            ps = (e or {}).get('param') or []
            if ps and (ps[0].get('DmgValue') or 0) > 0:
                dmg += 1
        print('%-28s %3d 条，其中带伤害 %d 条' % (table, len(entries), dmg))
        total += len(entries)
        with_dmg += dmg
    print('合计 %d 条，带伤害 %d 条' % (total, with_dmg))

    for table, entries in tables.items():
        shown = 0
        for k, e in entries.items():
            ps = (e or {}).get('param') or []
            if not ps:
                continue
            p = ps[0]
            if (p.get('DmgValue') or 0) > 0:
                print('  %s[%s] 伤害=%s 硬直=%s 顿帧=%s 无敌=%s' % (
                    table, k, p.get('DmgValue'), p.get('HitStun'),
                    p.get('HitStopOwner'), p.get('MutekiTime')))
                shown += 1
                if shown >= 5:
                    break
    print('```')
    return 0


# ---------- 分析模块（整合入口）----------
def cmd_list(argv):
    print('```')
    print('鱼眼（yuyan）— 采集')
    print()
    for name, desc in [('verify', '检查字段'), ('collect', '逐帧采集（60 帧/秒）'),
                       ('record', '自动录制：等开始→录到结束→自动出报告'),
                       ('probe-online', '验证线上/回放模式下字段是否冻结'),
                       ('hits', '导出游戏命中数据'), ('measure', '测单招'),
                       ('read', '分析 Lua 输出（framerec / hitdata）'),
                       ('label', '动作号对照表')]:
        print('  %-10s %s' % (name, desc))
    print()
    print('用法：python yuyan.py <命令> [参数]')
    print('分析请用：python yunao.py')
    print('```')
    return 0


def cmd_check(argv):
    """自检：已知事实必须全部成立，否则数据不可信。"""
    checks = []

    def add(name, ok, detail=''):
        checks.append((name, ok, detail))

    # ---- 1. 数据文件自检（不需要游戏）----
    hit_path = os.path.join(DATA, 'hitdata_lua.json')
    if os.path.exists(hit_path):
        d = json.load(io.open(hit_path, encoding='utf-8'))
        slots = d.get('slots') or []
        entries = sum(len(s.get('entries') or {}) for s in slots)
        with_dmg = 0
        for s in slots:
            for e in (s.get('entries') or {}).values():
                ps = (e or {}).get('param') or []
                if ps and (ps[0].get('DmgValue') or 0) > 0:
                    with_dmg += 1
        add('命中数据条数 = 252', entries == 252, '实际 %d' % entries)
        add('带伤害条目 = 221', with_dmg == 221, '实际 %d' % with_dmg)
    else:
        add('命中数据文件存在', False, hit_path)

    idm_path = os.path.join(HERE, 'idmap-master.json')
    if os.path.exists(idm_path):
        m = json.load(io.open(idm_path, encoding='utf-8'))
        add('idmap 角色数 >= 30', len(m) >= 30, '实际 %d' % len(m))
        cam = (m.get('cammy') or {}).get('moves') or {}
        add('嘉米招式数 >= 50', len(cam) >= 50, '实际 %d' % len(cam))

    # ---- 2. 游戏连接与字段 ----
    try:
        b = Bridge()
        add('桥连接 + 对象解析', True)
        ok_fields = 0
        for f in P_FIELDS:
            v = b.val(b.req({'op': 'field.get', 'h': b.players[0], 'name': f}))
            if v is not None:
                ok_fields += 1
        add('字段可读 16/16', ok_fields == len(P_FIELDS), '实际 %d' % ok_fields)

        a1, a2 = b.action(0), b.action(1)
        add('P1/P2 动作号非空', a1 is not None and a2 is not None, 'P1=%s P2=%s' % (a1, a2))

        x1 = b.x(0)
        add('坐标可读且为正', isinstance(x1, (int, float)) and x1 > 0, 'P1_x=%s' % x1)
    except Exception as e:
        add('桥连接', False, str(e)[:60])

    print('```')
    print('鱼眼自检')
    print()
    # 命中数据源（不依赖桥，桥挂了也要能看见）
    try:
        import native_hits_lib
        _st = native_hits_lib.status()
        print('  命中数据源             %s（%d 条，scope=%s）'
              % (_st['source'], _st['count'], ','.join(_st.get('scopes') or [])))
        for w in (_st.get('warnings') or []):
            print('  ⚠ 命中数据             %s' % w)
    except Exception as e:
        print('  命中数据源             不可用（%s）' % e)
    print()
    bad = 0
    for name, ok, detail in checks:
        mark = '✅' if ok else '❌'
        if not ok:
            bad += 1
        print('  %s %-24s %s' % (mark, name, detail))
    print()
    print('结论：%s' % ('全部通过，数据可信' if bad == 0 else '有 %d 项不通过，数据不可信' % bad))
    print('```')
    return 0 if bad == 0 else 1


def cmd_record(argv):
    """自动录制：等对局/回放开始 → 录到结束 → 自动分析出报告。

        python yuyan.py record --out captures/auto.jsonl [--report]
    """
    out = argv[argv.index('--out') + 1] if '--out' in argv else os.path.join(
        CAP, 'auto_%s.jsonl' % time.strftime('%H%M%S'))
    make_report = '--report' in argv
    os.makedirs(os.path.dirname(out) or '.', exist_ok=True)

    b = Bridge()
    smart = '--smart' in argv
    print('等待开打…（%s）' % ('智能检测：真打起来才录' if smart else '动作号有效就录'), flush=True)

    # 等待开始：连续 5 次检测到活动
    started = 0
    t0 = time.time()
    it = 0
    prev_v = [None, None]
    while time.time() - t0 < 900:
        it += 1
        # 回放切换会重建战斗实例，旧句柄失效——每 2 秒重解析一次
        if it % 20 == 0:
            try:
                b.resolve()
            except Exception:
                pass
        if smart:
            row = b.frame_row()
            hs = max(row.get('p1_hit_stop') or 0, row.get('p2_hit_stop') or 0)
            v = [row.get('p1_vital_new'), row.get('p2_vital_new')]
            drop = any(isinstance(v[i], int) and isinstance(prev_v[i], int) and v[i] < prev_v[i]
                       for i in (0, 1))
            prev_v = v
            attacking = any(isinstance(row.get('p%d_action' % s), int)
                            and row.get('p%d_action' % s) > 0
                            and row.get('p%d_action' % s) not in STATE_IDS
                            for s in (1, 2))
            active = hs > 0 or drop or attacking
        else:
            a1, a2 = b.action(0), b.action(1)
            active = isinstance(a1, int) and isinstance(a2, int) and a1 > 0 and a2 > 0
        if active:
            started += 1
            if started >= 5:
                break
        else:
            started = 0
        time.sleep(0.1)
    else:
        print('等了 15 分钟没有检测到对局')
        return 1

    print('开始录制 → %s' % os.path.basename(out), flush=True)
    f = io.open(out, 'w', encoding='utf-8')
    head = {'head': True, 'p1': b.char_name[0], 'p2': b.char_name[1],
            'char_id': b.char_id}
    # 回放身份：ReplayID + 双方玩家信息（读得到就记，读不到不强求）
    try:
        rh = b.req({'op': 'singleton.get', 'name': 'app.BattleReplayDataManager'}
                   ).get('result', {}).get('h')
        if rh:
            rd = b.hg({'op': 'field.get', 'h': rh, 'name': '_Data'})
            if rd:
                head['replay_id'] = b.val(b.req({'op': 'field.get', 'h': rd, 'name': 'ReplayID'}))
                ri = b.hg({'op': 'field.get', 'h': rd, 'name': 'ReplayInfo'})
                if ri:
                    dd = b.req({'op': 'object.describe', 'h': ri}).get('result') or {}
                    for fl in dd.get('fields') or []:
                        if fl.get('static'):
                            continue
                        nm = fl['name']
                        if any(k in nm.lower() for k in ('name', 'player', 'rank')):
                            head['replay_' + nm] = b.val(
                                b.req({'op': 'field.get', 'h': ri, 'name': nm}))
    except Exception as e:
        # 读不到不强求，但不许静默失败：把失败原因报出来，报告侧才知道 head 是残缺的
        print('  回放身份读取失败（head 不含 replay_id/player）：%s' % e, flush=True)
    if 'replay_id' not in head:
        print('  注意：本采集 head 无 replay_id（联网对局属正常，回放对局说明读取失败）',
              flush=True)
    f.write(json.dumps(head, ensure_ascii=False) + '\n')
    n = 0
    invalid = 0
    while True:
        row = b.frame_row()
        f.write(json.dumps(row, ensure_ascii=False) + '\n')
        n += 1
        a1, a2 = row.get('p1_action'), row.get('p2_action')
        if a1 in (None, -1) and a2 in (None, -1):
            invalid += 1
            # 半秒无效先试重解析（句柄可能失效），仍无效才按结束计
            if invalid == 30:
                try:
                    b.resolve()
                except Exception:
                    pass
        else:
            invalid = 0
        if invalid >= 60:            # 连续 1 秒没有有效数据 = 结束
            break
        if n % 300 == 0:
            f.flush()
            print('  已录 %d 帧（%.1f 秒）' % (n, n / 60.0), flush=True)
    f.close()
    print('录制结束：%d 帧（%.1f 秒）' % (n, n / 60.0), flush=True)

    if make_report:
        print('开始分析并生成报告…', flush=True)
        try:
            import subprocess
            desk = os.path.join(os.path.expanduser('~'), 'Desktop', '回放分析报告')
            os.makedirs(desk, exist_ok=True)
            rep = os.path.join(desk, '自动报告_%s.md' % time.strftime('%m%d_%H%M'))
            subprocess.run([sys.executable, os.path.join(HERE, '_build_report.py'),
                            out, '--out', rep], check=False)
            print('报告：%s' % rep, flush=True)
        except Exception as e:
            print('生成报告失败：%s' % e)
    return 0


def cmd_probe_online(argv):
    """验证线上对局数据是否可用：看关键字段是否在变化。

        python yuyan.py probe-online --seconds 20
    """
    secs = float(argv[argv.index('--seconds') + 1]) if '--seconds' in argv else 20
    b = Bridge()
    print('模式：online=%s gamemode=%s' % (b.online, b.gamemode), flush=True)
    print('采样 %.0f 秒，看字段是否变化…' % secs, flush=True)

    seen = {'p1_action': set(), 'p1_x': set(), 'p1_vital': set(),
            'p2_action': set(), 'p2_x': set(), 'p2_vital': set()}
    t0 = time.time()
    n = 0
    while time.time() - t0 < secs:
        a1, a2 = b.action(0), b.action(1)
        x1, x2 = b.x(0), b.x(1)
        v1 = b.val(b.req({'op': 'field.get', 'h': b.players[0], 'name': 'vital_new'}))
        v2 = b.val(b.req({'op': 'field.get', 'h': b.players[1], 'name': 'vital_new'}))
        seen['p1_action'].add(a1); seen['p2_action'].add(a2)
        seen['p1_x'].add(x1); seen['p2_x'].add(x2)
        seen['p1_vital'].add(v1); seen['p2_vital'].add(v2)
        n += 1
        time.sleep(0.05)

    print()
    print('```')
    print('采样 %d 次' % n)
    ok = True
    for k, v in seen.items():
        n_distinct = len(v)
        flag = '变化 ✅' if n_distinct > 1 else '冻结 ❌'
        if n_distinct <= 1:
            ok = False
        print('  %-10s 取值 %d 种  %s   %s' % (k, n_distinct, flag, list(v)[:3]))
    print()
    if ok:
        print('结论：数据在变化，这个模式可用')
    else:
        print('结论：有字段冻结，该模式不可用（需要查偏移）')
    print('```')
    return 0


COMMANDS = {'verify': cmd_verify, 'collect': cmd_collect, 'hits': cmd_hits,
            'measure': cmd_measure, 'label': cmd_label, 'read': cmd_read,
            'check': cmd_check, 'record': cmd_record, 'probe-online': cmd_probe_online,
            'list': cmd_list}


def main(argv):
    if not argv:
        return cmd_list(argv)
    name = argv[0]
    if name in COMMANDS:
        return COMMANDS[name](argv[1:])
    print('不认识的命令：%s' % name)
    return cmd_list(argv)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
