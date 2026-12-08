# -*- coding: utf-8 -*-
"""补齐第三方压起身引擎，让克隆下来的仓库能跑 `okizeme_lib`。

## 为什么需要它

`okizeme_lib.py` 运行时依赖三块：

| 部件 | 路径 | 是否入库 |
|---|---|---|
| 调用包装（本仓库自写） | `thirdparty_okizeme/okizeme_run.js` | ✅ 入库 |
| 帧数据（34 表 / 1972 行） | `data/okizeme_thirdparty.json` | ✅ 入库 |
| **引擎本体（第三方）** | `thirdparty_okizeme/okizeme_engine.js` | ❌ 不入库 |

引擎本体是第三方计算器（OKIZEME LAB 线上版）的 VBA→JS 移植，**版权内容不进公开仓库**，
所以克隆后 `okizeme_lib` 会因为缺引擎而不可用。本脚本负责检查并补齐它。

## 用法

    python setup_okizeme.py                 # 只检查，报告缺什么（不改任何文件）
    python setup_okizeme.py --from <路径>    # 从本地文件补齐引擎（自动解转义 + 校验）
    python setup_okizeme.py --fetch          # 从线上版页面重新抠（需联网，opt-in）
    python setup_okizeme.py --smoke          # 补齐后额外跑一次端到端冒烟

## 校验口径（不通过就不算装好）

1. `node --check` 语法通过；
2. `require()` 能拿到 `calculate` / `prepare` 等导出；
3. `--smoke` 时再跑一次 `okizeme_lib.calculate(..., h_source='实测')`。

**冒烟用的 H 只是「管道通不通」的探针，不是实测值**，脚本输出里会标明，
不要拿它的结果当压起身结论——真跑时 H 必须来自采集实测（见 `okizeme_lib._check_h`）。

## 引擎出处

线上版：https://jieba6-cloudbase-d8gnx9u7d109c647c.webapps.tcloudbase.com/
抠取与解转义规则见 `_extract_okizeme.py`；修复前的转义版备份在
`thirdparty_okizeme/okizeme_engine.js.escaped.bak`（同样不入库）。
"""

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_DIR = os.path.join(_HERE, 'thirdparty_okizeme')
_ENGINE = os.path.join(_DIR, 'okizeme_engine.js')
_RUNNER = os.path.join(_DIR, 'okizeme_run.js')
_DATA = os.path.join(_HERE, 'data', 'okizeme_thirdparty.json')

SOURCE_URL = ('https://jieba6-cloudbase-d8gnx9u7d109c647c'
              '.webapps.tcloudbase.com/')

# 与 _extract_okizeme.py 同一套解转义规则：只还原「反斜杠 + 可转义字符」。
# 验证过：用它处理 .escaped.bak 能逐字符复现可用的正本（13804 字符）。
_UNESCAPE = re.compile(r'\\([\\`*_{}\[\]()#+\-.!>~|"\'])')

_OK = '  ✅'
_BAD = '  ❌'
_WARN = '  ⚠'


def _unescape(text):
    return _UNESCAPE.sub(lambda m: m.group(1), text)


def _looks_escaped(text):
    """转义版特征：出现 markdown 转义序列（正本里不会有 `\\*` 这种）。"""
    return bool(re.search(r'\\[\*`_{}\[\]()#+\-.!>~|]', text))


