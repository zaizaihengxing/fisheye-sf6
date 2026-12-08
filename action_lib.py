# -*- coding: utf-8 -*-
"""动作号 → 名称 / 状态类 映射（L0-2 识别层）。

**不建表**，直接读现成表，优先级从高到低：

| 优先级 | 来源 | 内容 | 口径 |
|---|---|---|---|
| 1 | `action_states.json` → `states` | 通用状态动作号（23 条） | **实测**（虚拟手柄受控实验），全角色共用 |
| 2 | `states.json` → `states` | 无 hit 框的状态动画白名单（41 条） | 判定框终审 |
| 3 | `data/hit_intervals.json` | 有 hit 框 = 攻击招（L0-1 产出） | 引擎判定框 |
| 4 | `sweep-fat-<key>.json` | 招式名（动作号经游戏内探针验证） | 名称可信；block/startup 第三方**只参照** |
| 5 | `idmap-master.json` → `moves` | 招式名兜底 | 帧表 |
| 6 | `data/actions_native.json` | 原生帧（1053 条） | **只参照**，不进判定 |

**红线**：本模块是识别层。帧数事实仍只认采集实测；这里的名称/分类只用于
「这一帧在干什么」的标注，不参与帧数判定。

典型用法：
    import action_lib as al
    al.classify('cammy', 625)      # -> {'kind': '攻击', 'name': '2HP', ...}
    al.is_gameplay('cammy', 413)   # -> False（结算待机，非对局帧）
    al.coverage('cammy', [1, 413, 600])  # 覆盖率报告
"""
import json
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_DATA = os.path.join(_HERE, 'data')
_LEGACY = os.path.join(os.path.dirname(_HERE), 'sf6-db', '_归档', 'legacy-json-20261207')

# ---------------------------------------------------------------- 结算待机
# 实测（auto_045905.jsonl，嘉米 vs 阿鬼，19579 帧）：
#   p1 全程 A413、p2 全程 A412，各 13377 帧（68.3%），连续一整段（帧序 6142~19518）。
#   该段 48/51 字段完全冻结（血量/坐标/输入/timer/round/act_st 全不变），
#   只有 `t` 与两个 `aframe` 在跑一个 299 帧循环（actions_native 里 412 的
#   frame_total 正是 299）。前一帧 p1_vital 已为 0（KO）。
#   p1_act_st = p2_act_st = 2，对上 action_states 的 2 号「待机(开局/结算)」。
# → 这是**回合结算画面**，不是对局帧，也不是「朝向变体」。
#   412/413 的差异按**玩家槽位**出现（p1=413 / p2=412）；是否对所有角色/槽位
#   固定如此**待更多采集验证**，故 trust 标「实测(单采集)」。
RESULT_IDLE = {413: 'p1', 412: 'p2'}
RESULT_IDLE_FRAME_TOTAL = 299

# action_states 标签 → 状态类
_KIND_BY_LABEL = {
    '站立': '站立', '待机(开局/结算)': '结算待机', '站立(P2木桩)': '站立',
    '蹲': '蹲', '蹲(变体)/过渡': '蹲',
    '落地硬直': '落地', '前跳落地': '落地', '后跳落地': '落地',
    '前走': '移动', '前走被顶': '移动', '无输入位移': '移动',
    '后退起手/后撤起手': '移动', '后退(待确认)': '移动', '后撤步(dash)': '移动',
    '前跳前摇': '跳跃', '前跳起跳': '跳跃', '后跳起跳': '跳跃',
    '前跳空中': '空中', '后跳空中': '空中',
    '防御动作(站)': '防御', '防御动作(蹲)': '防御', '防御动作(空)': '防御',
    'LB键动作': '系统',
}

_cache = {}


