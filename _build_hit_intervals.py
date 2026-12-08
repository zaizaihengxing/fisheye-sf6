# -*- coding: utf-8 -*-
"""L0-1 判定区间表生成器：从游戏本体转存 boxes-snapshot.json 生成 data/hit_intervals.json。

定位：**识别层 + 判定区间候选**。给偷帧模型提供引擎通则（每招的判定段），
不再靠单招手工标注。**不参与帧数判定**——帧数事实仍只认采集实测。

口径（2026-12-08 实测核对，见 HANDOFF-升级模型-20261208-2334.md §4 及本轮修正）：
  1 实例分离：按 span 的全局帧 `g` 连续段切分，间隔 > 3 帧视为新实例
    （同一动作号存在多次观测实例、帧原点不同，第二簇起点普遍 +10/+12/+14）。
  2 判定起点：取**最小簇**起点。嘉米 33 个可比对动作里 30 个 == 帧表发生帧；
    不一致的 3 个全是多段/派生残片。
  3 判定长度：**仅单实例（或多簇同值）采信**，多实例不采信写 null。
    实测单实例 11 个里 9 个 == 帧表持续；623 系（623LK/623MK）框比帧表多 2 帧
    → 一律带 len_trust 标记，差 ±2 以内标「待实测」。
  4 残片：单实例且 len<=2 且 start<=2 判为派生残片，**不进表**，单独放 fragments。
  5 零尺寸框（w<=0 或 h<=0）不计入判定帧。
  6 几何：存原始框 + px/ox，reach_rel = max(x+w) - px。
    **reach 未通过实测校准**（与 dist-observed 实测最大命中距离偏差 −0.53~+1.84），
    仅作参照，**不可进判定**。

红线：不改写采集事实；原生/帧表值只作参照字段；第三方压起身数据不涉及。
"""
import json
import os

ROOT = os.path.dirname(os.path.abspath(__file__))
TASKS = os.path.normpath(os.path.join(ROOT, '..'))
# boxes-snapshot.json（103MB 离线判定框源）合并去重后仍在备份目录；
# 这是纯离线构建输入，产物 hit_intervals.json 已生成，重跑时才需要它。
LEGACY = os.path.join(TASKS, 'backup-merge-dedupe-20261209-0437',
                      'B-归档目录', '_归档', 'legacy-json-20261207')

SNAP = os.environ.get('HITBOX_SNAP') or os.path.join(LEGACY, 'boxes-snapshot.json')
OUT = os.path.join(ROOT, 'data', 'hit_intervals.json')

GAP = 3          # g 间隔 > GAP 切新实例
FRAG_LEN = 2     # 残片：len <= 2
FRAG_START = 2   # 残片：start <= 2
TOL = 2          # 长度与帧表差 <= TOL 标「待实测」

# 演出招（超必杀/双方向必杀）：帧表 startup 不含演出帧，框起点含演出帧，
# 两者**口径不同不可直接比对**。仅按指令串粗判，标 heuristic。
import re as _re
_SUPER_RE = _re.compile(r'(236236|214214|236214|214236)')
# 蓄力招（46 / 28 / [2]8 / [4]6）：帧表给的是蓄力完成后的发生帧，框原点含蓄力段，
# 两者口径不同。同样只按指令串粗判，标 heuristic。
_CHARGE_RE = _re.compile(r'^(\[?2\]?8|46|28|\[?4\]?6)')
# 帧表脏值：startup 大得离谱（实测见 E. Honda 28MK = 1139）
_ABSURD_STARTUP = 100

# chars-esf.json 里没有 esf 字段的角色，用英文名补映射
_ALIAS = {
    'chun-li': 'chunli',
    'akuma': 'gouki_akuma',
    'm.bison': 'vega_mbison',
    'viper': 'cviper',
}


def _r(v, n=3):
    return None if v is None else round(float(v), n)


