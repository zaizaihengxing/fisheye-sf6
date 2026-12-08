"""压起身引擎的 Python 封装（第三方数据，仅本地使用，不同步/不 push/不进 zip）。

引擎本体是原样保留的 JS，本文件只负责：参数 -> 无 BOM 的 JSON -> node 子进程 -> 套路列表。
不解释、不重算引擎结果，字段语义见 tasks/sf6-db/HANDOFF-压起身计算器理解-20261208.md。

硬约束（用户 2026-12-08 定）：
  H（击倒后的硬直差）必须由采集实测给出，调用方必须显式传 h_source='实测'。
  街霸6有卡帧机制：同一招按表算是负、最速操作实际能卡出 +1，喂表值会让整套
  压起身结论反向。引擎只按喂进去的 H 算，不会自己核对来源——所以把关在这层。
  原生表只能参照比对，绝不作为 H 的来源；未实测就直接拒算，不猜。
"""

import json
import os
import subprocess
import tempfile

_ROOT = os.path.dirname(os.path.abspath(__file__))
_RUNNER = os.path.join(_ROOT, "thirdparty_okizeme", "okizeme_run.js")

_MEASURED = '实测'


def _check_h(H, h_source):
    """H 的来源硬约束。拒算比算错强——卡帧会让表值结论反向。"""
    if h_source != _MEASURED:
        raise ValueError(
            "H 必须来自采集实测：请显式传 h_source='实测'。"
            "街霸6有卡帧机制，表值 H 会让压起身结论反向；原生表只能参照比对。"
            "未实测就别算，不要编数。")
    if isinstance(H, bool) or not isinstance(H, int):
        raise ValueError("H 必须是采集实测的整数帧数，收到 %r" % (H,))
    if H < 0 or H > 99:
        raise ValueError("H=%r 超出引擎范围 0~99；负值说明是表值推算，不能喂给引擎。" % H)


def calculate(char, mode="classic", H=None, levels=None, *, h_source=None,
              lower=-3, upper=50, delay=0, gap=2, count=3, counter=False,
              burnout=False, ban_whiff=None, ban_end=None, data_path=None):
    """跑一次压起身搜索，返回扁平套路列表。

    char       中文角色键，如 "嘉米"（数据键为 嘉米_classic / 嘉米_modern）
    mode       "classic" | "modern"
    H          击倒后硬直差（+X 帧），必须来自采集实测
    h_source   必须为 '实测'，否则拒算（防止表值/卡帧算错）
    levels     三槽资源层数，如 [0, 0, 0]；长度必须为 3，上限由引擎按角色校验
    返回每项：category(路由键) / type(细类) / remaining / delay / gap /
             block / hit / inv(不怕凹 N，None=未知) / reversal / impact /
             back / seq / end
    """
    _check_h(H, h_source)
    raw = _run(char, mode, H, levels, dict(
        h_source=h_source, lower=lower, upper=upper, delay=delay, gap=gap,
        count=count, counter=counter, burnout=burnout,
        ban_whiff=ban_whiff, ban_end=ban_end, data_path=data_path,
    ))
    rows = []
    for category, items in raw.get("categories", {}).items():
        for row in items:
            rows.append({
                "category": category,
                "type": row.get("type"),
                "remaining": row.get("remaining"),
                "delay": row.get("delay"),
                "gap": row.get("gap"),
                "block": row.get("block"),
                "hit": row.get("hit"),
                "inv": row.get("inv"),
                "reversal": row.get("reversal"),
                "impact": row.get("impact"),
                "back": row.get("back"),
                "seq": row.get("seq"),
                "end": row.get("end"),
            })
    return rows


def calculate_raw(char, mode="classic", H=None, levels=None, *, h_source=None, **kwargs):
    """同上，但返回引擎原始 JSON（含 states / total / warnings / moves / categories）。"""
    _check_h(H, h_source)
    # 复用 calculate 的子进程逻辑，但保留原始结构；避免两套参数拼装。
    kwargs = dict(kwargs)
    kwargs['h_source'] = h_source
    return _run(char, mode, H, levels, kwargs)


def _run(char, mode, H, levels, kwargs):
    # 双层保险：即使有人绕过 calculate 直接调 _run，也拦住无来源/表值的 H。
    _check_h(H, kwargs.get('h_source'))
    if levels is None:
        levels = [0, 0, 0]
    if not isinstance(levels, (list, tuple)) or len(levels) != 3:
        raise ValueError("levels 必须是长度为 3 的列表 [槽1, 槽2, 槽3]")
    params = {
        "char": char, "mode": mode, "H": H,
        "lower": kwargs.get("lower", -3), "upper": kwargs.get("upper", 50),
        "delay": kwargs.get("delay", 0), "gap": kwargs.get("gap", 2),
        "count": kwargs.get("count", 3),
        "counter": bool(kwargs.get("counter", False)),
        "burnout": bool(kwargs.get("burnout", False)),
        "levels": list(levels),
        "banWhiff": list(kwargs.get("ban_whiff") or ["OD", "SA", "Buff"]),
        "banEnd": list(kwargs.get("ban_end") or ["OD", "LD", "Buff"]),
    }
    if kwargs.get("data_path") is not None:
        params["dataPath"] = kwargs["data_path"]
    fd, tmp = tempfile.mkstemp(prefix="okizeme_params_", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            json.dump(params, f, ensure_ascii=False)
        proc = subprocess.run(["node", _RUNNER, tmp], capture_output=True,
                              text=True, encoding="utf-8")
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    if proc.returncode != 0:
        raise RuntimeError("压起身引擎失败：\n" + (proc.stderr.strip() or proc.stdout.strip()))
    return json.loads(proc.stdout)


if __name__ == "__main__":
    import sys
    # 用法: python okizeme_lib.py <角色> <H> <实测|表值|...> [classic|modern]
    # 第三位是 H 的来源声明，非「实测」直接拒算——把规矩摆在命令行上。
    if len(sys.argv) < 4:
        print("用法: python okizeme_lib.py <角色> <H> <实测> [classic|modern]")
        print("H 必须来自采集实测；表值/未标来源一律拒算。")
        sys.exit(1)
    demo = calculate(sys.argv[1], sys.argv[4] if len(sys.argv) > 4 else "classic",
                     int(sys.argv[2]), h_source=sys.argv[3])
    print("套路数:", len(demo))
    for r in demo[:5]:
        print(r["category"], r["type"], "放帧", r["delay"], "间隙", r["gap"],
              "不怕凹", r["inv"], "迸放", r["impact"])
