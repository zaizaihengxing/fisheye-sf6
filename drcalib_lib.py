# -*- coding: utf-8 -*-
"""绿冲取消帧数的实测校准。

模型推算和游戏回放显示的帧数可能差 1~2 帧（取消时机、DR 起手口径）。
以**回放显示**为准，把差值记在这里，模型输出时自动修正。

data/dr_calibration.json 结构：
  { "2MK|5LP": {"model": 3, "actual": 2, "offset": -1, "note": "回放显示 +2"} }

校准键优先用「招|后续招」，没有则退到「招」。
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, 'data', 'dr_calibration.json')


def load():
    if os.path.exists(PATH):
        try:
            return json.load(open(PATH, encoding='utf-8'))
        except Exception:
            return {}
    return {}


def save(data):
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    json.dump(data, open(PATH, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


def get_offset(cmd, follow=None):
    d = load()
    if follow and ('%s|%s' % (cmd, follow)) in d:
        return d['%s|%s' % (cmd, follow)]['offset'], d['%s|%s' % (cmd, follow)].get('note', '')
    if cmd in d:
        return d[cmd]['offset'], d[cmd].get('note', '')
    return 0, ''


def record(cmd, model_adv, actual_adv, follow=None, note=''):
    d = load()
    key = '%s|%s' % (cmd, follow) if follow else cmd
    d[key] = {'model': model_adv, 'actual': actual_adv,
              'offset': actual_adv - model_adv, 'note': note}
    save(d)
    return d[key]


def main(argv):
    d = load()
    print('```')
    if not d:
        print('还没有校准记录')
    else:
        print('绿冲取消校准（以回放显示为准）')
        for k, v in d.items():
            print('  %-12s 模型 %+d → 实测 %+d  偏移 %+d  %s' % (
                k, v['model'], v['actual'], v['offset'], v.get('note', '')))
    print('```')
    return 0


if __name__ == '__main__':
    import sys
    sys.exit(main(sys.argv[1:]))
