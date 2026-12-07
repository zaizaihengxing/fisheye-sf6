# -*- coding: utf-8 -*-
"""鱼眼 · 街霸6复盘 · 主程序（单文件壳）

双击运行：自动检测游戏 → 缺零件自动补（只加不改）→ 开游戏 → 本地网页看复盘。
用户全程只看到一个窗口。数据不出本机。
"""
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
import html as html_mod
from http.server import HTTPServer, BaseHTTPRequestHandler

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

if getattr(sys, 'frozen', False):
    HERE = os.path.dirname(sys.executable)  # exe 所在目录 = 程序根
else:
    HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # sf6-db 根
BUNDLE = os.path.join(HERE, 'app', 'bundle')
DATA = os.path.join(HERE, 'data')
CAP = os.path.join(HERE, 'captures')
sys.path.insert(0, HERE)
import lang
def get_desktop():
    # 真实桌面（OneDrive 重定向也对）
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf)
        if buf.value:
            return buf.value
    except Exception:
        pass
    return os.path.join(os.path.expanduser('~'), 'Desktop')


def desk_dir():
    return os.path.join(get_desktop(), 'FishEye Reports' if lang.get_lang() == 'en' else '回放分析报告')
PORT = 8765

GAME_CANDIDATES = [
    r'D:\Program Files (x86)\Steam\steamapps\common\Street Fighter 6',
    r'C:\Program Files (x86)\Steam\steamapps\common\Street Fighter 6',
    r'C:\Program Files\Steam\steamapps\common\Street Fighter 6',
]

STATE = {'game_dir': None, 'bridge_ok': False, 'recording': False, 'msg': '启动中…'}


def find_game():
    for p in GAME_CANDIDATES:
        if os.path.exists(os.path.join(p, 'StreetFighter6.exe')):
            return p
    # Steam 注册表
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                           r'SOFTWARE\WOW6432Node\Valve\Steam')
        steam = winreg.QueryValueEx(k, 'InstallPath')[0]
        p = os.path.join(steam, 'steamapps', 'common', 'Street Fighter 6')
        if os.path.exists(os.path.join(p, 'StreetFighter6.exe')):
            return p
    except Exception:
        pass
    return None


def ensure_components(game):
    """只加不改：缺 dinput8 才补；已有的一律不碰。桥插件缺才补。"""
    added = []
    dinput = os.path.join(game, 'dinput8.dll')
    if not os.path.exists(dinput):
        import shutil
        shutil.copy(os.path.join(BUNDLE, 'dinput8.dll'), dinput)
        added.append('核心组件')
    plug_dir = os.path.join(game, 'reframework', 'plugins')
    os.makedirs(plug_dir, exist_ok=True)
    plug = os.path.join(plug_dir, 'sf6-web-bridge.dll')
    if not os.path.exists(plug):
        import shutil
        shutil.copy(os.path.join(BUNDLE, 'reframework', 'plugins', 'sf6-web-bridge.dll'), plug)
        added.append('采集桥')
    return added


def game_running():
    out = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq StreetFighter6.exe', '/FO', 'CSV', '/NH'],
                         capture_output=True, text=True).stdout
    return 'StreetFighter6.exe' in out


def launch_game():
    os.startfile('steam://rungameid/1364780')


def bridge_pairing(game):
    p = os.path.join(game, 'reframework', 'data', 'sf6-web-bridge', 'pairing.txt')
    if os.path.exists(p):
        return io.open(p, encoding='utf-8').read().strip()
    return None


def check_bridge(game):
    # 只验证 WebSocket 配对成功（桥在菜单也活着；完整游戏状态解析太严格）
    code = bridge_pairing(game)
    if not code:
        return False
    try:
        from websocket import create_connection
        ws = create_connection('ws://127.0.0.1:47821', timeout=5)
        ws.send(json.dumps({'op': 'hello', 'code': code}))
        r = json.loads(ws.recv())
        ws.close()
        return bool(r.get('ok'))
    except Exception:
        return False


def jload(name):
    p = os.path.join(DATA, name)
    if not os.path.exists(p):
        return []
    out = []
    for line in io.open(p, encoding='utf-8', errors='ignore'):
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except Exception:
                pass
    return out


