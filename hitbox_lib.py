# -*- coding: utf-8 -*-
"""判定区间表访问层（L0-1 识别层）。

数据来自 `data/hit_intervals.json`，由 `_build_hit_intervals.py` 从游戏本体转存
`boxes-snapshot.json` 生成。

**定位与红线**
- 本表是**识别层 + 判定区间候选**：给偷帧模型提供引擎通则（每招判定段在哪几帧）。
- **不参与帧数判定**。帧数事实只认采集实测；表里的 `table` / `native` 字段是参照。
- 长度口径：`len` 是观测值（命中时录的会含顿帧）；`len_active = len − 实测顿帧`；
  `len_best` 是推荐用的判定长度（能扣实测顿帧就扣，扣除存疑则退回观测值）。
  `len_trust` / `start_trust` 写明可信度，待实测的一律标出来。
- `reach_rel` 未通过实测校准（偏差 −0.53~+1.84），**只作参照，不可进判定**。

典型用法：
    import hitbox_lib as hb
    hb.interval('cammy', 'A625')        # -> (10, 4, '单实例一致')
    hb.get('cammy', 'A600')['clusters'] # 多实例簇
    hb.find('cammy', '2HP')             # 按招名反查动作号
"""
import json
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_PATH = os.path.join(_HERE, 'data', 'hit_intervals.json')

_cache = None
_index = None


def _norm(s):
    return str(s).strip().lower().replace(' ', '').replace('.', '').replace('-', '').replace('_', '')


def load(force=False):
    """读表（带缓存）。"""
    global _cache, _index
    if _cache is None or force:
        with open(_PATH, encoding='utf-8') as f:
            _cache = json.load(f)
        _index = {}
        for esf, c in _cache['chars'].items():
            for alias in (esf, c.get('key'), c.get('char')):
                if alias:
                    _index[_norm(alias)] = esf
    return _cache


def meta():
    return load()['meta']


def chars():
    """返回 {esf: {'char':…, 'key':…, 'stats':…}}。"""
    return {k: {'char': v.get('char'), 'key': v.get('key'), 'stats': v.get('stats')}
            for k, v in load()['chars'].items()}


def _esf_of(char):
    load()
    esf = _index.get(_norm(char))
    if esf is None:
        raise KeyError('判定区间表里没有这个角色：%r' % (char,))
    return esf


def _act_key(action):
    a = str(action).strip().upper()
    return a if a.startswith('A') else 'A' + a


def get(char, action):
    """取某招完整记录；残片返回 None（残片在 fragments 里）。"""
    c = load()['chars'][_esf_of(char)]
    return c['actions'].get(_act_key(action))


def fragment(char, action):
    c = load()['chars'][_esf_of(char)]
    return c['fragments'].get(_act_key(action))


def interval(char, action):
    """返回 (判定起点, 推荐判定长度 len_best, 长度可信度)。

    起点是「判定框最小起点」，不是帧表值；长度可信度见 len_trust。
    """
    a = get(char, action)
    if not a:
        return None
    return a['start'], a['len_best'], a['len_trust']


def segment(char, action):
    """判定段 (start, end)，1 基闭区间；长度来源见 segment_src()。"""
    st, ln, _ = interval(char, action)
    if st is None or ln is None:
        return None
    return (st, st + ln - 1)


def segment_src(char, action):
    """判定段各字段的来源标签，供报告分栏（事实/参照/建议）。"""
    a = get(char, action)
    if not a:
        return None
    return {'start_src': a['start_src'], 'len_src': a['len_best_src'],
            'start_trust': a['start_trust'], 'len_trust': a['len_trust'],
            'hitstop': a.get('hitstop'), 'hitstop_src': a.get('hitstop_src')}


def actions(char):
    """该角色进表的动作号列表（按数字序）。"""
    c = load()['chars'][_esf_of(char)]
    return sorted(c['actions'], key=lambda x: int(x[1:]) if x[1:].isdigit() else 0)


def find(char, name):
    """按招名反查动作号（匹配 name / name_en，去空格大小写不敏感）。"""
    c = load()['chars'][_esf_of(char)]
    t = _norm(name)
    out = []
    for ak, a in c['actions'].items():
        for f in ('name', 'name_en'):
            v = a.get(f)
            if v and _norm(v) == t:
                out.append(ak)
                break
    return sorted(out, key=lambda x: int(x[1:]) if x[1:].isdigit() else 0)


def pending(char=None):
    """列出「与表不一致 / 待实测」的动作，供训练房补测排期。"""
    out = []
    for esf, c in load()['chars'].items():
        if char is not None and esf != _esf_of(char):
            continue
        for ak, a in c['actions'].items():
            if a['start_delta'] is not None and a['start_delta'] != 0:
                out.append({'esf': esf, 'char': c.get('char'), 'action': ak,
                            'name': a.get('name'), 'start': a['start'],
                            'table_startup': a['table']['startup'],
                            'delta': a['start_delta'], 'trust': a['start_trust'],
                            'n_inst': a['n_inst']})
    return out


if __name__ == '__main__':
    m = meta()
    print('层', m['layer'])
    print('缺口', [(g['esf'], g['char'], g['issue']) for g in m['gaps']])
    for ch, ak in (('cammy', 'A625'), ('cammy', 'A604'), ('cammy', 'A902'), ('cammy', 'A915')):
        print(ch, ak, interval(ch, ak), segment(ch, ak), segment_src(ch, ak)['len_src'])
    print('cammy 2HP ->', find('cammy', '2HP'))
    print('cammy 待实测条数', len(pending('cammy')))
