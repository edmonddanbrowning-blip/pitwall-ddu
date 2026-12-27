# 离线预览与独立管理器

## 直接看效果

完整解压 Desktop 包，打开 `RaceDisplay.html`。源码用户按 `docs/BUILD.md` 生成网页后，从 `build/web/` 打开。浏览器需支持 WebAssembly。HTML 内嵌界面、主题与两段匿名回放，无需安装 SimHub 或 Python。

- 试选行驶、进站、八车或 20 车模拟赛。点三页按钮或拖动画面。仪表获得焦点后可用键盘左右方向键切页。
- 地址末尾追加 `?theme=bmw#grid` 可直接看宝马配色的同帧模拟。`#pit` 是进站示例。网页在本地保存主题偏好。
- 打开 `Circuits.html` 浏览发行时的离线地图。支持搜索赛道名和 `#523` 一类的编号。点击放大，用左右方向键和 Esc 导航。这个文件是静态快照。

## 直接接收 iRacing

本功能使用 Windows、Python 3.12 x64 和 iRacing SDK。独立管理器与 SimHub 插件可任选一个作为串口发送端。两者分别在本机监听 47685 和 47684 端口。

1. 首次运行 `setup-manager.cmd`，它创建项目专用 `.venv` 并从包索引安装 同目录的 `requirements.txt`。电脑有多个 Python 版本时，可先在解压目录用 `py -3.12 -m venv .venv` 建立环境。
2. 运行 `start-manager.cmd`，打开[本机管理器](http://127.0.0.1:47685/manage)。选择「打开驾驶仪表」查看网页，未接实板也能使用。需要实板时再选原生 USB 串口并连接。
3. 在 iRacing 进入驾驶舱，观察数据源由等待切换到 LIVE。可绑定「上一页」「下一页」并试翻。点击「退出管理器」可释放端口，关闭浏览器标签本身不会退出后台程序。

没有运行游戏时，可以先试两种回放。以下命令分别在退出上一次运行后使用。

```powershell
.\start-manager.cmd --source sample
.\start-manager.cmd --source pit
```

独立路径最多显示 8 辆车。启动时读取 发行包的 `data/tracks/pitwall-iracing.json.gz`（源码版为 `shared/tracks/`），也会读取可选的 `%LOCALAPPDATA%\Pitwall\extra-circuits.json.gz`，只补充缺少的 TrackID。更换补充库后重启管理器。自动发现新的 `.ibt` 或 SimHub 赛道缓存，以及从插件切换板端主题，请使用 SimHub 插件。

## 本机隐私与排障

独立按键绑定默认位于 `%LOCALAPPDATA%\SpaRaceDisplay\buttons.json`，沿用旧目录保证升级兼容。请勿提交绑定文件、原始遥测、设备备份和个人回放。管理器只监听回环地址，避免把它转发到局域网或公网。

- **端口不可用**　检查数据线、原生 USB 口、设备管理器端口号以及其他串口程序。串口号可能随拔插或复位变化。
- **网页只显示样例**　直接双击 HTML 是离线模式。需要实况时，从管理器或插件打开本机网页。
- **轮胎或差距缺失**　部分字段在具体车辆和会话中不可用或只在服务区更新。`--` 表示当前缺少有效值。
- **找不到文件**　将整个 Desktop 包解压到可写目录。保留 `data/` 和 `src/` 目录的位置。
