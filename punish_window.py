# -*- coding: utf-8 -*-
"""可确反的唯一判定实现（报告里所有地方都必须调这里）。

判定三步：
  1. 窗口 = -被防（必须 > 0）
  2. 距离：招的射程 >= 当前距离
  3. 起手：招的发生帧 <= 窗口

任何地方想判断「这招能不能罚」，都调 is_punishable()，不要自己写 <= -4。
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
_CACHE = {}


def _idmap():
    if 'idmap' not in _CACHE:
        import sf6db
        _CACHE['idmap'] = sf6db.idmap_compat()
    return _CACHE['idmap']


def _options(window):
    """返回候选招列表；None 表示判据模块不可用（不能当成「没有招」）"""
    try:
        from punish_calc import options
    except Exception as e:
        _CACHE['error'] = str(e)
        return None
    try:
        res = options(window) or []
    except Exception as e:
        _CACHE['error'] = str(e)
        return None
    # 成功一次就清除错误缓存（避免长驻进程里误报）
    _CACHE.pop('error', None)
    return res


def module_ok():
    """判据模块是否可用（报告里应检查这个）"""
    return _CACHE.get('error') is None


def last_error():
    return _CACHE.get('error')


def is_punishable(adv_block, dist, char='cammy'):
    """返回 (是否可确反, 最佳招 dict 或 None, 原因文字)

    射程缺失时的策略（明确选定，不两套并存）：
      距离 > 1.2 米且查不到射程 → 不给建议（宁可不给，不给错的）
      距离 <= 1.2 米且查不到射程 → 放行（近身几乎所有招都够得着）
    """
    if not isinstance(adv_block, int):
        return False, None, '被防帧数未知'
    if adv_block >= 0:
        return False, None, '被防非负'
    window = -adv_block
    opts = _options(window)
    if opts is None:
        return False, None, '判据模块不可用（punish_calc 导入/执行失败）'
    cands = []
    for o in opts:
        dmg = o.get('damage') or 0
        if dmg <= 0:
            continue
        mv = ((_idmap().get(char) or {}).get('moves') or {}).get(o.get('aid') or '')
        rmax = ((mv or {}).get('frame') or {}).get('range_max')
        if dist is not None:
            if rmax is None:
                if dist > 1.2:
                    continue          # 射程未知且距离远 → 不给
            elif dist > float(rmax) + 0.05:
                continue
        cands.append(o)
    if not cands:
        return False, None, '窗口 %d 帧内没有射程够的招' % window
    best = max(cands, key=lambda o: ((o.get('damage') or 0), -(o.get('startup') or 99)))
    return True, best, '窗口 %d 帧，最佳 %s（%s 伤害，%s 帧）' % (
        window, best.get('cmd'), best.get('damage'), best.get('startup'))


def describe(adv_block, dist, char='cammy'):
    ok, best, why = is_punishable(adv_block, dist, char)
    return ('可确反：' + why) if ok else ('不可确反：' + why)
