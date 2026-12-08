"""压起身加帧计算核心（本地自建，不用第三方引擎）。

核心原理（B站 wonLM 视频 + 实测 auto_204023.jsonl 双向验证）：
  压起身 = 在对手起身过程中提前攻击。判定是「一段」持续帧，不是一个点。
  对手起身帧 F 落在判定段 [startup, startup+active-1] 内 → 判定盖住起身 →
  对手刚能动就被判定接住，起身硬直被续成被防硬直 → 从持续帧里偷出额外帧。

  起身帧 F = 击倒硬直差 D − 前置动作耗时 C + 1   （1 基帧）
  偷帧数   = F − startup                          （起身越靠判定段末尾，偷得越多）
  加帧     = block（站立被防基准） + 偷帧数

  表值 block 是「站着防」的基准：2HP 表值 +1，压起身偷到 +4；
  5MP 表值 −1（表上接不上），压起身偷到 +2。这就是「原本接不上的连招能接上」。

  永动机：偷帧后加帧 > 0 且判定持续盖住起身帧 → 对手每次刚起身就被接住，
  压制可以循环。视频里「+3 变 +5，形成永动机」说的就是这个。

口径与来源（不猜数）：
  D 击倒硬直差 = 击倒招 hit（sf6db 原生；中地箭 236MK hit=26）。
  C 前置耗时   = 挥空招 total（原生）或前前移动实测帧，逐条标来源。
  判定段      = **引擎判定框**（`hitbox_lib.segment()`，L0-1 判定区间表），优先于帧表；
                帧表 startup/active 只作**参照列**，两者不一致时如实并列，不互相覆盖。
  未实测的 setup 一律「未知」，不编数。

红线：判定区间表是**识别层 + 判定区间候选**，不参与帧数判定；帧数事实仍只认采集实测。
"""
import json
import os
import re
import sys

import sf6db

try:
    import hitbox_lib as hb
except Exception:          # 判定区间表缺失时退回帧表参照，不让整条链挂掉
    hb = None

_ROOT = os.path.dirname(os.path.abspath(__file__))
_DB = os.path.join(_ROOT, "data", "sf6db.json")

# 击倒招 → 对手起身硬直差 D（sf6db 原生 hit 字段，可查）
KNOCKDOWN = {
    "嘉米": {
        "236MK": {"D": 26, "source": "sf6db 原生 hit=26"},
    },
}

# 压制 setup：击倒 → 前置序列 → 目标招起手的耗时 C（实测反推，来源已标）
# C = 从击倒发生到目标招「起手第一帧」的总帧数
SETUPS = {
    "嘉米": {
        "236MK>2LK挥空>2HP": {
            "target": "2HP", "knock": "236MK",
            "C": [14, 14, 16], "samples": 3,
            "source": "实测 auto_204023.jsonl（逐帧 action 号）",
            "note": "板边；2LK(total14)挥空调奏，非取消；最速 C=14 偷3→+4，慢2帧 C=16 偷1→+2；表值 block=+1",
            "board": "板边",
        },
        "236MK>前前>5MP": {
            "target": "5MP", "knock": "236MK",
            "C": [18, 19, 20, 21], "samples": 4,
            "source": "实测 auto_204023.jsonl（前前最速→慢，act_st 口径反推）",
            "note": "表值 block=−1（表上接不上）；最速 C=18 偷3→+2，慢到 C=21 偷0→−1",
        },
    },
}

# 角色中文名 → sf6db key
_ZH2KEY = {"嘉米": "cammy"}


def load_move(char, cmd, with_id=False):
    """从 sf6db 读招式帧数据（来源可查）。char 用中文名或库 key。

    with_id=True 时返回 (动作号, 招式 dict)，供判定区间表按动作号取判定段。
    """
    d = json.load(open(_DB, encoding="utf-8"))
    key = _ZH2KEY.get(char, char)
    ch = d["characters"].get(key)
    if not ch:
        raise ValueError("角色不在库里: %s" % char)
    hits = [(aid, m) for aid, m in ch["moves"].items() if m.get("cmd") == cmd]
    if not hits:
        raise ValueError("%s 没有招式 %s" % (char, cmd))
    hits.sort(key=lambda x: (
        (x[1].get("frames") or {}).get("source") != "原生",
        (x[1].get("frames") or {}).get("total") is None,
    ))
    return (hits[0][0], hits[0][1]) if with_id else hits[0][1]


