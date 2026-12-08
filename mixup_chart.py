# -*- coding: utf-8 -*-
"""把数据库「打择投库」做成相生相克图（自包含 HTML）。

    python mixup_chart.py [--out 择相克图.html]

克制关系只按库里写的画（压准/延迟打/点投/点后撤各节），库里没写的标「—」不编。
"""
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DEFAULT = os.path.join(HERE, '择相克图.html')

# 克制矩阵：攻方三选 × 守方四选。只录库里有据的结论；None = 库里没写，图上标「—」
# 值 = (结果, 说明)  结果: win / lose / even
MATRIX = {
    '压准打': {
        '起身抢招': ('win', '打康'),
        '拆投': ('win', '空拆吃打康'),
        '站防/不动': ('even', '被防但你有加帧，继续择'),
        '延迟拆': None,
    },
    '投': {
        '起身抢招': ('lose', '抢招优先，投抓不到出招的人'),
        '拆投': ('lose', '被拆，会被反打'),
        '站防/不动': ('win', '站防防不了投'),
        '延迟拆': ('lose', '正是延迟拆吃的时间点'),
    },
    '点后撤': {
        '起身抢招': ('even', '接蹲防，防住可能的抢招'),
        '拆投': ('win', '他投空 → 打拆（空拆后摇 + 打康）'),
        '站防/不动': ('even', '不输，但也不拿'),
        '延迟拆': None,
    },
}

DEFENDER_ORDER = ['起身抢招', '拆投', '站防/不动', '延迟拆']
ATTACKER_ORDER = ['压准打', '投', '点后撤']

BADGE = {('win'): ('克他', '#166534', '#dcfce7'),
         ('lose'): ('被克', '#991b1b', '#fee2e2'),
         ('even'): ('平换', '#854d0e', '#fef9c3')}


def _rows(char):
    import sf6db
    return [r for r in sf6db.knowledge('打择投库.md') or []
            if r.get('section') == char]


def _sec(char, name):
    return [r for r in _rows(char) if r.get('section') == name]


def _table(header, rows):
    h = ''.join('<th>%s</th>' % c for c in header)
    body = ''
    for r in rows:
        body += '<tr>%s</tr>' % ''.join('<td>%s</td>' % c.replace('**', '')
                                        for c in r['cells'])
    return '<table><thead><tr>%s</tr></thead><tbody>%s</tbody></table>' % (h, body)