def _load(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def _hit_boxes(sp):
    return [b for b in (sp.get('b') or [])
            if b.get('k') == 'hit' and (b.get('w') or 0) > 0 and (b.get('h') or 0) > 0]


def clusters_of(act):
    """按观测实例分离，返回实例列表。

    **关键（2026-12-08 修正）**：span 的 `g` 记的是该 span 的**起始**全局帧，
    一个跨 N 帧的合并 span 会让下一条 span 的 g 跳 N。因此不能用「g 间隔 > GAP」
    判新实例（会把同一次观测切成多簇），必须用**覆盖连续性**：
        prev_end_g = prev.g + (prev.f1 - prev.f0)
        row.g > prev_end_g + GAP  -> 新观测实例
    """
    rows = []
    for sp in (act.get('spans') or []):
        hits = _hit_boxes(sp)
        if not hits:
            continue
        rows.append((sp['g'], sp['f0'], sp['f1'], hits, sp.get('px'), sp.get('ox')))
    if not rows:
        return []
    rows.sort(key=lambda r: r[0])
    groups = [[rows[0]]]
    for r in rows[1:]:
        last = groups[-1][-1]
        prev_end_g = last[0] + (last[2] - last[1])
        if r[0] > prev_end_g + GAP:
            groups.append([r])
        else:
            groups[-1].append(r)

    out = []
    for grp in groups:
        frames = set()
        boxes = {}
        pxs, oxs, reach = [], [], None
        for g, f0, f1, hits, px, ox in grp:
            frames.update(range(f0, f1 + 1))
            for b in hits:
                key = (_r(b['x']), _r(b['y']), _r(b['w']), _r(b['h']))
                boxes[key] = 1
                if px is not None:
                    rr = b['x'] + b['w'] - px
                    reach = rr if reach is None else max(reach, rr)
            if px is not None:
                pxs.append(_r(px))
            if ox is not None:
                oxs.append(_r(ox))
        fs = sorted(frames)
        out.append({
            'start': fs[0],
            'end': fs[-1],
            'len': len(fs),
            'contig': (fs[-1] - fs[0] + 1 == len(fs)),
            'g0': grp[0][0],
            'g1': grp[-1][0] + (grp[-1][2] - grp[-1][1]),
            'n_span': len(grp),
            'boxes': [list(k) for k in sorted(boxes)],
            'px': sorted(set(pxs)),
            'ox': sorted(set(oxs)),
            'reach_rel': _r(reach),
        })
    return out


def _kind(cmd):
    """按指令串粗分招式类别（heuristic，仅用于统计与标注，不进判定）。"""
    if not cmd:
        return '无名'
    c = cmd.replace(' ', '')
    if _SUPER_RE.search(c):
        return '超必杀'
    if '>' in c:
        return '派生'
    if _re.match(r'^(\[?\d\]?)?(LP|MP|HP|LK|MK|HK)+$', c):
        return '普通招'
    if _re.search(r'(236|214|623|22|28|41236|63214|\[2\]8|46)', c):
        return '必杀/指令招'
    return '其他'


def _to_int(v):
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return int(v)
    s = str(v).strip().replace('*', '')
    try:
        return int(float(s))
    except ValueError:
        return None


def _table_ref(sf6db_moves, idmap_moves, akey):
    """帧表/原生参照：sf6db 优先（带 source 标签），idmap 兜底。"""
    num = akey[1:]
    ref = {'startup': None, 'active': None, 'src': None,
           'native_startup_raw': None, 'native_windows': None, 'native_margin_frame': None}
    m = (sf6db_moves or {}).get(num)
    if m and isinstance(m.get('frames'), dict):
        fr = m['frames']
        ref['startup'] = _to_int(fr.get('startup'))
        ref['active'] = _to_int(fr.get('active'))
        ref['src'] = fr.get('source')
        nat = fr.get('native') or {}
        ref['native_startup_raw'] = _to_int(nat.get('startup_raw'))
        ref['native_windows'] = nat.get('windows')
        ref['native_margin_frame'] = _to_int(nat.get('margin_frame'))
    if ref['startup'] is None and idmap_moves:
        im = idmap_moves.get(akey)
        if im and isinstance(im.get('frame'), dict):
            fr = im['frame']
            ref['startup'] = _to_int(fr.get('startup'))
            ref['active'] = _to_int(fr.get('active'))
            ref['src'] = fr.get('src')
    return ref


def _name_ref(sf6db_moves, idmap_moves, sweep, akey):
    num = akey[1:]
    m = (sf6db_moves or {}).get(num)
    if m and m.get('cmd'):
        return m['cmd'], m.get('en'), 'sf6db'
    im = (idmap_moves or {}).get(akey)
    if im and (im.get('command') or im.get('en')):
        return im.get('command'), im.get('en'), 'idmap'
    sw = (sweep or {}).get(akey)
    if sw and (sw.get('command') or sw.get('name')):
        return sw.get('command'), sw.get('name'), 'sweep-fat'
    return None, None, None


def build():
    snap = _load(SNAP)
    if snap is None:
        raise SystemExit('找不到 boxes-snapshot：%s' % SNAP)
    chars_esf = _load(os.path.join(ROOT, 'chars-esf.json'), {})
    idmap = _load(os.path.join(ROOT, 'idmap-master.json'), {})
    sf6db = _load(os.path.join(ROOT, 'data', 'sf6db.json'), {})
    dist_obs = _load(os.path.join(LEGACY, 'dist-observed.json'), {}) or {}
    hitdata = sf6db.get('hitdata') or {}

    db_chars = sf6db.get('characters') or {}
    esf2key = {}
    for k, v in db_chars.items():
        if isinstance(v, dict) and v.get('esf'):
            esf2key[int(v['esf'])] = k

    def key_of(esf, en_name):
        n = int(esf.split('_')[1])
        if n in esf2key:
            return esf2key[n]
        return _ALIAS.get((en_name or '').lower())

    reach_diffs = []
    chars_out = {}
    for esf in sorted(snap):
        en_name = chars_esf.get(esf)
        ckey = key_of(esf, en_name)
        acts_in = snap[esf] or {}
        sf_moves = (db_chars.get(ckey) or {}).get('moves') if ckey else None
        id_moves = (idmap.get(ckey) or {}).get('moves') if ckey else None
        sweep = _load(os.path.join(LEGACY, 'sweep-fat-%s.json' % ckey), {}) if ckey else {}

        actions, fragments = {}, {}
        st = {'n_action': len(acts_in), 'n_with_hit': 0, 'n_in_table': 0,
              'n_fragment': 0, 'n_start_cmp': 0, 'n_start_eq': 0,
              'n_native_cmp': 0, 'n_native_eq': 0, 'n_super_gap': 0,
              'n_charge_gap': 0, 'n_table_absurd': 0,
              'n_len_cmp': 0, 'n_len_eq': 0, 'n_len_trusted': 0, 'n_len_spread': 0,
              'n_hitstop_known': 0}

        for akey in sorted(acts_in, key=lambda x: int(x[1:]) if x[1:].isdigit() else 0):
            cls = clusters_of(acts_in[akey])
            if not cls:
                continue
            st['n_with_hit'] += 1
            start = min(c['start'] for c in cls)
            n_inst = len(cls)
            # 只用「观测到动作开头」的实例（start == 最小起点）定长度，
            # 避免录制中途才开始、把判定段截短的实例污染。
            head = [c for c in cls if c['start'] == start]
            length = min(c['len'] for c in head)      # 干净观测（未命中/未顿帧）
            len_max = max(c['len'] for c in head)     # 含顿帧拉伸的观测
            len_spread = len_max - length
            base = '单实例' if n_inst == 1 else '多实例取最短'

            if length <= FRAG_LEN and start <= FRAG_START and len_max <= FRAG_LEN:
                fragments[akey] = {'start': start, 'len': length, 'clusters': cls}
                st['n_fragment'] += 1
                continue

            cmd, en, name_src = _name_ref(sf_moves, id_moves, sweep, akey)
            ref = _table_ref(sf_moves, id_moves, akey)

            super_like = bool(cmd and _SUPER_RE.search(cmd))
            charge_like = bool(cmd and _CHARGE_RE.match(cmd.replace(' ', '')))
            table_absurd = bool(ref['startup'] is not None and ref['startup'] > _ABSURD_STARTUP)
            start_delta = None
            if ref['startup'] is not None:
                st['n_start_cmp'] += 1
                start_delta = start - ref['startup']
                if start_delta == 0:
                    st['n_start_eq'] += 1
            native_eq = None
            if ref['native_startup_raw'] is not None:
                st['n_native_cmp'] += 1
                native_eq = (start == ref['native_startup_raw'] + 1)
                if native_eq:
                    st['n_native_eq'] += 1

            if ref['startup'] is None:
                start_trust = '无表参照'
            elif start_delta == 0:
                start_trust = '与%s一致' % ref['src']
            elif table_absurd:
                start_trust = '帧表值异常(%s，待实测)' % ref['startup']
                st['n_table_absurd'] += 1
            elif super_like and start_delta > 0:
                start_trust = '演出招口径差(表值不含演出帧，待实测)'
                st['n_super_gap'] += 1
            elif charge_like:
                start_trust = '蓄力招口径差(表值与框原点不同，待实测)'
                st['n_charge_gap'] += 1
            else:
                start_trust = '与%s不一致(差%+d，待实测)' % (ref['src'], start_delta)

            # 顿帧扣除：观测几乎都是「命中时」录的，判定帧被顿帧拉长。
            # 顿帧只认 hitdata 实测（目前仅 cammy / ed），其余角色顿帧未知。
            hitstop = None
            ids = (sf_moves or {}).get(akey[1:], {}).get('frames', {}).get('hit_ids') if sf_moves else None
            hd = (hitdata.get(ckey) or {}) if ckey else {}
            if ids and hd:
                stops = [hd[str(i)].get('hitstop_owner') for i in ids
                         if str(i) in hd and hd[str(i)].get('hitstop_owner') is not None]
                if stops:
                    hitstop = max(stops)
            deduct_suspect = False
            len_active = None
            if hitstop is not None and length - hitstop >= 1:
                len_active = length - hitstop
                # 扣除后不足 2 帧：多半是 hit_ids→hitdata 映射不对（例如 623LK 扣成 1 帧），
                # 不采信扣除结果，退回观测值并标存疑。
                if len_active < 2:
                    deduct_suspect = True
            if len_active is not None and not deduct_suspect:
                best_len = len_active
                best_src = '判定框最短实例 − 实测顿帧'
            else:
                best_len = length
                best_src = ('判定框最短实例（顿帧扣除存疑）' if deduct_suspect
                            else '判定框最短实例（可能含顿帧）')

            if ref['active'] is None:
                trust = base + '无表参照'
            else:
                diff = best_len - ref['active']
                st['n_len_cmp'] += 1
                if diff == 0:
                    st['n_len_eq'] += 1
                    st['n_len_trusted'] += 1
                    trust = ('扣实测顿帧后与帧表一致' if len_active is not None
                             else base + '一致')
                elif (len_active is None or deduct_suspect) and diff > 0:
                    trust = '疑似含顿帧(观测比表多%d帧，%s待实测)' % (
                        diff, '顿帧扣除存疑' if deduct_suspect else '顿帧未知')
                elif (len_active is None or deduct_suspect) and diff < 0:
                    trust = '观测比表短%d帧(可能录制截短或表值偏大，待实测)' % (-diff)
                elif abs(diff) <= TOL:
                    trust = '%s待实测(差%+d)' % (base, diff)
                else:
                    trust = '%s偏差大(差%+d)' % (base, diff)
            if len_spread:
                trust += '；另有顿帧拉伸观测(+%d帧)' % len_spread
                st['n_len_spread'] += 1
            if hitstop is not None:
                st['n_hitstop_known'] += 1

            reach = None
            for c in cls:
                if c['reach_rel'] is not None:
                    reach = c['reach_rel'] if reach is None else max(reach, c['reach_rel'])

            dobs = dist_obs.get('%s|%s' % (ckey, akey)) if ckey else None
            if dobs and reach is not None and dobs.get('max_dist') is not None:
                reach_diffs.append(dobs['max_dist'] - reach)

            actions[akey] = {
                'name': cmd,
                'name_en': en,
                'name_src': name_src,
                'n_inst': n_inst,
                'start': start,
                'start_src': '判定框最小簇',
                'start_delta': start_delta,
                'start_trust': start_trust,
                'native_start_eq': native_eq,
                'super_like': super_like,
                'charge_like': charge_like,
                'table_startup_absurd': table_absurd,
                'len': length,
                'len_src': '判定框最短实例（观测值，可能含顿帧）',
                'len_max': len_max,
                'len_spread': len_spread,
                'hitstop': hitstop,
                'hitstop_src': 'hitdata 实测' if hitstop is not None else None,
                'len_active': len_active,
                'deduct_suspect': deduct_suspect,
                'len_best': best_len,
                'len_best_src': best_src,
                'len_trust': trust,
                'reach_rel': _r(reach),
                'reach_src': '框几何参照（未校准，不可进判定）',
                'clusters': cls,
                'table': ref,
                'dist_observed': dobs,
                'start_eq_table': (ref['startup'] == start) if ref['startup'] is not None else None,
                'has_frag_cluster': any(c['len'] <= FRAG_LEN and c['start'] <= FRAG_START for c in cls),
            }
            st['n_in_table'] += 1

        chars_out[esf] = {
            'char': en_name,
            'key': ckey,
            'actions': actions,
            'fragments': fragments,
            'stats': st,
        }

    reach_diffs.sort()
    cal = None
    if reach_diffs:
        cal = {'n': len(reach_diffs),
               'min': _r(reach_diffs[0]),
               'median': _r(reach_diffs[len(reach_diffs) // 2]),
               'max': _r(reach_diffs[-1])}

    # 起点交叉核对汇总（按帧表来源分组）
    by_src = {}
    for c in chars_out.values():
        for a in c['actions'].values():
            src = a['table']['src'] or '无'
            s = by_src.setdefault(src, {'n': 0, 'eq': 0, 'super_gap': 0,
                                        'charge_gap': 0, 'table_absurd': 0, 'other_gap': 0})
            if a['start_delta'] is None:
                continue
            s['n'] += 1
            if a['start_delta'] == 0:
                s['eq'] += 1
            elif a['table_startup_absurd']:
                s['table_absurd'] += 1
            elif a['super_like'] and a['start_delta'] > 0:
                s['super_gap'] += 1
            elif a['charge_like']:
                s['charge_gap'] += 1
            else:
                s['other_gap'] += 1
    tot_native_cmp = sum(c['stats']['n_native_cmp'] for c in chars_out.values())
    tot_native_eq = sum(c['stats']['n_native_eq'] for c in chars_out.values())
    residual = {}
    for c in chars_out.values():
        for a in c['actions'].values():
            if a['start_delta'] is None or a['start_delta'] == 0:
                continue
            if a['super_like'] or a['charge_like'] or a['table_startup_absurd']:
                continue
            k = _kind(a['name'])
            residual[k] = residual.get(k, 0) + 1
    cross = {
        'by_table_src': by_src,
        'residual_mismatch_by_kind': residual,
        'native_startup_raw_plus1_eq_start': '%d/%d' % (tot_native_eq, tot_native_cmp),
        'finding': '原生来源的框起点 == 原生 startup_raw+1，吻合率高；帧表来源的不一致集中在'
                   '必杀/超必杀/派生多段招（表值不含演出帧、框起点含演出帧）与动作号命名未验证的动作。'
                   '不一致一律标「待实测」，既不采信表值也不改写框值。',
        'residual_note': '剔除演出招/蓄力招/帧表脏值后仍不一致的，普通招里出现固定 +14 偏移簇'
                         '（Luke 2HP、A.K.I. HP、E. Honda 6HK、Ingrid HP）与大幅偏移'
                         '（Ed 5LP +71、Sagat LP +127、Elena LP +65），疑似动作号错配或框原点偏移。',
        'usage': '框起点只作识别层候选；与表不一致的招需训练房逐帧实测或游戏内探针确认后才能采信。',
    }

    gaps = []
    for esf, en_name in sorted(chars_esf.items()):
        if esf not in snap:
            gaps.append({'esf': esf, 'char': en_name, 'issue': 'chars-esf 有、判定框转存缺'})
    for esf in sorted(snap):
        if esf not in chars_esf:
            gaps.append({'esf': esf, 'char': None, 'issue': '判定框转存有、chars-esf 无（角色未知）'})

    meta = {
        'generated': '2026-12-08',
        'layer': 'L0-1 识别层 / 判定区间候选',
        'source': 'boxes-snapshot.json（游戏本体转存）',
        'redline': '帧数事实仍只认采集实测；本表不参与帧数判定，只提供识别与判定区间候选。',
        'rules': {
            'instance': '按 span 全局帧 g 连续段分离，间隔 > %d 帧切新实例' % GAP,
            'start': '判定起点 = 最小簇起点',
            'len': 'len = 观测到动作开头的实例里最短的判定帧数（观测值，命中时录的会含顿帧）；'
                   'len_max/len_spread = 最长实例与差值；'
                   'hitstop 只认 hitdata 实测（现仅 cammy/ed），len_active = len − hitstop；'
                   'len_best = 有实测顿帧就取 len_active，否则取 len（标注可能含顿帧）',
            'len_trust': '与帧表差 0=一致；±%d 以内=待实测；更大=偏差大' % TOL,
            'fragment': '单实例且 len<=%d 且 start<=%d 判为派生残片，不进表' % (FRAG_LEN, FRAG_START),
            'zero_box': 'w<=0 或 h<=0 的 hit 框不计入判定帧',
            'geometry': 'reach_rel = max(x+w) - px（px=自身位置）；未通过实测校准，仅参照',
        },
        'reach_calibration': {
            'method': 'dist-observed 实测最大命中距离 - reach_rel',
            'result': cal,
            'verdict': '偏差离散（未通过校准），reach 不可进判定' if cal else '无校准样本',
        },
        'cross_check': cross,
        'gaps': gaps,
    }
    return {'meta': meta, 'chars': chars_out}


def main():
    data = build()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, separators=(',', ':'))
    m = data['meta']
    print('写出', OUT, '%.1f KB' % (os.path.getsize(OUT) / 1024.0))
    tot = {'n_action': 0, 'n_with_hit': 0, 'n_in_table': 0, 'n_fragment': 0,
           'n_start_cmp': 0, 'n_start_eq': 0, 'n_native_cmp': 0, 'n_native_eq': 0,
           'n_super_gap': 0, 'n_charge_gap': 0, 'n_table_absurd': 0,
           'n_len_cmp': 0, 'n_len_eq': 0, 'n_len_trusted': 0, 'n_len_spread': 0,
              'n_hitstop_known': 0}
    for v in data['chars'].values():
        for k in tot:
            tot[k] += v['stats'][k]
    print('角色实体', len(data['chars']), '动作', tot['n_action'], '有hit框', tot['n_with_hit'],
          '进表', tot['n_in_table'], '残片', tot['n_fragment'])
    print('起点==帧表发生帧 %d/%d（演出招口径差 %d，蓄力招口径差 %d，帧表脏值 %d）'
          % (tot['n_start_eq'], tot['n_start_cmp'], tot['n_super_gap'],
             tot['n_charge_gap'], tot['n_table_absurd']))
    print('起点==原生 startup_raw+1 %d/%d' % (tot['n_native_eq'], tot['n_native_cmp']))
    print('判定长度(取最短实例/扣实测顿帧)==帧表持续 %d/%d（可采信 %d；顿帧已知 %d 个动作；'
          '另有拉伸观测 %d 个动作）'
          % (tot['n_len_eq'], tot['n_len_cmp'], tot['n_len_trusted'],
             tot['n_hitstop_known'], tot['n_len_spread']))
    for src, s in sorted(m['cross_check']['by_table_src'].items()):
        print('  起点核对[%s] 一致 %d/%d 演出 %d 蓄力 %d 脏值 %d 其他 %d'
              % (src, s['eq'], s['n'], s['super_gap'], s['charge_gap'],
                 s['table_absurd'], s['other_gap']))
    print('reach 校准', m['reach_calibration']['result'], m['reach_calibration']['verdict'])
    for g in m['gaps']:
        print('缺口', g['esf'], g['char'], g['issue'])


if __name__ == '__main__':
    main()
