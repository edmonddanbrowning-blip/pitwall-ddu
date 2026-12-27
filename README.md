<h1 align="center">Pitwall DDU</h1>

<p align="center">
  微雪 7 英寸赛车仪表 · SimHub 插件 · iRacing 独立管理器 · 可打印外壳
</p>
<p align="center">
  <a href="apps/simhub/README.md">安装插件</a> ·
  <a href="firmware/README.md">刷写固件</a> ·
  <a href="hardware/print/stl/01_monolithic_DDU_shell.stl">主壳 STL</a> ·
  <a href="hardware/print/stl/02_base_mount_DDPro.stl">底座 STL</a> ·
  <a href="hardware/print/Pitwall-DDU-3D-Print-v0.29.pdf">打印图纸</a> ·
  <a href="docs/BUILD.md">从源码构建</a> ·
  <a href="docs/EN.md">English</a>
</p>

<p align="center">
  <img src="hardware/renders/09_pitwall.png" alt="Pitwall DDU 的仪表、外壳与 DD Pro 转接板渲染图" width="760">
</p>

Pitwall 把赛车遥测显示在 **800 × 480** 触摸屏上。实板、SimHub 总览和离线网页共用同一套 LVGL 界面。驾驶时，挡位、时速、转速灯和前后两排轮胎始终在原位。左右滑动或按方向盘按键，只切换右侧信息。

| 本车圈速 | 车手差距 | 赛道位置 |
|:--:|:--:|:--:|
| ![当前圈、上一圈、最佳圈速和差值](apps/simhub/assets/timing.png) | ![排名、车号、姓名及相对本车的时间差](apps/simhub/assets/gaps.png) | ![赛道轮廓与车手位置](apps/simhub/assets/positions.png) |

## 快速开始

**自己做一台**　下载并完整解压项目，双击 [docs/MAKE.html](docs/MAKE.html) 打开离线制作指南。源码已带齐 [6 个 STL](hardware/print/stl/)，在 `hardware/print/stl/` 里取 `01` 主壳和 `02` DD Pro 转接板，各打印 **1 件**。`gauges/` 下的 4 个文件只供试配。先核对屏幕尺寸和[五金清单](hardware/BOM.csv)，再按毫米、100% 比例切片。

**先在电脑上试跑**　解压 Desktop 包，双击 `RaceDisplay.html` 即可离线体验。装有 SimHub 的用户也可以直接安装插件，在「仪表总览」点「开始模拟」，无需连接实板。

| 我要做什么 | 发行包 | 入口 |
|---|---|---|
| 从打印到点亮仪表 | `2.1.1-Complete` | 解压后打开 `START-HERE.html`，含打印件、图纸、固件和电脑端程序 |
| 预览仪表或直连 iRacing | `2.1.0-Desktop` | [离线预览与管理器](apps/manager/README.md) |
| 通过 SimHub 连接游戏 | `2.1.1-SimHub` | [安装 4 个插件文件](apps/simhub/README.md) |
| 给微雪实板安装固件 | `2.1.0-Firmware` | [检查板型、备份与刷写](firmware/README.md) |
| 3D 打印主壳和底座 | `0.29-3D-Print` | [打印与装配](hardware/print/README.md) · [STL](hardware/print/stl/) |
| 修改结构或加工匀光板 | `0.29-STEP-DXF` | [装配 STEP](hardware/cad/step/assembly.step) · [加工图](hardware/cad/README.md) |

发行附件统一命名为 `Pitwall-DDU-<版本>-<用途>.zip`。需要现成程序时下载 `Complete` 整机包。使用 GitHub 的 `Code → Download ZIP` 也能直接打印，网页、固件与插件可按[构建指南](docs/BUILD.md)生成。

## SimHub 仪表总览

![SimHub 20 车模拟赛，左侧为赛道位置，右侧为完整的实时仪表](docs/images/simhub-demo.png)

- **看比赛**　上方显示当前圈和剩余圈数或时间。差距以本车为基准，负值表示对方领先，正值表示落后，`L` 表示整圈差。游戏缺失的字段显示 `--`，部分胎况只在进站时更新。
- **换赛道**　插件按游戏和布局匹配地图，优先使用本地有效记录。约每 5 秒检查 iRacing 的 `.ibt` 和 SimHub 的 `.shtl`。缺少本地地图时可使用[内置的 389 个 iRacing 布局](licenses/tracks/README.md)。找不到可靠路线时先显示圈进度。
- **换主题**　点右上角的当前配色即可选用十套主题。公开版采用原创 Pitwall 标识。连接 `2.1.0-pitwall` 固件后，等插件提示「已保存到仪表」再断电。

<details>
<summary>查看十款仪表主题</summary>

![SimHub 主题选择与预览](docs/images/simhub-themes.png)

</details>

## 板卡与外壳

固件适配 **Waveshare ESP32-S3-Touch-LCD-7 N16R8**，使用 ST7262 RGB 屏、GT911 触控、16 MB Flash 和 8 MB PSRAM。请核对型号，7B 及其他接线版本不可直接刷入。数据线接原生 USB 口，SimHub 和独立管理器同时只用一个连接串口。

[外壳 v0.29](hardware/README.md) 包含一体式主壳、Fanatec GT DD Pro 转接板、4 个试配量规、[五金清单](hardware/BOM.csv)和[参数化设计](hardware/source/README.md)。外圈灯槽为机械预留，固件控制屏内转速灯。

> [!IMPORTANT]
> 外壳尚未完成实物装配与承载验证。参考图的玻璃高度为 **107.76 mm**，模型采用 **110.76 mm**。请按实际大小打印[手册第 4–7 页](hardware/print/Pitwall-DDU-3D-Print-v0.29.pdf)，复核 100 mm 校准线，再核对屏幕、铜柱与基座孔位。

## 开发

| 目录 | 内容 |
|---|---|
| [apps](apps/) | [SimHub 插件](apps/simhub/)、[网页模拟器](apps/simulator/)、[独立管理器](apps/manager/) |
| [firmware](firmware/) | ESP-IDF 工程、屏幕、触控和 USB |
| [shared](shared/README.md) | LVGL 仪表、遥测协议、主题、赛道和匿名回放 |
| [hardware](hardware/README.md) | 打印、CAD、工程图、建模源码与校验清单 |
| [tools](tools/) | 跨端测试、仓库检查与发行包构建 |
| [docs](docs/) | [构建](docs/BUILD.md) · [验证](docs/VALIDATION.md) · [发布](docs/RELEASING.md) · [更新记录](docs/CHANGELOG.md) |
| [licenses](licenses/README.md) | 软件许可和第三方材料来源 |

提交修改前请阅读[贡献指南](.github/CONTRIBUTING.md)。

## 许可

软件及相关文档按 [MIT](licenses/MIT.txt) 开源。**外壳、设计脚本、图纸、衍生设计和实物仅限非商业使用。** 未经另行书面授权，禁止销售、收费打印、加工、代装及其他商业使用。详见[外壳许可](hardware/LICENSE.md)和[许可范围](LICENSE)。

本项目由玩家独立制作。品牌和赛道名称用于说明兼容性或标识配色，权利归各自权利人所有。
