# -*- coding: utf-8 -*-
"""把数据库「打择投库 + 起攻库 + 安全跳库 + 逆向择库」做成攻防相生相克图（自包含 HTML）。

    python mixup_chart.py [--out 择相克图.html]

结论分两档，图上分开标注：
  库   = 数据库择表里有据的原文结论
  推演 = 用格斗机制（投破装甲/蓝防只防打击/凹无敌/延迟起身晃时机等）推出来的，
         待实战验证，单独汇总成清单
帧数据一律从 sf6db 读，库改了重跑即可。
"""
import io
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DEFAULT = os.path.join(HERE, '择相克图.html')

# 克制矩阵：值 = (win/lose/even, 说明, 来源'库'/'推演')
MATRIX = {
    '压准打（卡第0帧）': {
        '站防': ('even', '被防但你有加帧，继续择', '库'),
        '即时拆投': ('win', '空拆吃打康', '库'),
        '抢招': ('win', '破抢招（打康）', '库'),
        '起身乱动': ('win', '破抢招（打康）', '库'),
        '凹（无敌技）': ('lose', '无敌吸掉压准（除非骗出再打）', '推演'),
        '延迟起身': ('lose', '压准卡的是起身第 0 帧，被晃就打空', '推演'),
    },
    '加帧攻击（继续压）': {
        '站防': ('even', '打中/被防都是你有利，继续压制', '库'),
        '蹲防': ('even', '同上（看招的上下段判定）', '库'),
        '延迟拆投': ('win', '帧数大的拳脚（起手慢、持续长）压住延迟拆的时间窗', '用户口述'),
        '蓝防': ('lose', '被蓝防大确反', '推演'),
        '迸发': ('lose', '被装甲吸掉再吃迸发', '推演'),
    },
    '延迟打': {
        '抢招': ('win', '破抢招的收招（确反）', '库'),
        '起身乱动': ('win', '抢空后确反', '库'),
        '延迟拆投': ('win', '他的拆投输入落空 → 打康', '库'),
        '凹（无敌技）': ('win', '凹后空放，等他落地确反', '库'),
        '延迟起身': ('even', '等你动了才出手，晚起不晚打', '推演'),
        '蓝防': ('lose', '被蓝防确反', '推演'),
    },
    '投（直接投）': {
        '站防': ('win', '站防防不了投（库：破防）', '库'),
        '蹲防': ('win', '库：投=破防', '库'),
        '不动等': ('win', '不动就是被投', '库'),
        '即时拆投': ('lose', '被拆，会被反打', '库'),
        '延迟拆投': ('lose', '正是延迟拆吃的时间点', '库'),
        '抢招': ('lose', '抢招优先，投抓不到出招的人', '库'),
        '凹（无敌技）': ('lose', '凹全程无敌，投抓不到', '推演'),
        '迸发': ('win', '投破迸发装甲（装甲只防打击）', '推演'),
        '蓝防': ('win', '投不可被蓝防，只能拆', '推演'),
        '延迟起身': ('lose', '投的时机被晚起晃掉', '推演'),
    },
    '点投（点一下→投）': {
        '站防': ('win', '点一下锁进防守心态，跟投', '库'),
        '即时拆投': ('lose', '三件套对比：点投被拆投', '库'),
    },
    '点后撤（点→退→蹲防→打拆）': {
        '即时拆投': ('win', '他投空 → 打拆（空拆后摇 + 打康）', '库'),
        '延迟拆投': ('win', '同打拆', '库'),
        '抢招': ('even', '接蹲防，防住可能的抢招', '库'),
        '站防': ('even', '不输，但也不拿', '库'),
        '凹（无敌技）': ('win', '同骗：蹲防等凹落空确反', '推演'),
    },
    'OD 流氓·中段（236PP~K）': {
        '蹲防': ('win', '中段破蹲防（起手 20）', '库'),
        '站防': ('even', '被防 0 帧，不亏', '库'),
        '凹（无敌技）': ('lose', '无敌吸掉', '推演'),
        '蓝防': ('lose', '打击系可被蓝防', '推演'),
        '延迟起身': ('lose', '时机被晚起晃掉', '推演'),
    },
    'OD 流氓·上段（236PP~2K）': {
        '站防': ('even', '被防 −2', '库'),
        '蹲防': ('lose', '蹲防躲上段', '推演'),
        '凹（无敌技）': ('lose', '无敌吸掉', '推演'),
        '蓝防': ('lose', '打击系可被蓝防', '推演'),
    },
    'OD 流氓·下段（236PP~无输入）': {
        '站防': ('win', '下段，站防防不住（起手 50）', '库'),
        '蹲防': ('even', '被防 −2', '库'),
        '凹（无敌技）': ('lose', '无敌吸掉', '推演'),
        '蓝防': ('lose', '打击系可被蓝防', '推演'),
    },
    '安全跳（跳攻压起身）': {
        '凹（无敌技）': ('win', '能躲无敌技，落地能防', '库'),
        '站防': ('even', '被防有加帧（j.MK +8 等）', '库'),
        '蓝防': ('lose', '跳攻可被蓝防', '推演'),
        '延迟起身': ('even', '落地仍在压，重新择', '推演'),
    },
    '空跳（不攻击）': {
        '凹（无敌技）': ('win', '骗招（库：骗招/投择）', '库'),
        '即时拆投': ('win', '骗投择', '库'),
        '投（对方投）': None,
    },
    '骗（等一手，不出招）': {
        '凹（无敌技）': ('win', '破凹', '库'),
        '抢招': ('win', '破抢空', '库'),
        '不动等': ('even', '什么都不拿', '推演'),
    },
}

