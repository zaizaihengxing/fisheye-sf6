# -*- coding: utf-8 -*-
"""语言层：中文是源语言，英文靠 locale/en.json 对照表翻译。

分析代码不感知语言；报告/面板渲染完成后经此层转英文。
翻译全部集中在 locale/en.json，社区改那一个文件即可。
"""
import io
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
_SETTINGS = os.path.join(HERE, 'data', 'settings.json')
_TABLE = os.path.join(HERE, 'locale', 'en.json')
_cache = None


def get_lang():
    try:
        v = json.load(io.open(_SETTINGS, encoding='utf-8')).get('lang')
        if v in ('zh', 'en'):
            return v
    except Exception:
        pass
    # 未设置过：按系统界面语言定（中文系统→中文，其他→英文）
    try:
        import ctypes
        return 'zh' if (ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0xFF) == 0x04 else 'en'
    except Exception:
        return 'zh'


def set_lang(v):
    d = {}
    try:
        d = json.load(io.open(_SETTINGS, encoding='utf-8'))
    except Exception:
        pass
    d['lang'] = v
    os.makedirs(os.path.dirname(_SETTINGS), exist_ok=True)
    io.open(_SETTINGS, 'w', encoding='utf-8').write(json.dumps(d, ensure_ascii=False, indent=1))


def _table():
    global _cache
    if _cache is None:
        _cache = json.load(io.open(_TABLE, encoding='utf-8'))
    return _cache


def t(zh):
    """面板等固定文案：整句查表，查不到原样返回。"""
    if get_lang() != 'en':
        return zh
    tb = _table()
    return tb.get('phrases', {}).get(zh) or tb.get('terms', {}).get(zh) or zh


def tr(txt, warn=True):
    """翻译已渲染的报告文本：模板正则 → 整句 → 术语（最长优先）。"""
    if get_lang() != 'en':
        return txt
    # `97.8秒` 这类时间戳是展示数据，单位转 s；其余反引号内容不动
    txt = re.sub(r'`(\d+(?:\.\d+)?)\s*秒`', r'`\1s`', txt)
    # 反引号内是文件名/命令等数据，不翻译
    spans = []
    def _stash(m):
        spans.append(m.group(0)[1:-1])
        return '`\x00%d\x00`' % (len(spans) - 1)
    txt = re.sub(r'`[^`\n]*`', _stash, txt)
    tb = _table()
    for p in tb.get('patterns', []):
        txt = re.sub(p['re'], p['en'], txt)
    # 『…』里是第三方内容标题（连段/木人/路线名），属专有内容，整段保护不被术语污染
    titles = []
    def _stash_title(m):
        titles.append(m.group(0))
        return '\x01%d\x01' % (len(titles) - 1)
    txt = re.sub(r'『[^』\n]*』', _stash_title, txt)
    ph = tb.get('phrases', {})
    for zh in sorted(ph, key=len, reverse=True):
        txt = txt.replace(zh, ph[zh])
    tm = tb.get('terms', {})
    for zh in sorted(tm, key=len, reverse=True):
        txt = txt.replace(zh, tm[zh])
    txt = re.sub(r'\x01(\d+)\x01', lambda m: titles[int(m.group(1))], txt)
    res = len(re.findall(r'[\u4e00-\u9fff]', txt))
    txt = re.sub(r'\x00(\d+)\x00', lambda m: spans[int(m.group(1))], txt)
    if res and warn:
        # 警告不能因控制台编码（GBK 等）把报告搞崩
        try:
            print('⚠ 英文版残留 %d 个未翻译中文字（在 locale/en.json 补翻；玩家昵称属正常残留）' % res, flush=True)
        except UnicodeEncodeError:
            print('[warn] %d untranslated Chinese chars remain; add them to locale/en.json' % res, flush=True)
    return txt