def _load(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def _norm(s):
    return str(s).strip().lower().replace(' ', '').replace('.', '').replace('-', '').replace('_', '')


def _akey(action):
    a = str(action).strip().upper()
    return a if a.startswith('A') else 'A' + a


def _anum(action):
    """动作号数字部分；非数值（None / 空 / 脏值）返回 None。"""
    s = _akey(action)[1:]
    return int(s) if s.isdigit() else None


def load():
    """读全部现成表（带缓存）。"""
    if _cache:
        return _cache
    _cache['action_states'] = (_load(os.path.join(_LEGACY, 'action_states.json')) or {})
    _cache['states'] = (_load(os.path.join(_LEGACY, 'states.json')) or {})
    _cache['idmap'] = (_load(os.path.join(_HERE, 'idmap-master.json')) or {})
    _cache['native'] = (_load(os.path.join(_DATA, 'actions_native.json')) or {})
    _cache['hit'] = _load(os.path.join(_DATA, 'hit_intervals.json')) or {'chars': {}}
    _cache['index'] = _load(os.path.join(_DATA, 'action_index.json')) or {'chars': {}}

    # 角色别名 → esf
    idx = {}
    for esf, c in _cache['hit'].get('chars', {}).items():
        for alias in (esf, c.get('key'), c.get('char')):
            if alias:
                idx[_norm(alias)] = esf
    _cache['alias'] = idx
    _cache['sweep'] = {}
    return _cache


def _esf_of(char):
    d = load()
    esf = d['alias'].get(_norm(char))
    if esf is None:
        raise KeyError('判定区间表里没有这个角色：%r' % (char,))
    return esf


def _sweep_of(char):
    """该角色的 sweep-fat 表（动作号经游戏内探针验证的招式名）。"""
    d = load()
    esf = _esf_of(char)
    key = d['hit']['chars'][esf].get('key')
    if not key:
        return {}
    if key not in d['sweep']:
        d['sweep'][key] = _load(os.path.join(_LEGACY, 'sweep-fat-%s.json' % key)) or {}
    return d['sweep'][key]


def _native_of(action):
    """actions_native 里任一 person 命中即返回（只参照）。

    **注意**：`actions_native` 按 `person0/1/6` 分组，**person↔角色归属未定**
    （实测核对：person0 对嘉米和阿鬼都几乎无违反，person1/person6 各有违反），
    且 `frame_total` 与采集实测总帧的比值在 1.4~3.3 之间无规律浮动 →
    **不可当动作总帧用**，只作参照。
    """
    d = load()['native']
    num = str(_anum(action))
    for _p, acts in d.items():
        if not isinstance(acts, dict):
            continue
        for k, v in acts.items():
            if k.split('/')[-1] == num:
                return v
    return None


def _box_rec(char, action):
    """动作索引里的判定框转存记录；不在转存里返回 None。"""
    d = load()['index']
    esf = _esf_of(char)
    return ((d.get('chars') or {}).get(esf) or {}).get('actions', {}).get(_akey(action))


def _idmap_of(char):
    """idmap-master 的 moves 表。

    注意：idmap 按 **sf6db key**（如 'aki'）索引，不是按 ESF 号。
    """
    d = load()
    esf = _esf_of(char)
    key = d['hit']['chars'][esf].get('key')
    return (d['idmap'].get(key) or {}).get('moves') or {}


def name(char, action):
    """返回 (名称, 来源)。取不到返回 (None, None)。"""
    d = load()
    ak = _akey(action)
    num = _anum(action)
    if num is None:
        return None, None

    st = (d['action_states'].get('states') or {}).get(str(num))
    if st:
        return st.get('label'), 'action_states（实测）'

    sw = _sweep_of(char).get(ak)
    if sw and (sw.get('command') or sw.get('name')):
        nm = sw.get('command') or sw.get('name')
        return nm, 'sweep-fat（动作号经游戏内探针验证）'

    idm = _idmap_of(char)
    im = idm.get(ak)
    if im and (im.get('command') or im.get('en')):
        return im.get('command') or im.get('en'), 'idmap-master（帧表）'

    if ak in (d['states'].get('states') or []):
        return '状态动画', 'states.json 白名单（判定框终审无 hit 框）'

    return None, None


def kind(char, action):
    """返回 (状态类, 来源)。

    状态类枚举：站立 / 蹲 / 移动 / 跳跃 / 空中 / 落地 / 防御 / 攻击 /
                状态动画 / 结算待机 / 系统 / 未知
    """
    d = load()
    ak = _akey(action)
    num = _anum(action)
    if num is None:
        return '未知', '动作号为空/非数值（采集未取到动作）'

    if num in RESULT_IDLE:
        return '结算待机', ('实测 auto_045905：%s 槽位，48/51 字段冻结的结算画面'
                            % RESULT_IDLE[num])

    if num < 0:
        return '未知', '采集动作号 %d（未取到有效动作）' % num

    st = (d['action_states'].get('states') or {}).get(str(num))
    if st:
        lb = st.get('label')
        return _KIND_BY_LABEL.get(lb, '未知'), 'action_states（实测）'

    if ak in (d['states'].get('states') or []):
        return '状态动画', 'states.json 白名单（判定框终审无 hit 框）'

    c = d['hit']['chars'][_esf_of(char)]
    if ak in c.get('actions') or ak in c.get('fragments'):
        return '攻击', 'hit_intervals（引擎判定框有 hit 框）'

    box = _box_rec(char, action)
    named = bool(_sweep_of(char).get(ak) or _idmap_of(char).get(ak))
    if box is not None:
        if box.get('hit'):
            return '攻击', 'action_index：转存有 hit 框（未进判定区间表，待查）'
        if named:
            return '攻击', ('action_index：转存无 hit 框，但名称表有招式名'
                            '（hit 框可能未录到，待实测）')
        return '状态动画', 'action_index：转存有记录但全程无 hit 框（受击/倒地/过渡等）'

    if named:
        return '攻击', 'sweep-fat / idmap 有招式名，但判定框转存里没有这个动作号（待实测）'

    if _native_of(action):
        return '未知', 'actions_native 有帧数据，但转存与名称表都没有（只参照）'

    return '未知', '转存 / 名称表 / 原生表都没有覆盖'


def is_gameplay(char, action):
    """该动作号是否属于对局帧。结算待机返回 False（L1 时间片必须剔除）。"""
    k, _ = kind(char, action)
    return k != '结算待机'


def classify(char, action):
    """一次拿全：动作号 / 名称 / 状态类 / 是否对局帧 / 各字段来源。"""
    d = load()
    ak = _akey(action)
    nm, nsrc = name(char, action)
    kd, ksrc = kind(char, action)
    rec = {
        'action': ak,
        'char': char,
        'name': nm,
        'name_src': nsrc,
        'kind': kd,
        'kind_src': ksrc,
        'gameplay': kd != '结算待机',
    }
    c = d['hit']['chars'][_esf_of(char)]
    a = c.get('actions', {}).get(ak)
    if a:
        rec['hit_seg'] = (a['start'], a['start'] + a['len_best'] - 1) if a.get('len_best') else None
        rec['hit_trust'] = a.get('len_trust')
        rec['start_trust'] = a.get('start_trust')
    nat = _native_of(action)
    if nat:
        rec['native_frame_total'] = nat.get('frame_total')
        rec['native_src'] = ('actions_native（**只参照**：与采集实测总帧比值 1.4~3.3 '
                             '无规律浮动，且 person↔角色归属未定；不可当动作总帧用）')
    box = _box_rec(char, action)
    if box is not None:
        rec['box_has_hit'] = box.get('hit')
        rec['box_spans'] = box.get('spans')
        rec['box_seen'] = box.get('seen')
        rec['box_src'] = 'action_index（boxes-snapshot 动作号级索引）'
    elif _anum(action) is not None:
        rec['box_has_hit'] = None
        rec['box_src'] = '判定框转存里没有这个动作号'
    return rec


def coverage(char, actions):
    """对一组观测动作号出覆盖率报告（按帧数或次数计）。

    actions: iterable，动作号可带权重 [(action, n), ...] 或纯动作号列表。
    """
    from collections import Counter
    cnt = Counter()
    for x in actions:
        if isinstance(x, (tuple, list)):
            cnt[_akey(x[0])] += x[1]
        else:
            cnt[_akey(x)] += 1
    total = sum(cnt.values()) or 1
    by_kind = Counter()
    unknown = Counter()
    gameplay = 0
    for ak, n in cnt.items():
        kd, _ = kind(char, ak)
        by_kind[kd] += n
        if kd == '未知':
            unknown[ak] += n
        if kd != '结算待机':
            gameplay += n
    return {
        'char': char,
        'n_distinct': len(cnt),
        'n_frames': total,
        'gameplay_frames': gameplay,
        'gameplay_ratio': round(gameplay / total, 4),
        'by_kind': dict(by_kind.most_common()),
        'unknown_actions': dict(unknown.most_common()),
        'unknown_ratio': round(sum(unknown.values()) / total, 4),
    }


def gaps():
    """已知缺口清单（写给交接文档 / 训练房补测排期）。"""
    d = load()
    out = []
    st = d['action_states'].get('states') or {}
    out.append({'issue': 'action_states 实为 %d 条（交接文档写 25 条）' % len(st),
                'impact': '仅统计口径差异，不影响映射'})
    out.append({'issue': '413 在五张表里全无覆盖（boxes-snapshot / idmap / sweep-fat / '
                        'states 白名单 / actions_native 都没有）',
                'impact': '已按实测归入「结算待机」；若其他采集里 413 出现在对局中，需重新判定'})
    out.append({'issue': '412/413 按玩家槽位出现（p1=413 / p2=412）仅单采集验证',
                'impact': '待更多采集确认是否对所有角色/槽位固定'})
    out.append({'issue': '412/413 都不在 boxes-snapshot 转存里（action_index 已确认）',
                'impact': '判定框层对结算画面无覆盖，符合预期（非对局帧）'})
    idx = d.get('index') or {}
    m = idx.get('meta') or {}
    if m:
        out.append({'issue': 'action_index：%d 动作，%d 有 hit 框、%d 无 hit 框'
                            % (m.get('n_action', 0), m.get('n_with_hit', 0),
                               m.get('n_no_hit', 0)),
                    'impact': '无 hit 框的 %d 个已可归为状态/受击/倒地/过渡动画，'
                              '不再靠 41 条白名单猜' % m.get('n_no_hit', 0)})
    for g in (d['hit'].get('meta') or {}).get('gaps', []):
        out.append({'issue': 'L0-1 缺口：%s %s %s' % (g.get('esf'), g.get('char'), g.get('issue')),
                    'impact': '该角色判定区间表不完整'})
    return out


if __name__ == '__main__':
    for ch, ak in (('cammy', 625), ('cammy', 413), ('cammy', 412), ('cammy', 1), ('cammy', 174)):
        r = classify(ch, ak)
        print(ak, r['kind'], '|', r['name'], '|', r['kind_src'], '| 对局帧', r['gameplay'])
    print()
    for g in gaps():
        print('缺口：', g['issue'])