def _check_node():
    try:
        p = subprocess.run(['node', '--version'], capture_output=True,
                           text=True, encoding='utf-8', timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        return False, 'node 不可用（%s）' % e
    if p.returncode != 0:
        return False, 'node --version 失败：%s' % (p.stderr.strip() or p.stdout.strip())
    return True, p.stdout.strip()


def _node_check(path):
    """语法检查。返回 (ok, 信息)。"""
    try:
        p = subprocess.run(['node', '--check', path], capture_output=True,
                           text=True, encoding='utf-8', timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        return False, '无法执行 node --check（%s）' % e
    if p.returncode != 0:
        return False, (p.stderr.strip() or p.stdout.strip())[:400]
    return True, '语法通过'


def _node_exports(path):
    """require 引擎，确认导出齐全。"""
    code = ("const E=require(process.argv[1]);"
            "const need=['calculate','prepare','validate','tryAttack'];"
            "const miss=need.filter(k=>typeof E[k]!=='function');"
            "console.log(JSON.stringify({miss:miss,"
            "n:Object.keys(E).length}));")
    try:
        p = subprocess.run(['node', '-e', code, path], capture_output=True,
                           text=True, encoding='utf-8', timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        return False, '无法 require（%s）' % e
    if p.returncode != 0:
        return False, (p.stderr.strip() or p.stdout.strip())[:400]
    try:
        info = json.loads(p.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return False, 'require 输出无法解析：%r' % p.stdout[:200]
    if info.get('miss'):
        return False, '缺少导出：%s' % '、'.join(info['miss'])
    return True, '导出 %d 项，calculate/prepare/validate/tryAttack 齐全' % info['n']


def _engine_ok():
    """引擎是否已就位且可用。返回 (ok, 信息)。"""
    if not os.path.exists(_ENGINE):
        return False, '文件不存在'
    ok, msg = _node_check(_ENGINE)
    if not ok:
        return False, '语法不过：%s' % msg
    return _node_exports(_ENGINE)


def _data_ok():
    if not os.path.exists(_DATA):
        return False, '文件不存在（应在仓库里，检查是否被误删）'
    try:
        with io.open(_DATA, encoding='utf-8') as f:
            d = json.load(f)
    except (OSError, ValueError) as e:
        return False, '读取失败：%s' % e
    n = sum(len(v.get('moves') or []) for v in d.values())
    return True, '%d 个角色键 / %d 行招式' % (len(d), n)


def _install(text, label):
    """写入引擎并校验。校验不过就回滚，不留坏文件。"""
    os.makedirs(_DIR, exist_ok=True)
    backup = None
    if os.path.exists(_ENGINE):
        backup = _ENGINE + '.replaced.bak'
        shutil.copy2(_ENGINE, backup)
    try:
        with io.open(_ENGINE, 'w', encoding='utf-8', newline='') as f:
            f.write(text)
        ok, msg = _engine_ok()
        if not ok:
            raise RuntimeError(msg)
    except Exception:
        if backup:
            shutil.move(backup, _ENGINE)
        else:
            if os.path.exists(_ENGINE):
                os.remove(_ENGINE)
        raise
    if backup and os.path.exists(backup):
        os.remove(backup)
    return '%s → 已安装并通过校验（%s）' % (label, msg)


def _from_path(path):
    if not os.path.exists(path):
        raise SystemExit('源文件不存在：%s' % path)
    with io.open(path, encoding='utf-8') as f:
        raw = f.read()
    label = os.path.basename(path)
    if _looks_escaped(raw):
        print('  源文件是转义版，先按 _extract_okizeme 的规则还原')
        raw = _unescape(raw)
        label += '（已解转义）'
    return _install(raw, label)


def _fetch():
    """从线上版页面重新抠引擎。best-effort：抠完必须过校验，不过就不装。

    页面结构（2026-12-09 实测）：
      <script id="database" type="application/json">  帧数据 JSON
      <script id="engine-source" type="text/plain">  引擎源码（可直接取用）
    早期版本数据与引擎挤在同一行、引擎是 JSON 之后的尾部，且经过 markdown 转义；
    现版本已拆成独立块，所以优先按 id 取，取不到再退回「JSON 之后的尾部」老办法。

    已验证：线上引擎与本地可用版**去 BOM/空白后逐字符一致**，可放心安装。
    """
    try:
        from urllib.request import Request, urlopen
    except ImportError:
        raise SystemExit('当前 Python 无 urllib，无法 --fetch')
    print('  GET %s' % SOURCE_URL)
    req = Request(SOURCE_URL, headers={'User-Agent': 'Mozilla/5.0'})
    try:
        with urlopen(req, timeout=60) as r:
            body = r.read().decode('utf-8', 'replace')
    except Exception as e:
        raise SystemExit('抓取失败：%s\n可改用 --from <本地文件>' % e)

    # 路线一（优先）：独立引擎块。
    m = re.search(r'<script[^>]*\bid="engine-source"[^>]*>(.*?)</script>',
                  body, re.S)
    if m:
        engine = m.group(1).strip()
        if 'module.exports' in engine and 'calculate' in engine:
            return _install(engine, '线上版 <script id="engine-source">')
        print('  ⚠ engine-source 块内容不像引擎，退回老办法')

    # 路线二（兼容旧结构）：数据 JSON 之后的尾部就是引擎。
    hit = [ln for ln in body.splitlines() if '{"隆_classic"' in ln]
    if not hit:
        raise SystemExit('页面里既没有 engine-source 块，也没有数据起点 {"隆_classic"}，\n'
                         '页面结构可能已变。改用 --from <本地文件> 补齐。')
    big = _unescape(hit[0])
    i = big.find('{"隆_classic"')
    depth = j = 0
    instr = esc = False
    while j < len(big):
        c = big[j]
        if esc:
            esc = False
        elif c == '\\':
            esc = True
        elif c == '"':
            instr = not instr
        elif not instr:
            if c == '{':
                depth += 1
            elif c == '}':
                depth -= 1
                if depth == 0:
                    break
        j += 1
    engine = big[j + 1:]
    if 'calculate' not in engine or 'module.exports' not in engine:
        raise SystemExit('抠出来的尾部不像引擎（缺 calculate / module.exports），'
                         '页面结构可能已变。改用 --from <本地文件>。')
    return _install(engine, '线上版页面（JSON 尾部）')


def _smoke():
    """端到端冒烟：跑一次真实调用。

    **H 是探针值，不是实测**——只验证管道通不通，结果不可当压起身结论。
    """
    sys.path.insert(0, _HERE)
    try:
        import okizeme_lib as K
    except Exception as e:
        return False, '导入 okizeme_lib 失败：%s' % e
    probe_h = 26  # 探针值，非实测；与采集无关
    try:
        rows = K.calculate('嘉米', 'classic', probe_h, h_source='实测')
    except Exception as e:
        return False, '调用失败：%s' % e
    return True, ('管道通：嘉米 classic H=%d（**探针值，非实测**）→ %d 条套路'
                  % (probe_h, len(rows)))


def main():
    ap = argparse.ArgumentParser(
        description='补齐第三方压起身引擎（okizeme_engine.js 不入库）')
    ap.add_argument('--from', dest='src', metavar='路径',
                    help='从本地文件安装引擎（转义版会自动还原）')
    ap.add_argument('--fetch', action='store_true',
                    help='从线上版页面重新抠取（需联网，opt-in）')
    ap.add_argument('--smoke', action='store_true',
                    help='装好后跑一次端到端冒烟')
    ap.add_argument('--force', action='store_true',
                    help='引擎已可用时也强制重装（默认跳过，避免覆盖可用引擎）')
    a = ap.parse_args()

    print('压起身引擎环境检查')
    print('=' * 56)

    ok_node, node_msg = _check_node()
    print('%s node：%s' % (_OK if ok_node else _BAD, node_msg))

    runner_ok = os.path.exists(_RUNNER)
    print('%s 调用包装：%s' % (_OK if runner_ok else _BAD,
                             _RUNNER if runner_ok else '缺失（应在仓库里）'))

    data_ok, data_msg = _data_ok()
    print('%s 帧数据：%s' % (_OK if data_ok else _BAD, data_msg))

    eng_ok, eng_msg = _engine_ok()
    print('%s 引擎本体：%s' % (_OK if eng_ok else _BAD, eng_msg))

    installed = False
    if a.src or a.fetch:
        if eng_ok and not a.force:
            print('%s 引擎已可用，跳过安装（要强制重装请加 --force）' % _WARN)
        else:
            print('-' * 56)
            print('开始补齐引擎：')
            try:
                if a.src:
                    print('  ' + _from_path(a.src))
                else:
                    print('  ' + _fetch())
                installed = True
                eng_ok, eng_msg = _engine_ok()
            except SystemExit:
                raise
            except Exception as e:
                print('%s 安装失败，已回滚：%s' % (_BAD, e))
                eng_ok = False

    if not (ok_node and runner_ok and data_ok and eng_ok):
        print('=' * 56)
        if not eng_ok and not (a.src or a.fetch):
            print('引擎本体缺失，okizeme_lib 不可用。补齐方式（任选其一）：')
            print('  1. 本地有引擎文件：')
            print('       python setup_okizeme.py --from <路径>')
            print('     常见位置：thirdparty_okizeme/okizeme_engine.js.escaped.bak')
            print('               或 _extract_okizeme.py 里写过的抽取输出目录')
            print('  2. 联网重新抠（页面结构变了会拒绝安装）：')
            print('       python setup_okizeme.py --fetch')
            print('  3. 从有引擎的同事/机器上拷一份过来。')
            print('引擎出处：%s' % SOURCE_URL)
        else:
            print('环境未就绪，见上面标 ❌ 的项。')
        return 1

    print('=' * 56)
    print('环境就绪，okizeme_lib 可用。')
    if a.smoke or installed:
        s_ok, s_msg = _smoke()
        print('%s 冒烟：%s' % (_OK if s_ok else _BAD, s_msg))
        if not s_ok:
            return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
