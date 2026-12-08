# -*- coding: utf-8 -*-
"""生成动作索引 `data/action_index.json`（L0-2 识别层用）。

只从 `boxes-snapshot.json`（103 MB）抽**动作号级**的最小信息，不复制几何：
    {ESF: {"char":…, "key":…, "actions": {A###: {"hit": bool, "spans": n, "len":…, "seen":…}}}}

用途：区分「这个动作号在判定框转存里存在但没有 hit 框」（= 状态/受击/倒地/过渡动画）
与「这个动作号根本不在转存里」（= 真未知）。前者不必再靠 41 条白名单猜。

口径：识别层，不参与帧数判定。
"""
import json
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
# boxes-snapshot.json（103MB 离线判定框源）合并去重后仍在备份目录；
# 这是纯离线构建输入，产物 action_index.json 已生成，重跑时才需要它。
_LEGACY = os.path.join(os.path.dirname(_HERE), 'backup-merge-dedupe-20261209-0437',
                       'B-归档目录', '_归档', 'legacy-json-20261207')
_SRC = os.environ.get('BOXES_SNAPSHOT') or os.path.join(_LEGACY, 'boxes-snapshot.json')
_CHARS = os.path.join(_HERE, 'chars-esf.json')
_OUT = os.path.join(_HERE, 'data', 'action_index.json')


def main():
    with open(_SRC, encoding='utf-8') as f:
        box = json.load(f)
    with open(_CHARS, encoding='utf-8') as f:
        ce = json.load(f)

    # chars-esf: {ESF: 角色名}；反查 sf6db key 用 hit_intervals（已对齐）
    hi_path = os.path.join(_HERE, 'data', 'hit_intervals.json')
    key_of = {}
    if os.path.exists(hi_path):
        with open(hi_path, encoding='utf-8') as f:
            hi = json.load(f)
        for esf, c in hi.get('chars', {}).items():
            key_of[esf] = c.get('key')

    out = {}
    n_act = n_hit = 0
    for esf, acts in box.items():
        rows = {}
        for ak, a in acts.items():
            spans = a.get('spans') or []
            hit = any(b.get('k') == 'hit' for sp in spans for b in (sp.get('b') or []))
            rows[ak] = {'hit': hit, 'spans': len(spans),
                        'len': a.get('len'), 'seen': a.get('seen')}
            n_act += 1
            n_hit += 1 if hit else 0
        out[esf] = {'char': ce.get(esf), 'key': key_of.get(esf), 'actions': rows}

    meta = {
        'layer': 'L0-2 识别层（动作号级索引，不参与帧数判定）',
        'source': 'boxes-snapshot.json（游戏本体判定框转存）',
        'n_esf': len(out), 'n_action': n_act, 'n_with_hit': n_hit,
        'n_no_hit': n_act - n_hit,
        'fields': {'hit': '该动作号任一 span 含 hit 框', 'spans': 'span 条数',
                   'len': 'boxes.len（≠ margin_frame，不可当总帧）',
                   'seen': '观测次数'},
        'usage': '有 hit → 攻击招（判定区间见 hit_intervals.json）；'
                 '无 hit → 状态/受击/倒地/过渡动画；不在表里 → 真未知',
    }
    with open(_OUT, 'w', encoding='utf-8') as f:
        json.dump({'meta': meta, 'chars': out}, f, ensure_ascii=False)

    print('实体', len(out), '动作', n_act, '有hit', n_hit, '无hit', n_act - n_hit)
    print('输出', _OUT, '%.0f KB' % (os.path.getsize(_OUT) / 1024))
    # 抽查 412/413
    for esf in ('ESF_009', 'ESF_002'):
        if esf in out:
            for ak in ('A412', 'A413', 'A600', 'A1'):
                print(' ', esf, ak, out[esf]['actions'].get(ak, '不在转存里'))


if __name__ == '__main__':
    main()
