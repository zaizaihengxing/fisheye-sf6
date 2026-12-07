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

## 数据说明
- `data/` 中的帧数据/判定框/命中数据来自对游戏本体的实测与原生导出，以及公开帧表（sf6-sensei 等）作内部兜底；逐条来源标签见 `data/sf6db.json` 的 meta。
- `LIBRARIES/` 知识库为公开资料整理与实测归纳。