def start_record():
    if STATE['recording']:
        return
    STATE['recording'] = True
    def run():
        out = os.path.join(CAP, 'auto_%s.jsonl' % time.strftime('%H%M%S'))
        if getattr(sys, 'frozen', False):
            cmd = [sys.executable, '--record-worker', '--out', out, '--report']
        else:
            cmd = [sys.executable, os.path.join(HERE, 'yuyan.py'),
                   'record', '--out', out, '--report']
        subprocess.run(cmd, cwd=HERE)
        STATE['recording'] = False
    threading.Thread(target=run, daemon=True).start()


def maybe_contribute():
    try:
        import contrib_lib
        if contrib_lib.enabled():
            r = contrib_lib.export_latest()
            if r:
                if r['sent']:
                    print(lang.t('匿名贡献已自动发送（本机 contrib 文件夹留底）'), flush=True)
                else:
                    print(lang.t('贡献文件已排队（网络恢复后自动补传）：%s') % r['path'], flush=True)
                if not r.get('situation'):
                    print(lang.t('本场没算局面分布（采集文件缺失或解析失败），其余汇总照常发送。'), flush=True)
    except Exception as e:
        print('贡献文件生成失败：%s' % e, flush=True)


def dashboard_html():
    pres = jload('prescriptions.jsonl')
    kpis = jload('kpi.jsonl')
    habits = jload('habits.jsonl')
    p = pres[-1] if pres else None
    t = lang.t
    h = []
    h.append('<html><head><meta charset="utf-8"><title>%s</title>' % t('鱼眼 · 街霸6复盘'))
    h.append('<style>body{font-family:"Microsoft YaHei",sans-serif;max-width:860px;margin:24px auto;padding:0 16px;color:#222}'
             '.card{border:1px solid #ddd;border-radius:8px;padding:16px;margin:12px 0}'
             'h1{font-size:22px}h2{font-size:16px;margin:0 0 8px}'
             'table{border-collapse:collapse;width:100%}td,th{border:1px solid #eee;padding:6px 8px;font-size:13px;text-align:left}'
             '.ok{color:#0a7d32}.bad{color:#c0392b}.muted{color:#888;font-size:12px}'
             'button{padding:8px 18px;font-size:14px;border-radius:6px;border:1px solid #888;background:#f5f5f5;cursor:pointer}'
             '</style></head><body>')
    h.append('<h1>%s</h1>' % t('鱼眼 · 街霸6复盘'))
    h.append('<p class="muted"><a href="/lang/zh">中文</a> ｜ <a href="/lang/en">English</a></p>')
    status = t('游戏运行中') if game_running() else t('游戏未启动')
    bridge = t('采集桥已连接') if STATE['bridge_ok'] else t('采集桥未连接（开游戏后自动连）')
    h.append('<p class="muted">%s ｜ %s ｜ %s</p>' % (status, bridge, t('数据只在本机')))
    auto = t('自动监听中：开打即录，打完自动出报告') if STATE.get('auto_on') else t('等游戏进训练房/对局后自动开始监听')
    h.append('<div class="card"><h2>%s</h2><p class="muted">%s</p></div>' % (
        auto, t('不用点任何按钮。正常打或播回放就行，打完报告自动弹出来。')))
    # 处方卡
    h.append('<div class="card"><h2>%s</h2>' % t('最近一条处方'))
    if p:
        h.append('<p><b>%s</b>%s</p>' % (t('现象：'), lang.tr(p.get('phenomenon', ''), warn=False)))
        h.append('<p><b>%s</b>%s</p>' % (t('练法：'), lang.tr(p.get('drill', ''), warn=False)))
        if p.get('route_note'):
            h.append('<p><b>%s</b>%s</p>' % (t('收益：'), lang.tr(p['route_note'], warn=False)))
        h.append('<p><b>%s</b>%s</p>' % (t('验收：'), lang.tr(p.get('accept_text', ''), warn=False)))
        h.append('<p class="muted">%s ｜ %s %s</p>' % (p.get('time', ''), t('对手'), p.get('opp', '?')))
    else:
        h.append('<p class="muted">%s</p>' % t('还没有处方，录一场就有了'))
    h.append('</div>')
    # KPI
    h.append('<div class="card"><h2>%s</h2>' % t('进步曲线（最近 8 场）'))
    if kpis:
        h.append('<table><tr><th>%s</th><th>%s</th><th>%s</th><th>%s</th><th>%s</th><th>%s</th></tr>' % (
            t('时间'), t('对手'), t('交手'), t('确反'), t('防晚率'), t('漏差合')))
        for r in kpis[-8:]:
            lb = r.get('late_block_rate')
            h.append('<tr><td>%s</td><td>%s</td><td>%s</td><td>%s/%s</td><td>%s</td><td>%s</td></tr>' % (
                r.get('time', '')[5:], r.get('opp', '?'), r.get('contacts', '?'),
                r.get('punished', 0), r.get('punishable', 0),
                ('%d%%' % (lb * 100)) if lb is not None else '—',
                r.get('missed_whiffs', '—')))
        h.append('</table>')
    else:
        h.append('<p class="muted">%s</p>' % t('还没有对局数据'))
    h.append('</div>')
    # 习惯
    if habits:
        h.append('<div class="card"><h2>%s</h2><table><tr><th>%s</th><th>%s</th><th>%s</th><th>%s</th><th>%s</th></tr>' % (
            t('对手习惯'), t('对手'), t('局面'), t('样本'), t('主导'), t('置信')))
        zh = {'tech_delayed': '延迟拆投', 'tech_instant': '即时拆投', 'mash': '抢招',
              'block': '按住后退', 'block_late': '防晚', 'parry': '蓝防', 'impact': '迸发',
              'jump': '跳', 'reversal': '凹', 'multi': '多键'}
        sk = {'throw_mixup': '投择', 'close_pressure': '贴身压制', 'my_blocked': '我被防后'}
        for r in habits:
            h.append('<tr><td>%s</td><td>%s</td><td>%s</td><td>%s %.0f%%</td><td>%s</td></tr>' % (
                r.get('opp', '?'), t(sk.get(r.get('situation'), r.get('situation', ''))),
                r.get('n', 0), t(zh.get(r.get('dominant'), r.get('dominant', ''))),
                r.get('share', 0) * 100, t(r.get('confidence', ''))))
        h.append('</table>')
        try:
            import scout_lib
            opps = scout_lib.known_opps()
            if opps:
                links = ' ｜ '.join('<a href="/scout?opp=%s">%s</a>' % (
                    o, html_mod.escape(scout_lib._zh_name(o))) for o in opps)
                h.append('<p class="muted">%s %s</p>' % (t('赛前侦察（打前先看这个对手爱怎么动）：'), links))
        except Exception:
            pass
        h.append('</div>')
    # 社区连段库（小吞 · 内容只在本机缓存，署名回链齐全）
    try:
        import community_lib
        cdir = community_lib.CACHE_DIR
        caches = []
        if os.path.isdir(cdir):
            for f in sorted(os.listdir(cdir)):
                m = re.match(r'^(classic|modern)_([a-z][a-z_]*)\.json$', f)
                if m:
                    caches.append((m.group(2), m.group(1)))
        h.append('<div class="card"><h2>%s</h2>' % t('社区连段库（吞金兽小吞）'))
        h.append('<p class="muted">%s</p>' % t('这里的连段全部来自吞金兽全能训练MOD官网，作者是小吞和他的社区玩家，不是鱼眼做的。鱼眼只帮你取回来、一键装进训练房；每条带作者署名和来源链接，内容只缓存在你自己电脑上。'))
        h.append('<p class="muted"><a href="https://sf6cm.sctrip.asia/">%s</a> ｜ <a href="https://sf6cm.sctrip.asia/support-author">%s</a></p>' % (
            t('去吞金兽官网看看'), t('支持作者（赞助小吞）')))
        if caches:
            for ch, ct in caches:
                d = community_lib.load(ch, ct) or {}
                h.append('<p><b>%s</b>（%s）· %s · %s ｜ <a href="/community/refresh?char=%s&control=%s">%s</a> ｜ <a href="/community/list?char=%s&control=%s">%s</a></p>' % (
                    ch, ct, t('共 %d 条') % len(d.get('items') or []), d.get('fetched_at', ''),
                    ch, ct, t('更新库'), ch, ct, t('浏览 / 装进训练房')))
                if p:
                    it = None
                    if p.get('drill_combo_slug') and ch == (p.get('drill_char') or 'cammy'):
                        it = next((x for x in (d.get('items') or [])
                                   if x.get('slug') == p['drill_combo_slug']), None)
                    if it is None:
                        cs = community_lib.suggest(ch, p.get('kind'), ct, n=1)
                        it = cs[0] if cs else None
                    if it:
                        h.append('<p class="muted">%s %s ｜ <a href="/community/install?char=%s&control=%s&slug=%s">%s</a></p>' % (
                            t('配当前处方：'), html_mod.escape(lang.tr(community_lib.cite(it), warn=False)),
                            ch, ct, it['slug'], t('一键装进训练房')))
        else:
            h.append('<p class="muted">%s</p>' % t('还没有缓存。命令行跑：python community_lib.py --char 你的角色 --refresh（比如 cammy）'))
        h.append('</div>')
    except Exception as e:
        h.append('<div class="card"><h2>%s</h2><p class="muted">%s</p></div>' % (
            t('社区连段库（吞金兽小吞）'), html_mod.escape(str(e))))
    # 社区木人库（小吞 · 内容只在本机缓存，署名回链齐全）
    try:
        import dummy_lib
        h.append('<div class="card"><h2>%s</h2>' % t('社区木人库（吞金兽小吞）'))
        h.append('<p class="muted">%s</p>' % t('这里的木人配置全部来自吞金兽全能训练MOD官网，作者是小吞和他的社区玩家，不是鱼眼做的。鱼眼只帮你取回来、一键装进游戏；每条带作者署名和来源链接，内容只缓存在你自己电脑上。'))
        h.append('<p class="muted"><a href="https://sf6cm.sctrip.asia/">%s</a> ｜ <a href="https://sf6cm.sctrip.asia/support-author">%s</a></p>' % (
            t('去吞金兽官网看看'), t('支持作者（赞助小吞）')))
        dd = dummy_lib.load()
        if dd:
            h.append('<p>%s · %s ｜ <a href="/dummy/refresh">%s</a> ｜ <a href="/dummy/list">%s</a></p>' % (
                t('共 %d 条') % len(dd['items']), dd.get('fetched_at', ''),
                t('更新库'), t('浏览 / 装进木人库')))
            if p:
                it = None
                if p.get('drill_dummy_id'):
                    it = next((x for x in dd['items'] if x.get('id') == p['drill_dummy_id']), None)
                if it is None:
                    ds = dummy_lib.suggest(p.get('kind'), n=1)
                    it = ds[0] if ds else None
                if it:
                    h.append('<p class="muted">%s %s ｜ <a href="/dummy/install?id=%s">%s</a></p>' % (
                        t('配当前处方：'), html_mod.escape(lang.tr(dummy_lib.cite(it), warn=False)),
                        it['id'], t('一键装进木人库')))
            h.append('<p class="muted">%s</p>' % t('需要小吞MOD v1.2.1+（木人库模块）；旧版先去官网升级，鱼眼不代改你的MOD文件。'))
        else:
            h.append('<p class="muted">%s</p>' % t('还没有木人库缓存。命令行跑：python dummy_lib.py --refresh'))
        h.append('</div>')
    except Exception as e:
        h.append('<div class="card"><h2>%s</h2><p class="muted">%s</p></div>' % (
            t('社区木人库（吞金兽小吞）'), html_mod.escape(str(e))))
    # 数据贡献（默认关）
    import contrib_lib
    con_on = contrib_lib.enabled()
    pend = contrib_lib.pending()
    h.append('<div class="card"><h2>%s</h2>' % t('数据贡献（匿名汇总）'))
    h.append('<p class="muted">%s</p>' % t('只传汇总数字：角色、确反/防晚/差合统计、反应分布、局面×防守选项计数。不含玩家昵称、精确时间、原始录像。'))
    if con_on:
        h.append('<p>%s <a href="/contribute/off">%s</a></p>' % (
            t('状态：已开启——每场打完自动发送匿名汇总到收集服务'), t('关闭')))
        h.append('<p class="muted">%s</p>' % (
            t('已自动传 %d 份，排队待传 %d 份（断网会排队，恢复后自动补传）') % (contrib_lib.sent_count(), len(pend))))
        if pend:
            h.append('<p><a href="/contribute/retry">%s</a></p>' % t('立即补传排队文件'))
    else:
        h.append('<p>%s <a href="/contribute/ask">%s</a></p>' % (
            t('状态：已关闭——数据不出本机'), t('开启')))
    h.append('</div>')
    # 报告列表
    h.append('<div class="card"><h2>%s</h2>' % t('复盘报告'))
    if os.path.isdir(desk_dir()):
        reps = sorted([f for f in os.listdir(desk_dir())
                       if f.endswith('.md') and '明细' not in f and '_detail' not in f],
                      reverse=True)[:10]
        for f in reps:
            h.append('<p><a href="/report/%s">%s</a></p>' % (f, f))
    else:
        h.append('<p class="muted">%s</p>' % t('还没有报告'))
    h.append('</div>')
    h.append('<p class="muted">%s</p>' % t('训练/复盘工具 · 线上使用风险自负 · 数据不出本机'))
    h.append('</body></html>')
    return ''.join(h)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send_html(self, body, code=200):
        self.send_response(code)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.end_headers()
        self.wfile.write(body.encode('utf-8'))

    def community_page(self, title, lines):
        t = lang.t
        self._send_html('<html><head><meta charset="utf-8"></head><body style="font-family:Microsoft YaHei,sans-serif;max-width:680px;margin:40px auto">'
                        '<h2>%s</h2>%s<p><a href="/">%s</a></p></body></html>' % (
                            html_mod.escape(title),
                            ''.join('<p>%s</p>' % l for l in lines), t('返回面板')))

    def do_community(self):
        import community_lib
        from urllib.parse import urlsplit, parse_qs
        t = lang.t
        u = urlsplit(self.path)
        q = parse_qs(u.query)
        act = u.path.rsplit('/', 1)[1]
        char = (q.get('char') or [''])[0]
        control = (q.get('control') or ['classic'])[0]
        slug = (q.get('slug') or [''])[0]
        if not re.match(r'^[a-z][a-z_]*$', char) or control not in ('classic', 'modern'):
            self.community_page(t('参数不对'), [t('角色或操作类型不合法。')])
            return
        try:
            if act == 'refresh':
                d = community_lib.refresh(char, control)
                self.community_page(t('社区连段库已更新'), [
                    '%s / %s：%s' % (char, control, t('共 %d 条') % len(d['items'])),
                    t('内容只缓存在本机，每条保留作者署名与来源链接。')])
            elif act == 'list':
                d = community_lib.load(char, control)
                if not d:
                    self.community_page(t('没有缓存'), [
                        '<a href="/community/refresh?char=%s&control=%s">%s</a>' % (char, control, t('先点这里更新'))])
                    return
                rows = ['<table style="border-collapse:collapse;width:100%%"><tr><th>%s</th><th>%s</th><th>%s</th><th>%s</th><th>%s</th></tr>' % (
                    t('标题'), t('伤害'), t('作者'), t('下载量'), t('一键安装'))]
                for it in d['items']:
                    rows.append('<tr><td style="border:1px solid #eee;padding:6px">%s</td><td style="border:1px solid #eee;padding:6px">%s</td><td style="border:1px solid #eee;padding:6px">%s</td><td style="border:1px solid #eee;padding:6px">%s</td><td style="border:1px solid #eee;padding:6px"><a href="/community/install?char=%s&control=%s&slug=%s">%s</a></td></tr>' % (
                        html_mod.escape(str(it['title'])), it['damage'],
                        html_mod.escape(str(it['author'])), it['downloads'],
                        char, control, it['slug'], t('装进训练房')))
                rows.append('</table>')
                self.community_page('%s / %s（%s）' % (char, control, t('共 %d 条') % len(d['items'])), rows)
            elif act == 'install':
                r = community_lib.install(slug, char, control, STATE.get('game_dir'))
                if r['changed']:
                    self.community_page(t('已装进训练房'), [
                        '%s「%s」（%s %s）' % (t('已更新') if r.get('updated') else t('已安装'),
                                              html_mod.escape(str(r['title'])), t('作者'), html_mod.escape(str(r['author']))),
                        html_mod.escape(r['dest']),
                        '%s <a href="%s">%s</a>' % (t('来源：'), html_mod.escape(r['url']), t('吞金兽社区库（小吞和他的社区玩家）')),
                        t('进训练房 → 小吞连段试炼 → 自定义连段，选这条标题即可开练。'),
                        t('注意：旧版小吞MOD会忽略题目里的木人环境设置（拆投/起身等），连段本身照常可练。')])
                else:
                    self.community_page(t('已装过'), [t('训练房里已有这条，文件一致，没动它。'), html_mod.escape(r['dest'])])
            else:
                self.send_response(404)
                self.end_headers()
        except SystemExit as e:
            self.community_page(t('没做成'), [html_mod.escape(str(e))])
        except Exception as e:
            self.community_page(t('没做成'), [html_mod.escape(str(e))])

    def do_dummy(self):
        import dummy_lib
        from urllib.parse import urlsplit, parse_qs
        t = lang.t
        u = urlsplit(self.path)
        q = parse_qs(u.query)
        act = u.path.rsplit('/', 1)[1]
        cfg_id = (q.get('id') or [''])[0]
        try:
            if act == 'refresh':
                d = dummy_lib.refresh()
                self.community_page(t('木人库已更新'), [
                    t('共 %d 条') % len(d['items']),
                    t('内容只缓存在本机，每条保留作者署名与来源链接。')])
            elif act == 'list':
                d = dummy_lib.load()
                if not d:
                    self.community_page(t('没有缓存'), [
                        '<a href="/dummy/refresh">%s</a>' % t('先点这里更新')])
                    return
                rows = ['<table style="border-collapse:collapse;width:100%%"><tr><th>%s</th><th>%s</th><th>%s</th><th>%s</th><th>%s</th></tr>' % (
                    t('标题'), t('木人角色'), t('作者'), t('载入量'), t('一键安装'))]
                for it in d['items']:
                    rows.append('<tr><td style="border:1px solid #eee;padding:6px">%s</td><td style="border:1px solid #eee;padding:6px">%s</td><td style="border:1px solid #eee;padding:6px">%s</td><td style="border:1px solid #eee;padding:6px">%s</td><td style="border:1px solid #eee;padding:6px"><a href="/dummy/install?id=%s">%s</a></td></tr>' % (
                        html_mod.escape(str(it['title'])), html_mod.escape(str(it['character'])),
                        html_mod.escape(str(it['author'])), it['loads'],
                        it['id'], t('装进木人库')))
                rows.append('</table>')
                rows.append('<p class="muted">%s</p>' % t('兼容性以安装时文件实测为准；有效录像超过8段的配置会被拒装。'))
                rows.append('<p class="muted">%s</p>' % t('需要小吞MOD v1.2.1+（木人库模块）；旧版先去官网升级，鱼眼不代改你的MOD文件。'))
                self.community_page('%s（%s）' % (t('社区木人库（吞金兽小吞）'), t('共 %d 条') % len(d['items'])), rows)
            elif act == 'install':
                if not re.match(r'^[0-9a-f]{32}$', cfg_id):
                    self.community_page(t('参数不对'), [t('配置ID不合法。')])
                    return
                r = dummy_lib.install(cfg_id, STATE.get('game_dir'))
                if r['changed']:
                    self.community_page(t('已装进木人库'), [
                        '%s「%s」（%s %s · %s %s）' % (
                            t('已更新') if r.get('updated') else t('已安装'),
                            html_mod.escape(str(r['title'])), t('作者'), html_mod.escape(str(r['author'])),
                            t('木人角色'), html_mod.escape(str(r['fighter']))),
                        html_mod.escape(r['dest']),
                        '%s <a href="%s">%s</a>' % (t('来源：'), html_mod.escape(r['url']), t('吞金兽木人库（小吞和他的社区玩家）')),
                        t('进训练房选这个木人角色 → 暂停菜单 → 木人库 → 切换配置 → 刷新配置列表，对这条连续确认两次导入。'),
                        t('注意：导入会替换当前录像和反击设置，未保存的内容先保存或另存。')])
                else:
                    self.community_page(t('已装过'), [t('木人库里已有这条，文件一致，没动它。'), html_mod.escape(r['dest'])])
            else:
                self.send_response(404)
                self.end_headers()
        except SystemExit as e:
            self.community_page(t('没做成'), [html_mod.escape(str(e))])
        except Exception as e:
            self.community_page(t('没做成'), [html_mod.escape(str(e))])

    def do_scout(self):
        import scout_lib
        from urllib.parse import urlsplit, parse_qs
        t = lang.t
        u = urlsplit(self.path)
        opp = (parse_qs(u.query).get('opp') or [''])[0]
        try:
            if not opp:
                opps = scout_lib.known_opps()
                if not opps:
                    self.community_page(t('赛前侦察'), [t('还没有习惯数据。先喂回放，打完自动累积。')])
                    return
                links = ' ｜ '.join('<a href="/scout?opp=%s">%s</a>' % (
                    o, html_mod.escape(scout_lib._zh_name(o))) for o in opps)
                self.community_page(t('赛前侦察：选对手'), [
                    links, t('依据你喂过的回放累积，样本越多越准；置信度低的别全押。')])
                return
            s = scout_lib.sheet(opp)
            if not s:
                self.community_page(t('赛前侦察'), [t('还没有这个对手的数据——先喂他的回放。')])
                return
            md = lang.tr('\n'.join(scout_lib.render(opp)), warn=False)
            self.community_page('%s：%s' % (t('赛前侦察'), html_mod.escape(s['name'])), [
                '<pre style="white-space:pre-wrap;font-family:Microsoft YaHei,sans-serif">%s</pre>'
                % html_mod.escape(md)])
        except Exception as e:
            self.community_page(t('没做成'), [html_mod.escape(str(e))])

    def do_GET(self):
        if self.path == '/':
            body = dashboard_html().encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(body)
        elif self.path in ('/lang/zh', '/lang/en'):
            lang.set_lang(self.path.rsplit('/', 1)[1])
            self.send_response(302)
            self.send_header('Location', '/')
            self.end_headers()
        elif self.path == '/contribute/ask':
            t = lang.t
            body = ('<html><head><meta charset="utf-8"></head><body style="font-family:Microsoft YaHei,sans-serif;max-width:640px;margin:40px auto">'
                    '<h2>%s</h2><p>%s</p><ul><li>%s</li><li>%s</li><li>%s</li></ul>'
                    '<p>%s</p>'
                    '<p><a href="/contribute/on">%s</a> ｜ <a href="/">%s</a></p></body></html>' % (
                        t('开启数据贡献？'),
                        t('开启后，每场打完会自动发送一份匿名汇总到公开收集服务：'),
                        t('包含：角色、确反/防晚/差合等统计数字、反应分布、局面×防守选项计数'),
                        t('不含：玩家昵称、精确时间、原始录像'),
                        t('收集服务地址与客户端代码全部开源可查，服务端拒收白名单之外的任何字段。'),
                        t('本机 contrib 文件夹留底；断网会排队，恢复后自动补传。随时可关。'),
                        t('确认开启'), t('取消'))).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(body)
        elif self.path in ('/contribute/on', '/contribute/off'):
            import contrib_lib
            contrib_lib.set_enabled(self.path.endswith('/on'))
            self.send_response(302)
            self.send_header('Location', '/')
            self.end_headers()
        elif self.path == '/contribute/retry':
            import contrib_lib
            contrib_lib.retry_pending()
            self.send_response(302)
            self.send_header('Location', '/')
            self.end_headers()
        elif self.path == '/record':
            start_record()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'ok')
        elif self.path.startswith('/community/'):
            self.do_community()
        elif self.path.startswith('/dummy/'):
            self.do_dummy()
        elif self.path.startswith('/scout'):
            self.do_scout()
        elif self.path.startswith('/report/'):
            name = os.path.basename(self.path[len('/report/'):])
            p = os.path.join(desk_dir(), name)
            if os.path.exists(p):
                txt = io.open(p, encoding='utf-8').read()
                body = ('<html><head><meta charset="utf-8"></head><body><pre style="white-space:pre-wrap;font-family:Microsoft YaHei">%s</pre></body></html>'
                        % txt.replace('&', '&amp;').replace('<', '&lt;')).encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()
        else:
            self.send_response(404)
            self.end_headers()


