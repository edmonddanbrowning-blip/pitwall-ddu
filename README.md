# Pitwall DDU

**微雪 7 英寸赛车仪表** · ESP32-S3 + LVGL · SimHub / iRacing · 可打印外壳与 DD Pro 转接板

[3D 打印手册](hardware/Pitwall-DDU-3D-Print-v0.29.pdf)　·　[外壳与图纸](hardware/README.md)　·　[SimHub 安装](SimHub/使用说明.md)　·　[固件](docs/FLASH.md)　·　[从源码构建](docs/BUILD.md)　·　[English](docs/EN.md)

![Pitwall DDU 外壳与仪表渲染图](hardware/renders/09_pitwall.png)

Pitwall 把电脑上的比赛遥测显示在一块 800 × 480 触摸屏上。左右滑动只切换右侧信息。挡位、时速、转速灯和两排轮胎留在原位，驾驶时能一直看到。

| 本车圈速 | 车手差距 | 赛道位置 |
|:--:|:--:|:--:|
| ![本圈、上圈、最佳与差值](SimHub/assets/timing.png) | ![排名、车号、姓名、相对本车时间](SimHub/assets/gaps.png) | ![当前赛道和车号位置](SimHub/assets/positions.png) |

三张图来自同一帧 20 车模拟赛。实况下，顶部显示当前圈和剩余圈数或时间。轮胎按前后轴显示工作胎压、温度和胎面剩余比例。游戏未提供的字段显示 `--`，部分游戏只在进站后刷新胎况。

## 先选一件想做的事

发布页 **Releases** 中的压缩包按用途分开。下载源码时，可直接使用其中的机械文件。网页、DLL 和固件由[构建步骤](docs/BUILD.md)生成。

| 目标 | 选择的包 | 第一步 |
|---|---|---|
| 只看效果，无需硬件 | `Pitwall-DDU-2.1.0-Desktop.zip` | 解压，双击 `RaceDisplay.html`。打开 `verification/Circuits.html` 可浏览离线赛道。 |
| 使用 SimHub | `Pitwall-DDU-2.1.0-SimHub.zip` | 退出 SimHub，备份旧版，再按[插件说明](SimHub/使用说明.md)放入 DLL 和 HTML。 |
| 首次配置实板 | `Pitwall-DDU-2.1.0-Firmware.zip` | 核对板型、备份，再看[烧录与回退](docs/FLASH.md)。 |
| 打印外壳 | `Pitwall-DDU-0.29-3D-Print.zip` | 先打印手册第 4–7 页核对尺寸，再按[切片与装配说明](hardware/PRINT.md)试打量规。 |
| 修改结构或加工 | `Pitwall-DDU-0.29-STEP-DXF.zip` | 先看[装配 STEP](hardware/step/assembly.step) 和[加工说明](hardware/MACHINING.md)。 |

## 硬件与试配

固件对应 **Waveshare ESP32-S3-Touch-LCD-7 N16R8**，16 MB Flash、8 MB PSRAM、ST7262 RGB 和 GT911 触控。7B 等其他板型不在本固件适配范围。数据线接原生 USB 口。SimHub 和独立管理器同一时间只用一个连接实板。

[主壳 STL](hardware/stl/01_monolithic_DDU_shell.stl) 和 [Fanatec GT DD Pro 转接板 STL](hardware/stl/02_base_mount_DDPro.stl) 各一件。另有 4 个试配量规、5 张 A4 图、3 套 A3 工程图、可选的匀光板切割轮廓、[五金清单](hardware/BOM.csv) 和[参数化设计](hardware/source/README.md)。外圈灯槽为机械预留，当前固件驱动屏内转速灯。

> [!IMPORTANT]
> 外壳 v0.29 为试配原型。玻璃高度在参考图上是 **107.76 mm**，模型采用 **110.76 mm**。先按实际大小打印，量准 100 mm 校准线，再核对实物、铜柱和基座孔位。数字模型检查已通过，实物装配、振动与承载仍待验证。

## 驾驶与换肤

1. 在 **Pitwall 赛车仪表 → 设备设置** 选中串口并连接。没有板子也可以在总览点「开始模拟」，打开[本机仪表](http://127.0.0.1:47684/)。
2. 在 **仪表主题** 点选红牛、宝马、奔驰、本田、丰田、保时捷、马自达、日产、法拉利或迈凯伦。公开版使用原创 Pitwall 标识及十套配色。板端需要 `2.1.0-pitwall` 固件。第一次设置后，等出现「已保存到仪表」再断电。
3. 用触屏、总览箭头或已绑定的方向盘按键切页。车手表高亮本车，负值表示对方领先，正值表示对方落后，`L` 表示整圈差。

![SimHub 的 Pitwall 主题选择页](docs/images/simhub-themes.png)

<details>
<summary>查看模拟赛与设备总览</summary>

![Pitwall 模拟比赛总览](docs/images/simhub-demo.png)

</details>

## 赛道从哪里来

插件按当前游戏、赛道编号和布局切图。iRacing 优先使用本地有效路线，支持新保存的 `.ibt`、SimHub 的 `.shtl` 和自用补充库。后台约每 5 秒检查变化。缺少本地路线时，内置库可覆盖 [389 个布局编号](assets/iracing/SOURCES.md)。仍无有效路线时，先显示车号和圈进度。其他游戏的地图和遥测覆盖取决于 SimHub 提供的数据。

[独立桌面管理器](docs/DESKTOP.md) 可直接读 iRacing SDK。内置路线和可选补充库在启动时加载，持续扫描原生缓存由 SimHub 插件提供。新用户可以先用自带的行驶、进站回放熟悉仪表。

## 开发与发布

- [构建与测试](docs/BUILD.md)　[验证范围](docs/VALIDATION.md)　[版本变化](CHANGELOG.md)
- [打包与发布](docs/RELEASING.md)　[提交改动](CONTRIBUTING.md)　[第三方资料](THIRD_PARTY.md)
- `main/` 是板级驱动、遥测和 LVGL 界面。`desktop/` 使用相同的界面代码生成浏览器预览。`SimHub/` 是 Windows 插件。`bridge/` 是独立的 Python 管理器。`hardware/` 集中存放外壳和制造图纸。

## 许可

**软件与软件文档适用 [MIT](LICENSES/MIT.txt)。外壳设计仅限非商业使用。** 未另行取得书面授权，禁止商业销售设计文件、打印件、套件、整机及衍生品，也禁止收费打印、加工和代装。详见[外壳许可](hardware/LICENSE.md)与[许可范围](LICENSE)。第三方材料保留各自许可。

这是玩家独立项目。产品、品牌及赛道名称用于说明兼容性或识别配色，相关权利归各自权利人所有。