ATTACKER_ORDER = ['压准打（卡第0帧）', '加帧攻击（继续压）', '延迟打', '投（直接投）',
                  '点投（点一下→投）', '点后撤（点→退→蹲防→打拆）',
                  'OD 流氓·中段（236PP~K）', 'OD 流氓·上段（236PP~2K）',
                  'OD 流氓·下段（236PP~无输入）',
                  '安全跳（跳攻压起身）', '空跳（不攻击）', '骗（等一手，不出招）']
DEFENDER_ORDER = ['站防', '蹲防', '即时拆投', '延迟拆投', '抢招', '起身乱动',
                  '凹（无敌技）', '迸发', '蓝防', '延迟起身', '不动等']
BADGE = {'win': ('克他', '#166534', '#dcfce7'),
         'lose': ('被克', '#991b1b', '#fee2e2'),
         'even': ('平换', '#854d0e', '#fef9c3')}


def _sec_rows(lib, section):
    import sf6db
    return [r for r in sf6db.knowledge(lib + '.md') or []
            if r.get('section') == section]


def _table(header, rows):
    h = ''.join('<th>%s</th>' % c for c in header)
    body = ''
    for r in rows:
        body += '<tr>%s</tr>' % ''.join('<td>%s</td>' % c.replace('**', '')
                                        for c in r['cells'])
    return '<table><thead><tr>%s</tr></thead><tbody>%s</tbody></table>' % (h, body)