def main():
    game = find_game()
    if not game:
        print(lang.t('没找到街霸6安装目录。装了 Steam 版应该能自动找到。'))
        input(lang.t('按回车退出'))
        return 1
    STATE['game_dir'] = game
    added = ensure_components(game)
    if added:
        print(lang.t('已自动补装：%s（你原有的文件一个没动）') % '、'.join(added))
    if not game_running():
        print(lang.t('正在启动游戏…'))
        launch_game()
    # 面板先起，桥后台连
    srv = HTTPServer(('127.0.0.1', PORT), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = 'http://127.0.0.1:%d' % PORT
    print(lang.t('复盘面板：%s') % url)
    webbrowser.open(url)

    def bridge_loop():
        auto_started = False
        for _ in range(120):
            if check_bridge(game):
                STATE['bridge_ok'] = True
                break
            time.sleep(2)
        while True:
            time.sleep(5)
            ok = check_bridge(game) if game_running() else False
            STATE['bridge_ok'] = ok
            if ok and not auto_started:
                auto_started = True
                if getattr(sys, 'frozen', False):
                    cmd = [sys.executable, '--auto-worker']
                else:
                    cmd = [sys.executable, os.path.abspath(__file__), '--auto-worker']
                subprocess.Popen(cmd, cwd=HERE)
                STATE['auto_on'] = True
                print(lang.t('自动监听已启动：开打即录，打完出报告'), flush=True)
    threading.Thread(target=bridge_loop, daemon=True).start()
    print(lang.t('保持本窗口开着。关掉即退出。'))
    last_rep = None
    try:
        while True:
            time.sleep(5)
            # 新报告自动弹出
            if os.path.isdir(desk_dir()):
                reps = [os.path.join(desk_dir(), f) for f in os.listdir(desk_dir())
                        if f.endswith('.md') and '明细' not in f and '_detail' not in f]
                if reps:
                    newest = max(reps, key=os.path.getmtime)
                    if last_rep is None:
                        last_rep = newest
                    elif newest != last_rep:
                        last_rep = newest
                        webbrowser.open(url + '/report/' + os.path.basename(newest))
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == '__main__':
    if '--auto-worker' in sys.argv:
        # 自动监听：开打即录，打完出报告，循环
        sys.path.insert(0, HERE)
        import yuyan
        import _build_report
        n = 0
        while True:
            out = os.path.join(CAP, 'auto_%s.jsonl' % time.strftime('%H%M%S'))
            try:
                rc = yuyan.cmd_record(['--out', out, '--smart'])
                if rc == 0:
                    n += 1
                    os.makedirs(desk_dir(), exist_ok=True)
                    rep = os.path.join(desk_dir(), ('FishEye_Report_%s.md' if lang.get_lang() == 'en' else '自动报告_%s.md') % time.strftime('%m%d_%H%M'))
                    _build_report.build(out, rep)
                    try:
                        import md2word
                        md2word.convert(rep)
                    except Exception as e:
                        print('Word 版转换失败（md 报告不受影响）：%s' % e, flush=True)
                    maybe_contribute()
                    print('第 %d 场报告完成：%s' % (n, rep), flush=True)
            except Exception as e:
                print('自动录制异常：%s' % e, flush=True)
            time.sleep(3)
    if '--record-worker' in sys.argv:
        # 打包后的录制子进程：逻辑模块从 exe 旁的外置 .py 加载
        sys.path.insert(0, HERE)
        import yuyan
        args = [a for a in sys.argv[1:] if a != '--record-worker']
        out = args[args.index('--out') + 1] if '--out' in args else None
        rc = yuyan.cmd_record([a for a in args if a != '--report'])
        if rc == 0 and out and '--report' in args:
            import _build_report
            rep = os.path.join(desk_dir(), ('FishEye_Report_%s.md' if lang.get_lang() == 'en' else '自动报告_%s.md') % time.strftime('%m%d_%H%M'))
            os.makedirs(desk_dir(), exist_ok=True)
            _build_report.build(out, rep)
            try:
                import md2word
                md2word.convert(rep)
            except Exception as e:
                print('Word 版转换失败（md 报告不受影响）：%s' % e, flush=True)
            maybe_contribute()
        sys.exit(rc)
    if '--md2word' in sys.argv:
        sys.path.insert(0, HERE)
        import md2word
        paths = [a for a in sys.argv[1:] if a != '--md2word']
        if not paths:
            print('用法：sf6tool.exe --md2word 报告.md（可多个，也可给文件夹）')
            sys.exit(1)
        sys.exit(md2word.main(paths))
    sys.exit(main())