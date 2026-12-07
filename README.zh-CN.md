# 鱼眼 · 街霸6复盘（FishEye）

[English README](README.md)

打开程序，正常打训练房或播回放——**开打自动录，打完自动出报告**。
报告告诉你：下一场该改的一件事、对手有什么习惯、你有没有变强。

**数据全部在你自己电脑上，不上传。**

## 功能

- **自动采集**：读游戏内存拿每帧数据（血量/斗气/动作/输入/顿帧/坐标），不用手动点录制
- **本场处方**：每场只给一条建议——现象、怎么练、下一场怎么验收，达成闭环
- **对手习惯**：他爱延迟拆还是爱抢招、爱蓝防还是爱迸发，样本多了才下结论
- **赛前侦察**：把攒下的习惯汇成一张侦察表——他在投择、贴身压制、被防后各爱怎么动，样本多少、置信几成，打前先看一眼
- **进步曲线**：确反率、防晚率、漏差合，一场场攒
- **报告双格式**：Markdown + Word（.docx），Word 版可直接转发
- **格斗模型＋知识库**：角色对策、确反路线、差合、晃拆收益、压制对策，全部基于实测帧数据；统一数据库逐条带来源标签（实测 > 原生 > 帧表），数据以游戏内显示为准
- **社区连段库（一键装进训练房）**：吞金兽（小吞）训练MOD社区的连段题目，一键装进训练房照着练。内容全部属于[小吞和他的社区玩家](https://sf6cm.sctrip.asia/)——活取活用、只缓存在本机，每条带作者署名和来源链接，本仓库不转存任何内容。觉得好用，欢迎[支持作者](https://sf6cm.sctrip.asia/support-author)。
- **社区木人库（一键装进游戏）**：同一社区的木人训练配置（压制/对空/确反练习），一键装进MOD的木人库。需要小吞MOD v1.2.1+；鱼眼按MOD实际限制逐份校验后才装，不代改你的任何MOD文件。规矩同上：活取活用、只缓存在本机、署名回链齐全、仓库不转存。觉得好用，欢迎[支持作者](https://sf6cm.sctrip.asia/support-author)。
- **数据贡献（默认关）**：开启后每场自动发送匿名汇总到公开收集服务（服务端白名单校验，代码开源）。不含昵称、精确时间、原始录像；断网排队补传，本机 contrib 留底。
- **中/英双语**：面板顶部切换，报告跟随面板语言；全部译文集中在 `locale/en.json`，欢迎改进

## 安装（玩家）

1. 从 [Releases](https://github.com/zaizaihengxing/fisheye-sf6/releases) 下载 zip，**整个解压**到任意位置（不能只拷 exe）
2. 电脑上有 Steam 版街霸6即可，别的不用装
3. 双击 `sf6tool.exe`，浏览器自动打开面板
4. 进训练房或播回放，开打即录，打完报告自动弹出

详细说明见包内 `使用说明.txt`。

### 关于杀毒误报

程序要读游戏内存，杀毒软件会误报。全部分析逻辑是开源 Python（就在文件夹里，可查可改）。
Windows Defender：设置 → 病毒防护 → 排除项 → 添加本文件夹。

### 边界（重要）

- 这是**训练/复盘工具**。开着它打线上排位有封号风险，请自负。
- 程序只往游戏目录**添加**两个文件（REFramework 核心 + 采集桥），你已装的其他 MOD 一个不碰。
- 卸载：删掉游戏目录的 `dinput8.dll`（若是本工具装的）和 `reframework\plugins\sf6-web-bridge.dll`，再删本文件夹。本来就装了 REFramework 的，只删桥插件即可。

## 从源码运行 / 构建

```
pip install -r requirements.txt
python app/sf6tool.py            # 直接跑（逻辑模块外置，改完重启生效）
```

打包 exe（可选）：

```
pip install pyinstaller
cd app
pyinstaller sf6tool.spec --noconfirm
```

 exe 只是壳；分析逻辑在根目录 `.py`，数据库在 `data/`，知识库在 `LIBRARIES/`。
 个人对局数据（`captures/`、`data/*.jsonl`）已被 .gitignore 排除，永不入库。

## 目录

- `app/sf6tool.py` 主程序壳（面板/自动监听/组件安装）
- `app/bundle/` 随包组件（见 THIRD-PARTY.md）
- `yuyan.py` 采集器；`_build_report.py` 报告生成；`md2word.py` MD转Word
- `sf6db.py` + `data/sf6db.json` 统一数据库（实测 > 原生 > 帧表，逐条带来源标签）
- `timeline_lib.py` 时间轴/输入重建/防御判定；`habit_lib.py` 习惯画像；`scout_lib.py` 赛前侦察表（习惯跨场汇总）
- `kpi_lib.py` / `prescription_lib.py` / `counter_lib.py` / `mixup_lib.py` 等格斗模型
- `community_lib.py` 吞金兽社区连段库（本机缓存＋一键安装，内容永不入库）
- `dummy_lib.py` 吞金兽社区木人库（需MOD v1.2.1+，规矩同上）
- `LIBRARIES/` 格斗知识库（角色库/确反库/差合库/对策矩阵…）

## 第三方组件

见 [THIRD-PARTY.md](THIRD-PARTY.md)。核心组件均为 MIT 许可。

## 许可

**代码 MIT**（见 [LICENSE](LICENSE)）；**借用的帧数据层 CC-BY-SA-4.0**（来自 SuperCombo Wiki，署名与义务逐笔账见 [DATA-SOURCES.md](DATA-SOURCES.md)）。欢迎提 Issue 和 PR——尤其是角色对策库、确反路线、习惯规则的贡献。