def svg_map():
    """左列攻方 12 类、右列守方 11 类。实线箭头=库里有据；虚线箭头=机制推演。"""
    W, H = 900, 1080
    def y(i, n):
        return 40 + (1000 - 40) * (i + 0.5) / n
    ax, dx = 200, 700
    parts = ['<svg viewBox="0 0 %d %d" width="100%%" style="max-width:900px">' % (W, H)]
    parts.append('''<defs><marker id="g" markerWidth="10" markerHeight="10" refX="8" refY="3" orient="auto">
      <path d="M0,0 L8,3 L0,6 z" fill="#166534"/></marker>
      <marker id="r" markerWidth="10" markerHeight="10" refX="8" refY="3" orient="auto">
      <path d="M0,0 L8,3 L0,6 z" fill="#991b1b"/></marker></defs>''')

    def node(x, yy, text, color):
        parts.append('<g><rect x="%d" y="%d" width="190" height="34" rx="7" fill="%s"/>'
                     '<text x="%d" y="%d" font-size="14" fill="#fff" text-anchor="middle" '
                     'dominant-baseline="central" font-weight="bold">%s</text></g>'
                     % (x - 95, yy - 17, color, x, yy, text))

    edges = [  # (攻, 守, 颜色, 说明, 来源, dashed)
        ('压准打（卡第0帧）', '抢招', '#166534', '打康', '库', False),
        ('压准打（卡第0帧）', '即时拆投', '#166534', '空拆吃康', '库', False),
        ('压准打（卡第0帧）', '凹（无敌技）', '#991b1b', '无敌吸掉', '推演', True),
        ('加帧攻击（继续压）', '延迟拆投', '#166534', '大拳脚压时间窗', '口述', True),
        ('延迟打', '延迟拆投', '#166534', '打康', '库', False),
        ('延迟打', '抢招', '#166534', '收招确反', '库', False),
        ('投（直接投）', '站防', '#166534', '破防', '库', False),
        ('投（直接投）', '凹（无敌技）', '#991b1b', '投抓不到无敌', '推演', True),
        ('投（直接投）', '迸发', '#166534', '投破装甲', '推演', True),
        ('点投（点一下→投）', '站防', '#166534', '锁防心态', '库', False),
        ('点后撤（点→退→蹲防→打拆）', '即时拆投', '#166534', '打拆', '库', False),
        ('OD 流氓·中段（236PP~K）', '蹲防', '#166534', '中段', '库', False),
        ('OD 流氓·下段（236PP~无输入）', '站防', '#166534', '下段', '库', False),
        ('OD 流氓·上段（236PP~2K）', '蹲防', '#991b1b', '蹲防躲上段', '推演', True),
        ('安全跳（跳攻压起身）', '凹（无敌技）', '#166534', '躲无敌技', '库', False),
        ('空跳（不攻击）', '凹（无敌技）', '#166534', '骗凹', '库', False),
        ('骗（等一手，不出招）', '凹（无敌技）', '#166534', '破凹', '库', False),
        ('即时拆投', '投（直接投）', '#991b1b', '拆投反打', '库', False),
        ('延迟拆投', '投（直接投）', '#991b1b', '延迟拆', '库', False),
        ('抢招', '投（直接投）', '#991b1b', '投抓不到出招', '库', False),
    ]
    for a, d, color, label, src, dashed in edges:
        y1 = y(ATTACKER_ORDER.index(a), len(ATTACKER_ORDER)) if a in ATTACKER_ORDER \
            else y(DEFENDER_ORDER.index(a), len(DEFENDER_ORDER))
        y2 = y(DEFENDER_ORDER.index(d), len(DEFENDER_ORDER)) if d in DEFENDER_ORDER \
            else y(ATTACKER_ORDER.index(d), len(ATTACKER_ORDER))
        x1 = ax + 95 if a in ATTACKER_ORDER else dx - 95
        x2 = dx - 95 if d in DEFENDER_ORDER else ax + 95
        dash = ' stroke-dasharray="6,4"' if dashed else ''
        parts.append('<line x1="%d" y1="%.0f" x2="%d" y2="%.0f" stroke="%s" stroke-width="2"%s marker-end="url(#%s)" opacity="0.75"/>'
                     % (x1, y1, x2, y2, color, dash,
                        'g' if color == '#166534' else 'r'))
        parts.append('<text x="%.0f" y="%.0f" font-size="12" fill="#334155" text-anchor="middle">%s%s</text>'
                     % ((x1 + x2) / 2, (y1 + y2) / 2 - 5, label,
                        '' if src == '库' else ('（口述）' if src == '用户口述' else '（推演）')))
    for i, a in enumerate(ATTACKER_ORDER):
        node(ax, y(i, len(ATTACKER_ORDER)), a, '#1d4ed8')
    for i, d in enumerate(DEFENDER_ORDER):
        node(dx, y(i, len(DEFENDER_ORDER)), d, '#b45309')
    parts.append('<text x="%d" y="20" font-size="15" fill="#1d4ed8" text-anchor="middle" font-weight="bold">你的选择（攻）</text>' % ax)
    parts.append('<text x="%d" y="20" font-size="15" fill="#b45309" text-anchor="middle" font-weight="bold">他的选择（防）</text>' % dx)
    return '\n'.join(parts) + '</svg>'


