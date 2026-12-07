# -*- coding: utf-8 -*-
"""MD 转 Word：纯标准库，不需要装任何东西。
用法：
  python md2word.py 报告.md              → 同目录生成 报告.docx
  python md2word.py 报告.md 输出.docx
  python md2word.py 文件夹               → 转换文件夹里全部 .md
打包版：sf6tool.exe --md2word 报告.md
支持：标题(#) 表格(|) 列表(-/1.) 加粗(**) 分隔线(---) 引用(>)
"""
import os
import re
import sys
import zipfile


def _esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def _runs(text):
    # **加粗** 切段，`代码` 去反引号
    text = text.replace('`', '')
    out = []
    for i, seg in enumerate(re.split(r'\*\*(.+?)\*\*', text)):
        if not seg:
            continue
        bold = i % 2 == 1
        rpr = '<w:rPr><w:b/></w:rPr>' if bold else ''
        out.append('<w:r>%s<w:t xml:space="preserve">%s</w:t></w:r>' % (rpr, _esc(seg)))
    return ''.join(out) or '<w:r><w:t xml:space="preserve"></w:t></w:r>'


def _para(text, style=None, indent=False):
    ppr = ''
    if style:
        ppr += '<w:pStyle w:val="%s"/>' % style
    if indent:
        ppr += '<w:ind w:left="420"/>'
    return '<w:p><w:pPr>%s</w:pPr>%s</w:p>' % (ppr, _runs(text))


def _table(rows):
    ncol = max(len(r) for r in rows)
    grid = ''.join('<w:gridCol w:w="%d"/>' % (9000 // ncol) for _ in range(ncol))
    xml = ['<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/>'
           '<w:tblBorders>' + ''.join(
               '<w:%s w:val="single" w:sz="4" w:color="999999"/>' % b
               for b in ('top', 'left', 'bottom', 'right', 'insideH', 'insideV')) +
           '</w:tblBorders></w:tblPr><w:tblGrid>%s</w:tblGrid>' % grid]
    for ri, row in enumerate(rows):
        xml.append('<w:tr>')
        for ci in range(ncol):
            cell = row[ci] if ci < len(row) else ''
            shade = '<w:shd w:val="clear" w:fill="EEEEEE"/>' if ri == 0 else ''
            content = _runs(('**%s**' % cell) if ri == 0 and cell and '**' not in cell else cell)
            xml.append('<w:tc><w:tcPr>%s</w:tcPr><w:p>%s</w:p></w:tc>' % (shade, content))
        xml.append('</w:tr>')
    xml.append('</w:tbl>')
    return ''.join(xml)


def _split_row(line):
    return [c.strip() for c in line.strip().strip('|').split('|')]


def md_to_body(md):
    body = []
    lines = md.splitlines()
    i = 0
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if not s:
            i += 1
            continue
        if s.startswith('|') and i + 1 < len(lines) and re.match(r'^\s*\|[\s:|-]+\|\s*$', lines[i + 1]):
            rows = [_split_row(s)]
            i += 2
            while i < len(lines) and lines[i].strip().startswith('|'):
                rows.append(_split_row(lines[i]))
                i += 1
            body.append(_table(rows))
            continue
        m = re.match(r'^(#{1,4})\s+(.*)$', s)
        if m:
            body.append(_para(m.group(2), 'Heading%d' % len(m.group(1))))
        elif re.match(r'^(-{3,}|\*{3,})$', s):
            body.append('<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" w:color="CCCCCC"/></w:pBdr></w:pPr></w:p>')
        elif s.startswith('> '):
            body.append(_para(s[2:], indent=True))
        elif re.match(r'^[-*]\s+', s):
            body.append(_para('• ' + re.sub(r'^[-*]\s+', '', s), indent=True))
        elif re.match(r'^\d+[.、]\s*', s):
            body.append(_para(s, indent=True))
        else:
            body.append(_para(s))
        i += 1
    return ''.join(body)


_STYLES = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:docDefaults><w:rPrDefault><w:rPr>
<w:rFonts w:ascii="Calibri" w:eastAsia="微软雅黑" w:hAnsi="Calibri"/>
<w:sz w:val="21"/><w:szCs w:val="21"/></w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
''' + ''.join(
    '<w:style w:type="paragraph" w:styleId="Heading%d"><w:name w:val="heading %d"/>'
    '<w:basedOn w:val="Normal"/><w:pPr><w:keepNext/><w:spacing w:before="240" w:after="120"/>'
    '<w:outlineLvl w:val="%d"/></w:pPr><w:rPr><w:b/><w:sz w:val="%d"/></w:rPr></w:style>'
    % (n, n, n - 1, sz) for n, sz in ((1, 36), (2, 30), (3, 26), (4, 23))) + '</w:styles>'

_CONTENT_TYPES = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
</Types>'''

_RELS = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>'''

_DOC_RELS = '''<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>'''


def convert(md_path, docx_path=None):
    with open(md_path, 'r', encoding='utf-8-sig') as f:
        md = f.read()
    if docx_path is None:
        docx_path = os.path.splitext(md_path)[0] + '.docx'
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           '<w:body>%s<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
           '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134"/></w:sectPr>'
           '</w:body></w:document>') % md_to_body(md)
    with zipfile.ZipFile(docx_path, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', _CONTENT_TYPES)
        z.writestr('_rels/.rels', _RELS)
        z.writestr('word/document.xml', doc)
        z.writestr('word/styles.xml', _STYLES)
        z.writestr('word/_rels/document.xml.rels', _DOC_RELS)
    return docx_path


def main(argv):
    if not argv:
        print(__doc__)
        return 1
    targets = []
    out = None
    args = list(argv)
    if len(args) == 2 and args[1].lower().endswith('.docx') and os.path.isfile(args[0]):
        out = args[1]
        args = args[:1]
    for a in args:
        if os.path.isdir(a):
            targets += [os.path.join(a, f) for f in sorted(os.listdir(a)) if f.lower().endswith('.md')]
        else:
            targets.append(a)
    if not targets:
        print('没找到 .md 文件')
        return 1
    rc = 0
    for t in targets:
        try:
            print('已转换：%s' % convert(t, out))
        except Exception as e:
            print('转换失败 %s：%s' % (t, e))
            rc = 1
        out = None
    return rc


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))