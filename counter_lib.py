# -*- coding: utf-8 -*-
"""对策库 v1：局面 × 对手习惯 → 对策 + 训练设法 + 验收。

格斗模型决策层的第一版：规则人工编（Master 玩家知识），
v2 用高手回放的选择分布替换/增强（见 HANDOFF-格斗模型v1.md）。

收益数字一律带来源：原生伤害（actions_native/hitdata_lua）或标「未实测」。
每条规则必须给可测的验收指标（KPI 字段），没有就不收。

    from counter_lib import advise
    advise(habit_profiles) -> [advice...]
"""

RULES = [
    {
        'id': 'shimmy_vs_tech',
        'situation': 'throw_mixup',
        'habits': ('tech_delayed', 'tech_instant'),
        'min_confidence': '倾向',
        'title': '晃拆（诱拆确反）',
        'why': '投择局面对手爱拆投（%s %.0f%%，n=%d）——拆投挥空有硬直，后撤诱拆再确反，收益高于硬投',
        'drill': '训练房设「dummy 投技拆投」→ 贴身压制中后撤一步 → 看拆投挥空 → 立刻确反（用你窗口够的最重招）',
        'accept_metric': 'shimmy_count',
        'accept_text': '下次报告「晃拆成功」次数上升（本场 %d 次）',
        'payoff_note': '确反伤害按原生帧表选招；拆投挥空硬直未实测，窗口暂按可确反处理',
    },
    {
        'id': 'trap_vs_mash',
        'situation': 'close_pressure',
        'habits': ('mash',),
        'min_confidence': '倾向',
        'title': '停手陷阱（等抢确反）',
        'why': '对手贴身爱抢招（%s %.0f%%，n=%d）——压到一半停手，让他抢在空处，防住即确反',
        'drill': '训练房设「dummy 受身后抢 LP」→ 贴身 2LP 后停手 → 防住抢招 → 确反',
        'accept_metric': 'punish_rate',
        'accept_text': '下次报告确反率不低于本场',
        'payoff_note': '确反伤害走 punish_window 原生数据',
    },
    {
        'id': 'throw_vs_turtle',
        'situation': 'my_blocked',
        'habits': ('block',),
        'min_confidence': '癖',
        'title': '投/绿冲破龟',
        'why': '我出手被防后对手全程按住后退（%s %.0f%%，n=%d）——防投择失衡，加投和绿冲',
        'drill': '训练房设「dummy 全程防御」→ 被防后立刻投 / 绿冲取消压 → 观察投命中与绿冲后续',
        'accept_metric': 'my_blocks',
        'accept_text': '下次报告「我出手被防」次数下降（本场 %d 次）',
        'payoff_note': '投伤害未接入（idmap 缺投技），收益暂不量化',
    },
]

_CONF_RANK = {'样本不足': 0, '倾向': 1, '癖': 2}


def advise(profiles, kpi_row=None):
    """profiles: habit_lib.profile 输出。返回建议列表（可能为空）。"""
    out = []
    for rule in RULES:
        p = profiles.get(rule['situation'])
        if not p:
            continue
        if p['dominant'] not in rule['habits']:
            continue
        if _CONF_RANK.get(p['confidence'], 0) < _CONF_RANK[rule['min_confidence']]:
            continue
        habit_cn = {'tech_delayed': '延迟拆投', 'tech_instant': '即时拆投',
                    'mash': '抢招', 'block': '按住后退防守'}.get(p['dominant'], p['dominant'])
        now = (kpi_row or {}).get(rule['accept_metric'])
        out.append({
            'rule_id': rule['id'],
            'title': rule['title'],
            'phenomenon': rule['why'] % (habit_cn, p['share'] * 100, p['n']),
            'drill': rule['drill'],
            'accept_metric': rule['accept_metric'],
            'accept_text': rule['accept_text'] % (now if now is not None else 0),
            'accept_target': now,
            'payoff_note': rule['payoff_note'],
            'confidence': p['confidence'],
            'n': p['n'],
        })
    return out