def build():
    cap = _sec_rows('打择投库', '压准上限的代价')
    kit = _sec_rows('打择投库', '三件套对比')
    od = _sec_rows('打择投库', '三、点后 OD 流氓（派生中段）')
    delay = _sec_rows('打择投库', '延迟打能打三样东西')
    oki = _sec_rows('起攻库', '嘉米')
    safejump = _sec_rows('安全跳库', '嘉米（9 个击倒招可安全跳）')
    air = _sec_rows('逆向择库', '空中招怎么选')
    crossup = _sec_rows('逆向择库', '嘉米的击倒 → 起跳时机')

    # 大矩阵 + 推演清单
    mx = ['<table><thead><tr><th style="text-align:left">攻方 ↓ ＼ 守方 →</th>%s</tr></thead><tbody>'
          % ''.join('<th>%s</th>' % d for d in DEFENDER_ORDER)]
    inferred = []
    for a in ATTACKER_ORDER:
        cells = ['<th style="text-align:left;white-space:nowrap">%s</th>' % a]
        for d in DEFENDER_ORDER:
            v = MATRIX.get(a, {}).get(d)
            if v is None or v is None and v != ('win', '', ''):
                cells.append('<td style="color:#94a3b8">—</td>')
                continue
            res, note, src = v
            tag = '' if src == '库' else (
                '<span style="color:#b45309">口述</span><br>' if src == '用户口述'
                else '<span style="color:#7c3aed">推演</span><br>')
            border = '' if src == '库' else ' border:1px dashed #a78bfa;'
            if src != '库':
                inferred.append((a, d, res, note, src))
            cells.append('<td style="background:%s;%s"><b style="color:%s">%s</b><br>%s<span style="font-size:12px">%s</span></td>'
                         % (BADGE[res][2], border, BADGE[res][1], BADGE[res][0], tag, note))
        mx.append('<tr>%s</tr>' % ''.join(cells))
    mx.append('</tbody></table>')

    inf = ['<table><thead><tr><th>攻方</th><th>守方</th><th>结论</th><th>依据</th><th>来源</th></tr></thead><tbody>']
    for a, d, res, note, src in inferred:
        inf.append('<tr><td>%s</td><td>%s</td><td><b style="color:%s">%s</b></td><td style="text-align:left">%s</td><td>%s</td></tr>'
                   % (a, d, BADGE[res][1], BADGE[res][0], note, src))
    inf.append('</tbody></table>')

    html = '''<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>起身攻防 相生相克图（嘉米视角）</title>
<style>
body{font-family:"Microsoft YaHei",sans-serif;max-width:960px;margin:24px auto;padding:0 16px;color:#0f172a}
h1{font-size:22px} h2{font-size:17px;margin-top:28px;border-left:4px solid #1d4ed8;padding-left:8px}
table{border-collapse:collapse;width:100%%;font-size:13px;margin:8px 0}
th,td{border:1px solid #cbd5e1;padding:5px 7px;text-align:center}
th{background:#f1f5f9}
.muted{color:#64748b;font-size:13px}
.card{background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:12px;margin:12px 0}
</style></head><body>
<h1>起身攻防 相生相克图（嘉米视角）</h1>
<p class="muted">数据来源：本机数据库「打择投库 / 起攻库 / 安全跳库 / 逆向择库」（你自己立的表）。
结论分两档：<b>库</b> = 择表里有据的原文；<span style="color:#7c3aed"><b>推演</b></span> = 用格斗机制
（投破装甲 / 蓝防只防打击 / 凹全程无敌 / 延迟起身晃时机 / 上段蹲防躲）推出来的，待实战验证。
生成：%s</p>

<div class="card">
<h2 style="margin-top:0">攻防克制地图（12 攻 × 11 防）</h2>
%s
<p class="muted">实线箭头 = 库里有据；虚线箭头 = 机制推演。绿 = 前者克后者，红 = 被克。</p>
</div>

<div class="card">
<h2 style="margin-top:0">克制矩阵（逐格说明）</h2>
%s
</div>

<div class="card">
<h2 style="margin-top:0">推演结论清单（%d 条，待实战验证）</h2>
<p class="muted">这些格子是格斗机制推出来的，不在你的库里。开回放/训练场验一条划一条，
验完进库就升级成「库」。</p>
%s
</div>

<div class="card">
<h2 style="margin-top:0">延迟打能打的三样</h2>
%s
</div>

<div class="card">
<h2 style="margin-top:0">OD 流氓三变体（点后派生）</h2>
%s
</div>

<div class="card">
<h2 style="margin-top:0">嘉米压准上限</h2>
%s
</div>

<div class="card">
<h2 style="margin-top:0">三件套对比（点投 / 点后撤 / OD 流氓）</h2>
%s
</div>

<div class="card">
<h2 style="margin-top:0">嘉米起身择全表（起攻库：有利帧 × 类型 × 时机）</h2>
%s
<p class="muted">类型 = 加帧攻击 / 压起身 / 安全跳 / 空跳 / 投；命中/被防 = 该时机打完的帧数账。</p>
</div>

<div class="card">
<h2 style="margin-top:0">嘉米安全跳（9 个击倒招）</h2>
%s
</div>

<div class="card">
<h2 style="margin-top:0">空中招怎么选（逆向择 · 被防加帧）</h2>
%s
</div>

<div class="card">
<h2 style="margin-top:0">嘉米击倒 → 起跳/逆向时机</h2>
%s
</div>
</body></html>''' % (
        time.strftime('%Y-%m-%d %H:%M'),
        svg_map(),
        ''.join(mx),
        len(inferred),
        ''.join(inf),
        _table(['打什么', '怎么打', '结果'], delay),
        _table(['招', '起手', '被防', '判定', '伤害'], od),
        _table(['指令', '上限', '实际常见'], cap),
        _table(['变体', '破什么', '花费', '被防处境'], kit),
        _table(oki[0]['header'], oki),
        _table(safejump[0]['header'], safejump),
        _table(air[0]['header'], air),
        _table(crossup[0]['header'], crossup),
    )
    return html


def main(argv):
    out = OUT_DEFAULT
    if '--out' in argv:
        out = argv[argv.index('--out') + 1]
    io.open(out, 'w', encoding='utf-8').write(build())
    print('written %s' % out)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
