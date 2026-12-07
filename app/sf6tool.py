# -*- coding: utf-8 -*-
"""鱼眼 · 街霸6复盘 · 主程序（单文件壳）

双击运行：自动检测游戏 → 缺零件自动补（只加不改）→ 开游戏 → 本地网页看复盘。
用户全程只看到一个窗口。数据不出本机。
"""
import io
import json
import os
import subprocess
import sys
import threading
import time
import webbrowser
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


DESK = os.path.join(get_desktop(), '回放分析报告')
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


def dashboard_html():
    pres = jload('prescriptions.jsonl')
    kpis = jload('kpi.jsonl')
    habits = jload('habits.jsonl')
    p = pres[-1] if pres else None
    h = []
    h.append('<html><head><meta charset="utf-8"><title>鱼眼 · 街霸6复盘</title>')
    h.append('<style>body{font-family:"Microsoft YaHei",sans-serif;max-width:860px;margin:24px auto;padding:0 16px;color:#222}'
             '.card{border:1px solid #ddd;border-radius:8px;padding:16px;margin:12px 0}'
             'h1{font-size:22px}h2{font-size:16px;margin:0 0 8px}'
             'table{border-collapse:collapse;width:100%}td,th{border:1px solid #eee;padding:6px 8px;font-size:13px;text-align:left}'
             '.ok{color:#0a7d32}.bad{color:#c0392b}.muted{color:#888;font-size:12px}'
             'button{padding:8px 18px;font-size:14px;border-radius:6px;border:1px solid #888;background:#f5f5f5;cursor:pointer}'
             '</style></head><body>')
    h.append('<h1>鱼眼 · 街霸6复盘</h1>')
    status = '游戏运行中' if game_running() else '游戏未启动'
    bridge = '采集桥已连接' if STATE['bridge_ok'] else '采集桥未连接（开游戏后自动连）'
    h.append('<p class="muted">%s ｜ %s ｜ 数据只在本机</p>' % (status, bridge))
    auto = '自动监听中：开打即录，打完自动出报告' if STATE.get('auto_on') else '等游戏进训练房/对局后自动开始监听'
    h.append('<div class="card"><h2>%s</h2><p class="muted">不用点任何按钮。正常打或播回放就行，打完报告自动弹出来。</p></div>' % auto)
    # 处方卡
    h.append('<div class="card"><h2>最近一条处方</h2>')
    if p:
        h.append('<p><b>现象：</b>%s</p>' % p.get('phenomenon', ''))
        h.append('<p><b>练法：</b>%s</p>' % p.get('drill', ''))
        h.append('<p><b>验收：</b>%s</p>' % p.get('accept_text', ''))
        h.append('<p class="muted">%s ｜ 对手 %s</p>' % (p.get('time', ''), p.get('opp', '?')))
    else:
        h.append('<p class="muted">还没有处方，录一场就有了</p>')
    h.append('</div>')
    # KPI
    h.append('<div class="card"><h2>进步曲线（最近 8 场）</h2>')
    if kpis:
        h.append('<table><tr><th>时间</th><th>对手</th><th>交手</th><th>确反</th><th>防晚率</th><th>漏差合</th></tr>')
        for r in kpis[-8:]:
            lb = r.get('late_block_rate')
            h.append('<tr><td>%s</td><td>%s</td><td>%s</td><td>%s/%s</td><td>%s</td><td>%s</td></tr>' % (
                r.get('time', '')[5:], r.get('opp', '?'), r.get('contacts', '?'),
                r.get('punished', 0), r.get('punishable', 0),
                ('%d%%' % (lb * 100)) if lb is not None else '—',
                r.get('missed_whiffs', '—')))
        h.append('</table>')
    else:
        h.append('<p class="muted">还没有对局数据</p>')
    h.append('</div>')
    # 习惯
    if habits:
        h.append('<div class="card"><h2>对手习惯</h2><table><tr><th>对手</th><th>局面</th><th>样本</th><th>主导</th><th>置信</th></tr>')
        zh = {'tech_delayed': '延迟拆投', 'tech_instant': '即时拆投', 'mash': '抢招',
              'block': '按住后退', 'block_late': '防晚', 'parry': '蓝防', 'impact': '迸发',
              'jump': '跳', 'reversal': '凹', 'multi': '多键'}
        sk = {'throw_mixup': '投择', 'close_pressure': '贴身压制', 'my_blocked': '我被防后'}
        for r in habits:
            h.append('<tr><td>%s</td><td>%s</td><td>%s</td><td>%s %.0f%%</td><td>%s</td></tr>' % (
                r.get('opp', '?'), sk.get(r.get('situation'), r.get('situation', '')),
                r.get('n', 0), zh.get(r.get('dominant'), r.get('dominant', '')),
                r.get('share', 0) * 100, r.get('confidence', '')))
        h.append('</table></div>')
    # 报告列表
    h.append('<div class="card"><h2>复盘报告</h2>')
    if os.path.isdir(DESK):
        reps = sorted([f for f in os.listdir(DESK) if f.endswith('.md') and '明细' not in f],
                      reverse=True)[:10]
        for f in reps:
            h.append('<p><a href="/report/%s">%s</a></p>' % (f, f))
    else:
        h.append('<p class="muted">还没有报告</p>')
    h.append('</div>')
    h.append('<p class="muted">训练/复盘工具 · 线上使用风险自负 · 数据不出本机</p>')
    h.append('</body></html>')
    return ''.join(h)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == '/':
            body = dashboard_html().encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(body)
        elif self.path == '/record':
            start_record()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'ok')
        elif self.path.startswith('/report/'):
            name = os.path.basename(self.path[len('/report/'):])
            p = os.path.join(DESK, name)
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
        print('没找到街霸6安装目录。装了 Steam 版应该能自动找到。')
        input('按回车退出')
        return 1
    STATE['game_dir'] = game
    added = ensure_components(game)
    if added:
        print('已自动补装：%s（你原有的文件一个没动）' % '、'.join(added))
    if not game_running():
        print('正在启动游戏…')
        launch_game()
    # 面板先起，桥后台连
    srv = HTTPServer(('127.0.0.1', PORT), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = 'http://127.0.0.1:%d' % PORT
    print('复盘面板：%s' % url)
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
                print('自动监听已启动：开打即录，打完出报告', flush=True)
    threading.Thread(target=bridge_loop, daemon=True).start()
    print('保持本窗口开着。关掉即退出。')
    last_rep = None
    try:
        while True:
            time.sleep(5)
            # 新报告自动弹出
            if os.path.isdir(DESK):
                reps = [os.path.join(DESK, f) for f in os.listdir(DESK)
                        if f.endswith('.md') and '明细' not in f]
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
                    os.makedirs(DESK, exist_ok=True)
                    rep = os.path.join(DESK, '自动报告_%s.md' % time.strftime('%m%d_%H%M'))
                    _build_report.build(out, rep)
                    try:
                        import md2word
                        md2word.convert(rep)
                    except Exception as e:
                        print('Word 版转换失败（md 报告不受影响）：%s' % e, flush=True)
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
            rep = os.path.join(DESK, '自动报告_%s.md' % time.strftime('%m%d_%H%M'))
            os.makedirs(DESK, exist_ok=True)
            _build_report.build(out, rep)
            try:
                import md2word
                md2word.convert(rep)
            except Exception as e:
                print('Word 版转换失败（md 报告不受影响）：%s' % e, flush=True)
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