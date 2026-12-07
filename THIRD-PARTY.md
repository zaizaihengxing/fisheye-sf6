# 第三方组件（随 app/bundle/ 分发）

## REFramework（dinput8.dll）
- 作者：praydog
- 来源：https://github.com/praydog/REFramework
- 许可：MIT
- 用途：RE 引擎 MOD 框架，本工具用它加载采集桥插件。若用户已安装 REFramework，本工具不覆盖、只添加桥插件。

## sf6-web-bridge（sf6-web-bridge.dll，v0.1.11）
- 作者：type9
- 来源：https://github.com/type9/sf6-web-bridge
- 许可：MIT
- 用途：REFramework 插件，在本机回环地址开 WebSocket（127.0.0.1:47821），供采集器读游戏字段。配对码机制，除 ping 外所有操作需配对。

许可证全文：app/bundle/REFramework-LICENSE.txt、app/bundle/sf6-web-bridge-LICENSE.txt

## 吞金兽社区连段库（不随包分发，运行时活取）
- 官网：https://sf6cm.sctrip.asia/（吞金兽全能训练MOD包）
- 赞助入口：https://sf6cm.sctrip.asia/support-author（觉得好用请支持作者，面板与 README 均附此链接）
- 作者：小吞（B站 https://space.bilibili.com/263333251）及社区投稿玩家，逐条署名
- 用途：`community_lib.py` 经公开接口拉取连段题目，sha256 校验后只缓存在本机 `data/community_combos/`（已 gitignore），可一键原样装进小吞训练MOD的自定义连段目录。
- 边界：**本仓库与发布包不转存任何社区内容**；每条保留作者署名与来源回链；官网声明「保留所有权利」，正式发版前需取得作者许可。

## 数据说明
- **数据许可逐笔账见 [DATA-SOURCES.md](DATA-SOURCES.md)**：帧表兜底层来自 SuperCombo Wiki（CC-BY-SA-4.0，署名+相同方式共享）；实测/原生导出层为本项目自产；逐条来源标签见 `data/sf6db.json` 的 meta。
- `LIBRARIES/` 知识库为公开资料整理与实测归纳。