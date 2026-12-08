# -*- coding: utf-8 -*-
"""从 OKIZEME LAB 离线版页面源里抠出内嵌帧数据 JSON → data/okizeme_thirdparty.json，
并把算法脚本部分另存出来供深读。一次性工具。"""
import io
import json
import re

SRC = (r'C:\Users\ayo\.qoder-cn\tmp\C--Users-ayo-Documents-Qoder-2026-12-08-eddb67cd'
       r'\tool-outputs\session-eddb67cd-a4c1-4f92-8a21-52b0b346a7f2'
       r'\webfetch-3e31f3c3-e0fc-433f-b918-fbef0ee4c78c.md')

src = io.open(SRC, encoding='utf-8').read()
big = src.splitlines()[192]
# markdown 转义还原：只处理反斜杠+可转义字符（\\d→\d、\*→*、\`→`、\${→${ 等）
PAT = re.compile(r'\\([\\`*_{}\[\]()#+\-.!>~|"\'])')
un = PAT.sub(lambda m: m.group(1), big)
i = un.find('{"隆_classic"')
assert i >= 0, 'data start not found'
depth = j = 0
instr = esc = False
while j < len(un):
    c = un[j]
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
blob = un[i:j + 1]
data = json.loads(blob)
io.open('data/okizeme_thirdparty.json', 'w', encoding='utf-8').write(
    json.dumps(data, ensure_ascii=False, indent=1))

out = io.open(r'C:\Users\ayo\Documents\Qoder\2026-12-08\eddb67cd\input_check.txt',
              'w', encoding='utf-8')
out.write('chars=%d\n%r\n' % (len(data), list(data.keys())))
# 算法脚本：数据 JSON 之后的内容
tail = un[j + 1:j + 4000]
io.open(r'C:\Users\ayo\Documents\Qoder\2026-12-08\eddb67cd\okizeme_js_sample.txt',
        'w', encoding='utf-8').write(tail)
out.write('JS tail 头 200 字: %r\n' % tail[:200])
n = sum(len(v.get('moves') or []) for v in data.values())
out.write('总招式行 %d\n' % n)
out.close()
# 引擎代码全文另存供深读
io.open(r'C:\Users\ayo\Documents\Qoder\2026-12-08\eddb67cd\okizeme_engine.js',
        'w', encoding='utf-8').write(un[j + 1:])
print('done')
