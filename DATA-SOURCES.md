# 数据来源与许可（逐笔账）

本项目的分析代码为 MIT（见 LICENSE）。**数据不是全 MIT**——借来的数据按原许可履行义务，清单如下。

## 一、随包二进制组件（MIT，许可证全文已附）

| 组件 | 作者 | 来源 | 许可 | 许可证文件 |
|---|---|---|---|---|
| REFramework（dinput8.dll） | praydog | https://github.com/praydog/REFramework | MIT | app/bundle/REFramework-LICENSE.txt |
| sf6-web-bridge.dll v0.1.11 | type9 | https://github.com/type9/sf6-web-bridge | MIT | app/bundle/sf6-web-bridge-LICENSE.txt |

## 二、帧数据（CC-BY-SA-4.0，署名+相同方式共享）

| 项 | 说明 |
|---|---|
| 原始来源 | SuperCombo Wiki（https://wiki.supercombo.gg/w/Street_Fighter_6），社区维护，许可 CC-BY-SA-4.0 |
| 取得途径 | ① srk.shib.live 镜像（2026-12-06 抓取，32 角色 2255 招）② RyoSogawa/sf6-sensei 的生成数据（2026-08~11 版，32 角色 2442 招；该仓库代码 MIT、数据 CC-BY-SA-4.0，见其 NOTICE） |
| 用在哪 | data/framemodel.json、data/sf6db.json 的帧表兜底层（source=帧表 的条目）、LIBRARIES 中引用 wiki/sensei 的知识库 |
| 义务履行 | 本文件即署名（来源 URL + 抓取时间）；**上述数据层按 CC-BY-SA-4.0 共享**（https://creativecommons.org/licenses/by-sa/4.0/），修改后须以相同许可共享 |
| 优先级说明 | 产品显示与判定以**实测/原生导出**为准（见下），帧表仅作内部兜底；兜底数据不改变其 CC-BY-SA 性质 |

## 三、实测与原生导出数据（本项目自产）

| 文件 | 来源 |
|---|---|
| data/actions_native.json、rects_native.json | 从游戏进程原生导出（动作帧窗/判定框），2026-12-07 |
| data/hitdata_lua.json | 自写 Lua 经采集桥从游戏内存导出（伤害/硬直/无敌/槽） |
| data/calibration*.json、dr_calibration.json | 训练房实测校准（对表游戏内显示） |
| data/sf6db.json 中 source=实测/原生/采集校准 的条目 | 同上 |

这些是对游戏运行事实的测量记录，为本项目贡献。读取游戏内存涉及 Capcom EULA 灰色地带，README 已明示「训练/复盘工具、线上使用风险自负」。

## 四、只读参考、未再分发

| 来源 | 用途 | 说明 |
|---|---|---|
| jrfrancisco1123/sf6_framedata | 第三方交叉校验（差异 8%） | 该仓库**无许可证**；仅读取比对，未复制其数据进任何发布文件 |
| marconett/sf6replay-parser | 调研回放格式 | 未集成进产品 |
| Capcom Buckler 个人主页 API | 作者个人战绩统计 | 属个人数据，**已从发布包剔除**；经内部 API 抓取属灰色地带，不再分发 |

## 五、知识库（LIBRARIES/）

整理自上述 CC-BY-SA 来源 + 公开攻略知识 + 本项目实测归纳。凡引用 wiki/sensei 的条目继承 CC-BY-SA-4.0；自产分析部分随项目 MIT。文件内尽量保留了来源标注。

## 六、商标声明

Street Fighter / 街霸 及全部角色、招式名为 Capcom Co., Ltd. 的商标与版权作品。本项目为非官方粉丝工具，与 Capcom 无关联、未获其背书。