# -*- coding: utf-8 -*-
"""匿名数据贡献（默认关，玩家确认才开）。

只导出聚合数字：角色、KPI、反应/被防分布、局面×防守选项计数。
不含玩家昵称、精确时间、原始采集文件。开启后每场自动发送到
公开收集服务（服务端白名单校验，代码开源）；本机 contrib/ 留底，
断网排队、恢复补传。关闭则数据不出本机。
"""
import io
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
_SETTINGS = os.path.join(HERE, 'data', 'settings.json')
OUT = os.path.join(HERE, 'contrib')

KPI_FIELDS = ['contacts', 'punished', 'punishable', 'punish_rate', 'late_block_rate',
              'missed_whiffs', 'my_whiff_punished', 'opp_whiffs', 'my_punishable_whiffs',
              'tech_punished', 'opp_tech_attempts', 'shimmy_count',
              'i_get_hit', 'i_blocks', 'lost_damage', 'my_attacks', 'opp_attacks',
              'my_hits', 'my_blocks', 'missed']

# 服务端白名单（routes.mjs）：只发这两个集合里的键，免得整份被 400 拒收
SITUATIONS = ('throw_mixup', 'close_pressure', 'my_blocked', 'knockdown')
OPTIONS = ('tech_delayed', 'tech_instant', 'parry', 'impact', 'jump', 'reversal',
           'mash', 'block', 'block_late', 'multi')


def _situation_options(row):
    """本场局面×防守选项计数。采集文件不在或解析失败返回 None——不猜、不填假数据。"""
    cap = row.get('capture')
    path = os.path.join(HERE, 'captures', cap) if cap else ''
    if not path or not os.path.exists(path):
        return None
    try:
        import habit_lib
        import timeline_lib
        profs = habit_lib.profile(timeline_lib.analyze(path)['events'],
                                  opp=row.get('opp') or '?')
    except Exception:
        return None
    out = {}
    for sk, p in profs.items():
        if sk in SITUATIONS:
            cats = {c: n for c, n in (p.get('cats') or {}).items() if c in OPTIONS}
            if cats:
                out[sk] = cats
    return out


def enabled():
    try:
        return bool(json.load(io.open(_SETTINGS, encoding='utf-8')).get('contribute'))
    except Exception:
        return False


def set_enabled(v):
    d = {}
    try:
        d = json.load(io.open(_SETTINGS, encoding='utf-8'))
    except Exception:
        pass
    d['contribute'] = bool(v)
    os.makedirs(os.path.dirname(_SETTINGS), exist_ok=True)
    io.open(_SETTINGS, 'w', encoding='utf-8').write(json.dumps(d, ensure_ascii=False, indent=1))


def _char_keys():
    try:
        return set(json.load(io.open(os.path.join(HERE, 'names-zh.json'), encoding='utf-8')))
    except Exception:
        return set()


def export_latest():
    """把最新一场 KPI 匿名化后写入 contrib/<match_id>.json；已存在则跳过。"""
    p = os.path.join(HERE, 'data', 'kpi.jsonl')
    if not os.path.exists(p):
        return None
    last = None
    for line in io.open(p, encoding='utf-8'):
        line = line.strip()
        if line:
            try:
                last = json.loads(line)
            except Exception:
                pass
    if not last or not last.get('match_id'):
        return None
    out = os.path.join(OUT, '%s.json' % last['match_id'])
    if os.path.exists(out):
        return {'path': out, 'sent': False}
    chars = _char_keys()
    me = last.get('me')
    opp = last.get('opp')
    sits = _situation_options(last)
    doc = {
        'schema': 2,
        'tool': 'fisheye-sf6',
        'match_id': last['match_id'],
        'date': (last.get('time') or '')[:10],
        'online': last.get('online'),
        'me_char': me if me in chars else None,
        'opp_char': opp if opp in chars else None,
        'kpi': {k: last.get(k) for k in KPI_FIELDS},
        'reaction_kinds': last.get('reaction_kinds') or {},
        'blocked_by_cmd': last.get('blocked_by_cmd') or {},
        'situation_options': sits or {},
    }
    os.makedirs(OUT, exist_ok=True)
    io.open(out, 'w', encoding='utf-8').write(json.dumps(doc, ensure_ascii=False, indent=1))
    sent = _upload(doc)
    if sent:
        os.replace(out, out[:-5] + '.sent.json')
    return {'path': out, 'sent': sent, 'situation': sits is not None}


ENDPOINT = 'https://fisheye-data-eo7kc0704vn.qoder.zone/functions/v1/app/api/collect'


def _upload(doc):
    import urllib.request
    # 网关要求同源 Origin 头（防跨站伪造）；桌面客户端显式带上
    origin = ENDPOINT.split('/functions/')[0]
    req = urllib.request.Request(
        ENDPOINT, data=json.dumps(doc, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'Origin': origin}, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status in (200, 201)
    except Exception:
        return False


def retry_pending():
    """补传排队中的文件；返回 (成功数, 剩余数)。"""
    ok = 0
    for f in pending():
        p = os.path.join(OUT, f)
        try:
            doc = json.load(io.open(p, encoding='utf-8'))
        except Exception:
            continue
        if _upload(doc):
            os.replace(p, p[:-5] + '.sent.json')
            ok += 1
    return ok, len(pending())


def pending():
    if not os.path.isdir(OUT):
        return []
    return sorted(f for f in os.listdir(OUT)
                  if f.endswith('.json') and not f.endswith('.sent.json'))


def sent_count():
    if not os.path.isdir(OUT):
        return 0
    return len([f for f in os.listdir(OUT) if f.endswith('.sent.json')])