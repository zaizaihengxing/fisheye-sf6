"""战场（距离博弈）计算层：直接调用 sf6db.knowledge() 里备好的四张库。

不复制数据、不重算轮子——库里现成的结构化表格行就是数据源：
  距离陷阱库.md  你的招 / 起手 / 射程 / 能压住谁（174 行有效）
  挥空窗口库.md  招 / 起手 / 射程 / 他最多拉后 / 有效命中距离 / 会被拉空吗（26 行）
  起攻库.md      有利帧 / 类型 / 动作 / 时机 / 位置 / 命中 / 被防（1588 行）
  帧数陷阱库.md  起手 / 被防 / 接招 / 发生 / 间隙（831 行有效）

战场回答的问题（和压起身只吃 H 不同）：
  「这个距离我出什么招、压得住谁、会不会被后撤拉空、被防后亏几帧」
这些 sf6db 已经备好，本模块只做查询与组合，不生成新数据。
来源：db meta.caliber（训练房帧数表显示）+ source_priority 实测>原生>帧表。
未实测/库里没有的一律 None，不猜数。
"""
import re

import sf6db

_ZH2KEY = {"嘉米": "cammy"}
# 库里 section 用中文名，个别用 key；两边都认
_ZH_FROM_KEY = {v: k for k, v in _ZH2KEY.items()}


def _int(v):
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    if isinstance(v, str):
        m = re.match(r"[+-]?\d+(?:\.\d+)?", v.strip().replace("*", "").replace("✅", ""))
        if not m:
            return None
        n = float(m.group())
        return int(n) if n == int(n) else n
    return None


def _float(v):
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        m = re.match(r"[+-]?\d+(?:\.\d+)?", v.strip().replace("*", ""))
        return float(m.group()) if m else None
    return None


_GENERIC_SEC = {"我的招", "四种方案的区别", "来源", "原理", "怎么用",
                "注意", "三段推进法", "一次机会 = 进板"}


def _sec(section):
    """从 section 提角色名。

    「嘉米（163 条）」→ 嘉米（角色在括号外，括号内是计数）
    「我的招（嘉米）」→ 嘉米（角色在括号内，括号外是通用标题）
    """
    s = str(section or "")
    outside = re.sub(r"[（(].*?[）)]", "", s).strip()
    m = re.search(r"[（(]([^）)]+)[）)]", s)
    inside = m.group(1).strip() if m else ""
    if outside and outside not in _GENERIC_SEC:
        return outside
    return inside or outside


def _match_char(section, char):
    sec = _sec(section)
    key = _ZH2KEY.get(char, char)
    return sec == char or sec == key or sec == _ZH_FROM_KEY.get(key)


def _rows(libname, header_len=None):
    out = []
    for r in sf6db.knowledge(libname) or []:
        h = r.get("header") or []
        if header_len and len(h) != header_len:
            continue
        c = r.get("cells") or []
        if len(c) < header_len:
            continue
        out.append((r.get("section"), c))
    return out


def range_traps(char=None, cmd=None):
    """距离陷阱：我的招 / 起手 / 射程 / 能压住谁。查「这个距离谁压不住」。"""
    out = []
    for sec, c in _rows("距离陷阱库.md", 4):
        if char and not _match_char(sec, char):
            continue
        name = str(c[0]).strip()
        if cmd and cmd.upper() not in name.upper():
            continue
        beats = str(c[3])
        n = re.search(r"(\d+)\s*个", beats)
        out.append({
            "char": _sec(sec), "move": name,
            "startup": _int(c[1]), "range": _float(c[2]),
            "beats": beats, "beats_count": int(n.group(1)) if n else None,
            "source": "距离陷阱库.md",
        })
    return out


def whiff_windows(char=None, cmd=None):
    """挥空窗口：有效命中距离 = 射程 − 对手后撤量；判断对手能不能拉掉。"""
    out = []
    for sec, c in _rows("挥空窗口库.md", 6):
        if char and not _match_char(sec, char):
            continue
        name = str(c[0]).strip()
        if cmd and cmd.upper() not in name.upper():
            continue
        out.append({
            "char": _sec(sec), "move": name,
            "startup": _int(c[1]), "range": _float(c[2]),
            "backdash": _float(c[3]), "effective": _float(c[4]),
            "whiffable": str(c[5]),
            "source": "挥空窗口库.md",
        })
    return out


