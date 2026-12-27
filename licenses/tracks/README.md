# Pitwall DDU 的 iRacing 离线赛道库

本版快照包含 **389 个 TrackID，141 个场地条目，358 组不同的 256 点路径**。同一路线可能对应多个年代、起点或比赛配置。数字用于标明这个文件的覆盖范围，不代表账号内容或游戏的实时目录。

## 来源和处理

本版随包发布的全部路线均从 [SIMRacingApps Server 的赛道记录](https://github.com/SIMRacingApps/SIMRacingAppsServer/tree/57254f8fffc90aa48332a59084597ab55212dc0e/src/com/SIMRacingApps/Tracks) 转换。Copyright (C) 2015 - 2024 Jeffrey Gilliam。原始数据按 Apache License 2.0 提供，保留上游 [LICENSE](SIMRacingApps-LICENSE.txt) 和 [NOTICE](SIMRacingApps-NOTICE.txt)。NOTICE 包含上游整个项目的声明，并非其中每一项都在 Pitwall 中运行。

Pitwall 于 2026 年 12 月 26 日整理此文件。每条记录的 `source` 均为 `SRA`，`ref` 保留对应的源文件标识。将经纬度投影到局部平面，按圈内进度或累计路径长度插值，重新取样为 256 对坐标，保持比例，平移到零点并将最长轴规范化为 12000。传输时缩放到 1000 × 628 坐标系。398 和 399 号爬山路线保留开放端点。示意线与过弯轨迹、维修区入口、分岔可能有偏差。比赛计时取自游戏遥测。

编号、路径和布局名称用于和游戏匹配。整理时对照了 [iRacing 的赛道路径说明](https://support.iracing.com/support/solutions/articles/31000176962-filepath-for-active-iracing-tracks)、[Week Planner](https://iracing-week-planner.tmo.lol/) 和[布局元数据](https://github.com/meowmachine/racing-track-maps-vector/blob/main/from-iracing/iracing-tracks-metadata.json)。每条记录含 `id`、`path`、`venue`、`layout`、`name`、`meters`、`aliases`、`open`、`source`、`ref` 和 `points`。目录长度仅供检索。

## 本地数据

SimHub 插件另可在本机读取已经保存的 `.ibt` 和 `.shtl`。iRacing 的磁盘记录结构可参考 [pyirsdk](https://github.com/kutu/pyirsdk/blob/master/irsdk.py)。本地索引、游戏安装文件、官方地图图层、额外路线库和原始遥测不随发行包提供。用户自行保存的补充库只在本机加载。重新分发前应先确认各数据源的权限。

iRacing 和各场地的商标属于相应权利人。Pitwall 为玩家独立项目。

## 校验

`pitwall-iracing.json.gz` 为 454338 字节，SHA-256 为 `c6aee16c4fc9e21b4fe5e5c1099d286df802a5a460e6a01bb79375a683a1f362`。源码中的文件位于 `shared/tracks/`。插件内嵌同一文件，独立桌面发行包从 `data/tracks/` 读取，均可离线使用。