def svg_triangle():
    """左列 = 你的三个选择，右列 = 对手的选项，箭头 = 克制（库里有据的）。"""
    W, H = 680, 420
    atk = {'压准打': (150, 80), '投': (150, 210), '点后撤': (150, 340)}
    dfd = {'起身抢招': (530, 80), '拆投': (530, 210), '站防/不动': (530, 340)}
    parts = ['<svg viewBox="0 0 %d %d" width="100%%" style="max-width:680px">' % (W, H)]
    parts.append('''<defs><marker id="a" markerWidth="10" markerHeight="10" refX="8" refY="3" orient="auto">
      <path d="M0,0 L8,3 L0,6 z" fill="#334155"/></marker></defs>''')
    edges = [('压准打', '起身抢招', '打康'),
             ('压准打', '拆投', '空拆吃康'),
             ('投', '站防/不动', '防不住投'),
             ('点后撤', '投', '他投空 → 打拆')]
    for a, b, label in edges:
        src = atk.get(a) or dfd[a]
        dst = dfd.get(b) or atk[b]
        x1, y1 = src
        x2, y2 = dst
        if x1 < x2:
            x1 += 62
            x2 -= 62
        else:
            x1 -= 62
            x2 += 62
        parts.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="#334155" stroke-width="2.5" marker-end="url(#a)"/>' % (x1, y1, x2, y2))
        parts.append('<text x="%d" y="%d" font-size="13" fill="#334155" text-anchor="middle">%s</text>'
                     % ((x1 + x2) // 2, (y1 + y2) // 2 - 8, label))
    for name, (x, y) in atk.items():
        parts.append('<g><rect x="%d" y="%d" width="124" height="44" rx="8" fill="#1d4ed8"/>'
                     '<text x="%d" y="%d" font-size="17" fill="#fff" text-anchor="middle" dominant-baseline="central" font-weight="bold">%s</text></g>'
                     % (x - 62, y - 22, x, y, name))
    for name, (x, y) in dfd.items():
        parts.append('<g><rect x="%d" y="%d" width="124" height="44" rx="8" fill="#b45309"/>'
                     '<text x="%d" y="%d" font-size="17" fill="#fff" text-anchor="middle" dominant-baseline="central" font-weight="bold">%s</text></g>'
                     % (x - 62, y - 22, x, y, name))
    parts.append('<text x="150" y="395" font-size="14" fill="#1d4ed8" text-anchor="middle" font-weight="bold">你的选择</text>')
    parts.append('<text x="530" y="395" font-size="14" fill="#b45309" text-anchor="middle" font-weight="bold">他的选择</text>')
    return '\n'.join(parts) + '</svg>'


def build():
    cammy_rows = _rows('嘉米')
    sync_rows = _rows('嘉米对照（可直接用）')
    cap_rows = _rows('压准上限的代价')
    kit_rows = _rows('三件套对比')

    # 矩阵
    mx = ['<table><thead><tr><th>攻方 ↓ ＼ 守方 →</th>%s</tr></thead><tbody>' %
          ''.join('<th>%s</th>' % d for d in DEFENDER_ORDER)]
    for a in ATTACKER_ORDER:
        cells = ['<th style="text-align:left">%s</th>' % a]
        for d in DEFENDER_ORDER:
            v = MATRIX.get(a, {}).get(d)
            if v is None:
                cells.append('<td style="color:#94a3b8">—（库里没写）</td>')
            else:
                res, note = v
                fg, bg = BADGE[res][1], BADGE[res][2]
                cells.append('<td style="background:%s"><b style="color:%s">%s</b><br>%s</td>'
                             % (bg, fg, BADGE[res][0], note))
        mx.append('<tr>%s</tr>' % ''.join(cells))
    mx.append('</tbody></table>')

    html = '''<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>打择投 相生相克图（嘉米视角）</title>
<style>
body{font-family:"Microsoft YaHei",sans-serif;max-width:900px;margin:24px auto;padding:0 16px;color:#0f172a}
h1{font-size:22px} h2{font-size:17px;margin-top:28px;border-left:4px solid #1d4ed8;padding-left:8px}
table{border-collapse:collapse;width:100%%;font-size:14px;margin:8px 0}
th,td{border:1px solid #cbd5e1;padding:6px 8px;text-align:center}
th{background:#f1f5f9}
.muted{color:#64748b;font-size:13px}
.card{background:#f8fafc;border:1px solid #e2e8f0;border-radius:8px;padding:12px;margin:12px 0}
</style></head><body>
<h1>打择投 相生相克图（嘉米视角）</h1>
<p class="muted">数据来源：本机数据库「打择投库」（你自己立的择表），克制关系只画库里有据的，库里没写的标「—」。生成：%s</p>

<div class="card">
<h2 style="margin-top:0">三角：你的三个选择，各克什么</h2>
%s
<p class="muted">压准打 = 卡起身第 0 帧的 meaty；点后撤 = 点一下 → 退 → 蹲防 → 打拆。</p>
</div>

<div class="card">
<h2 style="margin-top:0">克制矩阵（详细）</h2>
%s
</div>

<div class="card">
<h2 style="margin-top:0">嘉米压准上限（加帧招的代价）</h2>
%s
<p class="muted">上限是理论值，实际常见要打折（见「实际常见」列）。</p>
</div>

<div class="card">
<h2 style="margin-top:0">三件套对比（点投 / 点后撤 / OD 流氓）</h2>
%s
</div>

<div class="card">
<h2 style="margin-top:0">起身择全表（嘉米：击倒+ → 打 / 投 时机）</h2>
%s
<p class="muted">「三择齐」= 打和投的时机都还成立；时机表按击倒+帧数排，DR = 绿冲取消。</p>
</div>
</body></html>''' % (
        __import__('time').strftime('%Y-%m-%d %H:%M'),
        svg_triangle(),
        ''.join(mx),
        _table(['指令', '上限', '实际常见'], cap_rows),
        _table(['变体', '破什么', '花费', '被防处境'], kit_rows),
        _table(cammy_rows[0]['header'], cammy_rows),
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
