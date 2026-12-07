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

## 数据说明
- **数据许可逐笔账见 [DATA-SOURCES.md](DATA-SOURCES.md)**：帧表兜底层来自 SuperCombo Wiki（CC-BY-SA-4.0，署名+相同方式共享）；实测/原生导出层为本项目自产；逐条来源标签见 `data/sf6db.json` 的 meta。
- `LIBRARIES/` 知识库为公开资料整理与实测归纳。