def engine_segment(char, action):
    """从 L0-1 判定区间表取引擎判定段。

    返回 dict：seg=(start,end) 1 基闭区间 + 各字段来源标签；取不到返回 None。
    **识别层候选，不参与帧数判定**（见模块 docstring 红线）。
    """
    if hb is None or not action:
        return None
    key = _ZH2KEY.get(char, char)
    try:
        seg = hb.segment(key, action)
    except (KeyError, OSError):
        return None
    if not seg:
        return None
    src = hb.segment_src(key, action) or {}
    rec = hb.get(key, action) or {}
    return {
        "seg": seg,
        "action": "A%s" % str(action).lstrip("A"),
        "start": seg[0],
        "len": seg[1] - seg[0] + 1,
        "start_src": src.get("start_src"),
        "len_src": src.get("len_src"),
        "start_trust": src.get("start_trust"),
        "len_trust": src.get("len_trust"),
        "hitstop": src.get("hitstop"),
        "hitstop_src": src.get("hitstop_src"),
        "n_inst": rec.get("n_inst"),
        "source": "引擎判定框（boxes-snapshot → hit_intervals.json）",
    }


def _int(v):
    """sf6db 里 block 偶尔是 '-14(0)' 这种字符串，取前置整数；取不到返回 None。"""
    if isinstance(v, int):
        return v
    if isinstance(v, str):
        # 库里数值常带 markdown 粗体，如压准上限 '**+4**'，先去掉星号
        m = re.match(r"[+-]?\d+", v.strip().replace("*", ""))
        return int(m.group()) if m else None
    return None


def _sec_of(section):
    """'嘉米（13 个击倒招）' -> '嘉米'；库里 section 带括号计数。"""
    return re.sub(r"[（(].*?[）)]", "", str(section or "")).strip()


def library_timing(char, cmd=None):
    """读「压起身时机库」：招式 / 指令 / 被防 / 持续 / **压准上限** / 需要延迟。

    这是数据库里备好的偷帧结果：全量 320 行验证
     压准上限 = 被防 + 持续 − 1 ；需要延迟 = 持续 − 1
    所以压准上限就是「判定盖住起身帧时能偷到的最大加帧」，直接取用，不重算轮子。
    返回 list[dict]，每行带 section(角色) / cmd / block / active / cap / delay。
    """
    rows = []
    for r in sf6db.knowledge("压起身时机库.md") or []:
        c = r.get("cells") or []
        if len(c) < 6:
            continue
        sec = _sec_of(r.get("section"))
        if char and sec != char:
            continue
        command = str(c[1]).strip()
        if cmd and cmd.upper() not in command.upper():
            continue
        rows.append({
            "char": sec, "move": str(c[0]).strip(), "cmd": command,
            "block": _int(c[2]), "active": _int(c[3]),
            "cap": _int(c[4]), "delay": _int(c[5]),
            "source": "压起身时机库.md（训练房帧数表，db caliber 已校准）",
        })
    return rows


def library_cap(char, cmd):
    """按招式取库里的压准上限；找不到返回 None（不猜）。"""
    hits = library_timing(char, cmd)
    if not hits:
        return None
    exact = [h for h in hits if h["cmd"].upper() == str(cmd).upper()]
    return exact[0] if exact else hits[0]