def frame_traps(char=None, cmd=None):
    """帧数陷阱（数值表）：起手招 / 被防 / 接招 / 发生 / 间隙（表头5列=c[0..4]）。"""
    out = []
    for sec, c in _rows("帧数陷阱库.md", 5):
        if char and not _match_char(sec, char):
            continue
        name = str(c[0]).strip()
        if cmd and cmd.upper() not in name.upper():
            continue
        out.append({
            "char": _sec(sec), "move": name,
            "defense": _int(c[1]), "cancel": str(c[2]).strip(),
            "onset": _int(c[3]), "gap": _int(c[4]),
            "source": "帧数陷阱库.md",
        })
    return out


def okizeme_options(char=None, adv=None):
    """起攻库：按有利帧档位查「加帧攻击 / 压起身 / 安全跳 / 投」四种方案。

    adv 给出时取该档位（±3 帧内最近的），不给出则返回全部。
    """
    out = []
    for sec, c in _rows("起攻库.md", 7):
        if char and not _match_char(sec, char):
            continue
        a = _int(c[0])
        out.append({
            "char": _sec(sec), "adv": a, "type": str(c[1]).strip(),
            "action": str(c[2]).strip(), "timing": str(c[3]).strip(),
            "position": str(c[4]).strip(), "hit": _int(c[5]), "block": _int(c[6]),
            "source": "起攻库.md",
        })
    if adv is not None:
        out = [r for r in out if r["adv"] is not None and abs(r["adv"] - adv) <= 3]
        out.sort(key=lambda r: abs(r["adv"] - adv))
    return out


def at_range(char, distance, cmd=None):
    """战场主查询：给定角色与距离，列出够得着、且知道能压住谁的招。

    distance 单位 m，与库的射程同口径。返回按射程从远到近排。
    """
    hits = [r for r in range_traps(char, cmd)
            if r["range"] is not None and r["range"] >= distance]
    hits.sort(key=lambda r: -r["range"])
    return hits


def assess(char, cmd):
    """单招战场体检：射程 + 会不会被后撤拉空 + 帧数陷阱 + 起攻选项。"""
    trap = next(iter(range_traps(char, cmd)), None)
    whiff = next(iter(whiff_windows(char, cmd)), None)
    ft = frame_traps(char, cmd)
    return {
        "char": char, "move": cmd,
        "range_trap": trap, "whiff": whiff, "frame_traps": ft,
        "verdict": (
            "库里没有这一招，未实测不填数" if not (trap or whiff or ft)
            else "够得着且拉不掉" if trap and whiff and "拉不掉" in whiff["whiffable"]
            else "有射程数据，挥空风险见 whiff"
        ),
    }


def fmt(r):
    s = ["战场体检：%s %s" % (r["char"], r["move"])]
    t = r["range_trap"]
    if t:
        s.append("  射程 %.2f m，起手 %s 帧，能压住 %s" % (
            t["range"], t["startup"], t["beats"]))
    w = r["whiff"]
    if w:
        s.append("  对手后撤 %.2f → 有效命中 %.2f m，%s" % (
            w["backdash"], w["effective"], w["whiffable"]))
    if r["frame_traps"]:
        s.append("  帧数陷阱 %d 条：" % len(r["frame_traps"]))
        for f in r["frame_traps"][:5]:
            s.append("    %s 被防%s 接%s 发生%s 间隙%s" % (
                f["move"][:26], f["defense"], f["cancel"][:10], f["onset"], f["gap"]))
    s.append("  结论：%s" % r["verdict"])
    return "\n".join(s)


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 3:
        print("用法: python field_lib.py <角色> <招式关键字>")
        print("例:   python field_lib.py 嘉米 5HK")
        sys.exit(1)
    print(fmt(assess(sys.argv[1], sys.argv[2])))
