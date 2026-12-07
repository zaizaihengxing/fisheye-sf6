# -*- coding: utf-8 -*-
"""原生命中的数据源接入层（角色作用域版）。

**命中数据是按角色存的：key 是角色内编号，不是全局编号。**
实测证据：hitdata_lua.json 的 slot0/slot1 共享 38 个 key，其中 30 个数值不同
（如 key 190：slot0 伤害 900/顿帧 13，slot1 伤害 0/顿帧 0）。
所以 entries 按 {scope: {key: 归一化记录}} 两级组织，绝不跨角色合并。
scope 保留原始出处名：Lua 导出是 'slot0'/'slot1'，原生导出是 'person0'/'person1'。
scope 与游戏角色的对应关系由上层确定（见 HANDOFF-命中数据接入层修复.md）。

    from native_hits_lib import status, scopes, get, all_entries
    status()          -> {'source': 'lua'|'native'|'none', 'count': 总记录数,
                          'scopes': [...], 'warnings': [...], ...}
    scopes()          -> ['slot0', 'slot1']
    get(scope, key)   -> 归一化后的命中数据 dict 或 None
    all_entries()     -> {scope: {key: 归一化记录}}

归一化字段（两边来源都映射到这里）：
    damage_ratio / owner_stop / target_stop / owner_invincible / target_invincible
    gauge_ratio / focus_ratio / resist_limit
    source    'lua' | 'native'
    raw       原始记录，保留以便追溯

数据源优先级：data/atemi_dump.json（原生）> data/hitdata_lua.json（Lua）。
文件存在但解析失败 → 回退下一来源，**并在 status()['warnings'] 里显式记录**。
"""
import io
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'data')
NATIVE = os.path.join(DATA, 'atemi_dump.json')
NATIVE_ALT = os.path.join(DATA, 'atemi_lua.json')   # AtemiDump.lua 的输出
LUA = os.path.join(DATA, 'hitdata_lua.json')

_CACHE = {}


def _load_json(path):
    """返回 (data, error)。文件不存在 → (None, None)；解析失败 → (None, 原因)。"""
    if not os.path.exists(path):
        return None, None
    try:
        return json.load(io.open(path, encoding='utf-8')), None
    except Exception as e:
        return None, '%s 解析失败：%s' % (os.path.basename(path), e)


def _norm(rec, source, mapping):
    e = {dst: rec.get(src) for dst, src in mapping.items()}
    e['source'] = source
    e['raw'] = rec
    return e


NATIVE_MAP = {
    'damage_ratio': 'DamageRatio',
    'owner_stop': 'OwnerStop',
    'target_stop': 'TargetStop',
    'owner_invincible': 'OwnerInvincible',
    'target_invincible': 'TargetInvincible',
    'gauge_ratio': 'GaugeRatio',
    'focus_ratio': 'FocusRatio',
    'resist_limit': 'ResistLimit',
}

LUA_MAP = {
    'damage_ratio': 'DmgValue',
    'owner_stop': 'HitStopOwner',
    'target_stop': 'HitStopTarget',
    'target_invincible': 'MutekiTime',
    'gauge_ratio': 'SuperOwn',
    'focus_ratio': 'FocusOwn',
    'resist_limit': 'ArmorPoint',
}


def _norm_native(dump):
    """支持两种原生格式：

    A. 直出：{ 'person0': { key: {AtemiData 字段...} }, ... }
    B. AtemiDump.lua：{ 'persons': [ {'index':0, 'extra_common_id':9, 'atemi':{...}} ] }
    """
    out = {}
    if isinstance(dump, dict) and dump.get('persons'):
        for p in dump['persons']:
            scope = 'person%s' % p.get('index', 0)
            entries = p.get('atemi') or {}
            out[scope] = {str(k): _norm(rec, 'native', NATIVE_MAP)
                          for k, rec in entries.items()}
            if p.get('extra_common_id') is not None:
                _CACHE.setdefault('esf', {})[scope] = p['extra_common_id']
        return out
    for person, entries in (dump or {}).items():
        if not isinstance(entries, dict) or person == '__esf__':
            continue
        out[person] = {str(k): _norm(rec, 'native', NATIVE_MAP)
                       for k, rec in (entries or {}).items()}
    return out


def _norm_lua(lua):
    """hitdata_lua.json 结构：{ slots: [{ slot, entries: { key: {param:[...],common:[...]} } }] }"""
    out = {}
    for slot in (lua or {}).get('slots') or []:
        entries = slot.get('entries') or {}
        if not entries:
            continue
        scope = 'slot%d' % slot.get('slot', len(out))
        norm = {}
        for key, rec in entries.items():
            ps = (rec or {}).get('param') or []
            p = ps[0] if ps else {}
            e = _norm(p, 'lua', LUA_MAP)
            e['owner_invincible'] = None   # Lua HIT_DT 没有这个字段
            e['raw'] = rec
            norm[str(key)] = e
        out[scope] = norm
    return out


def load():
    """返回 (entries, status)；原生优先，解析失败显式警告后回退。"""
    if 'entries' in _CACHE:
        return _CACHE['entries'], _CACHE['status']

    warnings = []
    native, err = _load_json(NATIVE)
    if err:
        warnings.append(err)
    if not native:
        alt, err2 = _load_json(NATIVE_ALT)
        if err2:
            warnings.append(err2)
        if alt:
            native = alt
            _CACHE['native_path'] = os.path.basename(NATIVE_ALT)
    lua, err = _load_json(LUA)
    if err:
        warnings.append(err)

    if native:
        entries = _norm_native(native)
        status = {'source': 'native',
                  'path': _CACHE.get('native_path') or os.path.basename(NATIVE)}
    elif lua:
        entries = _norm_lua(lua)
        status = {'source': 'lua', 'path': os.path.basename(LUA)}
    else:
        entries, status = {}, {'source': 'none', 'path': None}

    status['count'] = sum(len(v) for v in entries.values())
    status['unique_keys'] = len(set(k for v in entries.values() for k in v))
    status['scopes'] = sorted(entries)
    status['warnings'] = warnings

    _CACHE['entries'] = entries
    _CACHE['status'] = status
    return entries, status


def status():
    _entries, st = load()
    return st


def scopes():
    entries, _st = load()
    return sorted(entries)


def get(scope, key):
    entries, _st = load()
    return (entries.get(scope) or {}).get(str(key))


def all_entries():
    entries, _st = load()
    return entries


def reload():
    _CACHE.clear()
    return status()


def main(argv):
    import sys
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    st = status()
    print('```')
    print('命中的数据源')
    print('  来源      %s' % st['source'])
    print('  记录数    %d（唯一 key %d，key 是角色内编号）' % (st['count'], st['unique_keys']))
    print('  作用域    %s' % ', '.join(st['scopes']))
    for w in st['warnings']:
        print('  ⚠ %s' % w)
    print()
    if st['source'] == 'native':
        print('  已使用游戏原生命中数据（AtemiData，49 字段）')
    elif st['source'] == 'lua':
        print('  当前用 Lua 导出的 HIT_DT')
        print('  升级路径：python _probe_atemi.py --dump → python _check_atemi.py')
    else:
        print('  没有可用的命中数据')
    print('```')
    return 0


if __name__ == '__main__':
    import sys
    sys.exit(main(sys.argv[1:]))