def calc(char, target, D=None, C=None, setup=None):
    """算一个压制 setup 的偷帧与加帧。

    target  目标招（如 "2HP"）
    D       击倒硬直差；None 时从 KNOCKDOWN 台账取（按 setup 的击倒招）
    C       前置耗时（单值或列表）；None 时从 SETUPS 台账取
    setup   实测场景键，如 "236MK>2LK挥空>2HP"
    返回 dict：判定段 / 起身帧 / 偷帧 / 加帧（分档）/ 永动机判定 / 来源；未知不填数。
    """
    aid, move = load_move(char, target, with_id=True)
    fr = move.get("frames") or {}
    su, ac, total = fr.get("startup"), fr.get("active"), fr.get("total")
    blk = _int(fr.get("block"))

    # 判定段：引擎判定框优先；帧表 startup/active 降为参照列。
    # 两者不一致时如实并列，不互相覆盖（红线：判定框是识别层候选，帧表是参照）。
    eng = engine_segment(char, aid)
    table_seg = (su, su + ac - 1) if isinstance(su, int) and isinstance(ac, int) else None
    if eng:
        seg, seg_basis = eng["seg"], "引擎判定框"
    elif table_seg:
        seg, seg_basis = table_seg, "帧表参照（无引擎判定框）"
    else:
        seg, seg_basis = None, None
    seg_agree = (eng["seg"] == table_seg) if (eng and table_seg) else None

    rec = SETUPS.get(char, {}).get(setup) if setup else None
    knock = (rec or {}).get("knock")
    krec = KNOCKDOWN.get(char, {}).get(knock) if knock else None

    if D is None and krec:
        D = krec.get("D")
    if C is None and rec:
        C = rec.get("C")
    if C is not None and not isinstance(C, (list, tuple)):
        C = [C]

    lib = library_cap(char, target)
    out = {
        "char": char, "target": target, "action": "A%s" % str(aid).lstrip("A"),
        "startup": su, "active": ac, "total": total, "block": blk,
        "frame_source": fr.get("source"),
        # 判定段分栏：engine_* 是识别层候选，table_* 是参照
        "engine_seg": eng["seg"] if eng else None,
        "engine": eng,
        "table_seg": table_seg,
        "seg_basis": seg_basis,
        "seg_agree": seg_agree,
        "D": D, "D_source": (krec or {}).get("source", "传入" if D is not None else "未知"),
        "setup": setup, "C": list(C) if C else None,
        "C_source": (rec or {}).get("source", "传入" if C else "未知"),
        # 库里备好的压准上限（= 被防+持续−1，全量320行验证），不是我重算的
        "library_cap": lib["cap"] if lib else None,
        "library_delay": lib["delay"] if lib else None,
        "library_source": lib["source"] if lib else None,
    }

    # 判定段与起身帧需要完整帧数据；缺一样就不算，不编
    if isinstance(D, int) and blk is not None and C and seg:
        rows = []
        for ci in C:
            F = D - ci + 1              # 起身帧（相对本招出招第一帧）
            if F < seg[0]:
                # 对手起身早于判定出现 → 接不住，压不到
                rows.append({"C": ci, "F": F, "steal": None, "adv": None,
                             "state": "判定晚于起身（压不到）"})
            elif F > seg[1]:
                # 判定打完对手还没起身 → 没盖住，按站立基准
                rows.append({"C": ci, "F": F, "steal": 0, "adv": blk,
                             "state": "判定先结束（无偷帧）"})
            else:
                steal = F - seg[0]      # 起身帧在判定段内：越靠后偷得越多
                rows.append({"C": ci, "F": F, "steal": steal, "adv": blk + steal,
                             "state": "偷帧命中"})
        out["seg"] = seg
        out["rows"] = rows
        valid = [r for r in rows if r["adv"] is not None]
        if valid:
            advs = [r["adv"] for r in valid]
            steals = [r["steal"] for r in valid]
            out["advantage"] = {
                "best": max(advs),
                "worst": min(advs),
                "typical": sorted(advs)[len(advs) // 2],
                "all": advs,
            }
            out["steal_range"] = [min(steals), max(steals)]
            # 永动机：至少一档偷帧命中 且 加帧为正 → 对手每次刚起身就被接住，可循环
            loop_rows = [r for r in rows if r["state"] == "偷帧命中" and r["adv"] > 0]
            out["loop"] = {
                "possible": bool(loop_rows),
                "at_C": [r["C"] for r in loop_rows],
                "note": "加帧>0 且判定盖住起身帧 → 对手刚起身即被接住，压制可循环"
                        if loop_rows else "无正加帧或判定未盖住起身帧，不能循环",
            }
        else:
            out["advantage"] = None
            out["loop"] = {"possible": False, "at_C": [], "note": "全部压不到，未知不填数"}
        out["samples"] = (rec or {}).get("samples", len(C))
        out["note"] = (rec or {}).get("note", "")
    else:
        out["seg"] = None
        out["rows"] = []
        out["advantage"] = None
        out["loop"] = {"possible": False, "at_C": [], "note": "缺帧数据或未实测，未知不填数"}
        out["note"] = (rec or {}).get("note", "")
    return out


def fmt(r):
    """人类可读输出。"""
    s = ["%s %s（%s）：startup=%s active=%s total=%s block=%+d（%s）" % (
        r["char"], r["target"], r.get("action"), r["startup"], r["active"],
        r["total"], r["block"] if r["block"] is not None else 0, r["frame_source"])]
    s.append("  击倒硬直差 D=%s（%s）" % (r["D"], r["D_source"]))
    s.append("  前置耗时 C=%s（%s）" % (r["C"], r["C_source"]))
    # 判定段分栏：引擎判定框（识别层候选） vs 帧表（参照）
    eng, tseg = r.get("engine") or {}, r.get("table_seg")
    if r.get("engine_seg"):
        s.append("  判定段[引擎判定框]：第 %d~%d 帧（%d 帧）｜起点 %s｜长度 %s" % (
            r["engine_seg"][0], r["engine_seg"][1],
            r["engine_seg"][1] - r["engine_seg"][0] + 1,
            eng.get("start_trust"), eng.get("len_trust")))
        if eng.get("hitstop") is not None:
            s.append("    顿帧 %s（%s）；长度口径：%s" % (
                eng.get("hitstop"), eng.get("hitstop_src"), eng.get("len_src")))
    if tseg:
        s.append("  判定段[帧表参照]：第 %d~%d 帧（%s）" % (
            tseg[0], tseg[1], r.get("frame_source")))
    if r.get("seg_agree") is not None:
        s.append("    引擎 vs 帧表：%s" % ("一致" if r["seg_agree"] else "不一致（并列展示，不互相覆盖）"))
    if r.get("library_cap") is not None:
        sign = lambda v: ("+%d" % v) if v >= 0 else ("%d" % v)
        s.append("  库备压准上限：%s（需要延迟 %s 帧，来源：%s）" % (
            sign(r["library_cap"]), r["library_delay"],
            str(r["library_source"]).split("（")[0]))
        a = r.get("advantage")
        if a:
            s.append("  实测达成：%s ~ %s（%s）" % (
                sign(a["worst"]), sign(a["best"]),
                "与库上限一致" if a["best"] == r["library_cap"] else "未达库上限"))
    if r.get("seg"):
        s.append("  采用判定段：第 %d~%d 帧（持续 %d 帧，不是单点；依据：%s）" % (
            r["seg"][0], r["seg"][1], r["seg"][1] - r["seg"][0] + 1, r.get("seg_basis")))
        s.append("  逐档（C → 起身帧F → 偷帧 → 加帧）：")
        for row in r["rows"]:
            if row["adv"] is None:
                s.append("    C=%s → F=%s → %s" % (row["C"], row["F"], row["state"]))
            else:
                sign = lambda v: ("+%d" % v) if v >= 0 else ("%d" % v)
                s.append("    C=%s → F=%s → 偷%s → 加%s（%s）" % (
                    row["C"], row["F"], sign(row["steal"]), sign(row["adv"]), row["state"]))
    a = r["advantage"]
    if a is None:
        s.append("  加帧：未知（无实测或未实测，不填数）")
    else:
        sign = lambda v: ("+%d" % v) if v >= 0 else ("%d" % v)
        s.append("  加帧：最速 %s / 保守 %s（表值 block=%s，偷帧 %s）" % (
            sign(a["best"]), sign(a["worst"]),
            sign(r["block"]) if r["block"] is not None else "?",
            "%d~%d" % tuple(r["steal_range"])))
    lp = r.get("loop") or {}
    s.append("  永动机：%s（%s）" % (
        "可循环压制" if lp.get("possible") else "不可循环",
        lp.get("note", "")))
    if r.get("note"):
        s.append("  备注：%s" % r["note"])
    return "\n".join(s)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        print(fmt(calc("嘉米", "2HP", setup="236MK>2LK挥空>2HP")))
        print()
        print(fmt(calc("嘉米", "5MP", setup="236MK>前前>5MP")))
        sys.exit(0)
    # python okizeme_calc.py 嘉米 2HP 236MK>2LK挥空>2HP
    if len(sys.argv) < 3:
        print("用法: python okizeme_calc.py <角色> <目标招> [实测场景键] [D] [C...]")
        sys.exit(1)
    char, target = sys.argv[1], sys.argv[2]
    setup = sys.argv[3] if len(sys.argv) > 3 and ">" in sys.argv[3] else None
    D = int(sys.argv[4]) if len(sys.argv) > 4 else None
    C = [int(x) for x in sys.argv[5:]] if len(sys.argv) > 5 else None
    print(fmt(calc(char, target, D=D, C=C, setup=setup)))
