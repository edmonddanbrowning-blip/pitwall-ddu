# 构建与测试

[项目首页](../README.md) · [软件发布](RELEASING.md) · [外壳重建](../hardware/source/README.md) · [验证范围](VALIDATION.md)

以下命令在仓库根目录的 PowerShell 中执行。Windows 上建议将源码放在较短的纯英文路径，例如 `C:\src\pitwall-ddu`。使用 ESP-IDF 专用终端构建固件，其余部分使用普通 Python 3.12 环境。只打印外壳可直接取用[现成模型和图纸](../hardware/print/README.md)。

| 目标 | 工具 | 输出 |
|---|---|---|
| 板端固件 | ESP-IDF 5.4.2、ESP32-S3 | `firmware/build/` |
| 网页仪表 | Python 3.12、Zig 0.13.0、LVGL 9.2.2 | `build/web/RaceDisplay.html` |
| SimHub 仪表预览 | 与网页共用编译器和 LVGL | `build/native/` 下的 x64、x86 DLL |
| SimHub 插件 | Windows x64、SimHub 9.12.8、.NET Framework 4.x、WPF | `build/simhub/` |
| 独立管理器 | Windows、Python 3.12 x64 | `apps/manager/.venv/` |
| 测试与打包 | Node.js 24、Python 3.12 | `build/tests/` 与 `dist/` |

## 1. ESP32-S3 固件

在已激活的 [ESP-IDF 5.4.2](https://docs.espressif.com/projects/esp-idf/en/v5.4.2/esp32s3/get-started/) 终端中运行。组件管理器首次构建时会下载[锁定的依赖](../firmware/dependencies.lock)。

```powershell
$env:IDF_TARGET = "esp32s3"
Push-Location firmware
idf.py build
python -m esptool --chip esp32s3 image_info --version 2 build/spa_race_display.bin
Pop-Location
```

构建只生成镜像。写入前请看[板型、备份与回退](../firmware/README.md)。上游 `esp_lvgl_port` 2.6.2 的通用触控适配代码会产生一次弃用提示。升级组件后应复测触控。

## 2. 网页和共用 C 代码

在普通终端中将 [Zig 0.13.0](https://ziglang.org/download/) 和 [Node.js 24](https://nodejs.org/) 加入 PATH。网页构建不需要 npm 包。构建脚本默认使用第 1 步取得的 `firmware/managed_components/lvgl__lvgl`。只构建网页和插件时，可单独获取 LVGL。

```powershell
$zig = (Get-Command zig.exe).Source
$lvgl = ".\firmware\managed_components\lvgl__lvgl"
if (!(Test-Path "$lvgl\lvgl.h")) {
    $lvgl = ".\build\deps\lvgl"
    if (!(Test-Path "$lvgl\lvgl.h")) {
        git clone --depth 1 --branch v9.2.2 https://github.com/lvgl/lvgl.git $lvgl
    }
}
python apps/simulator/build.py --zig $zig --lvgl $lvgl
python apps/simulator/build.py --zig $zig --lvgl $lvgl --cache-test
python tools/test.py --native --zig $zig --web --cache build/web/race-cached.wasm
```

打开 `build/web/RaceDisplay.html` 即可离线试跑。`--cache-test` 生成双缓冲对照模块，保留普通网页。Linux 和 macOS 可传 `--zig "$(command -v zig)"`，本机有 `cc` 时可直接运行 `python tools/test.py --native`。

十套配色来自 [themes.json](../shared/themes/themes.json)，[liveries.py](../shared/themes/liveries.py) 为各端生成相同的 RGB565 图形。主动修改界面、主题或样例后，请重建两个网页模块，再执行以下命令更新[插件示意图](../apps/simhub/assets/)。仅验证时省略 `--write`。

```powershell
node apps/simulator/tests/check_liveries.mjs --write --cache build/web/race-cached.wasm
```

## 3. Windows SimHub 插件

沿用上一步的 `$zig` 和 `$lvgl`。先编译两个 Windows 渲染组件，再从本机 [SimHub](https://www.simhubdash.com/) 安装目录引用程序集。换安装目录时修改 `$sim`。

```powershell
$sim = Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'SimHub'
python apps/simulator/build.py --zig $zig --lvgl $lvgl --windows-preview
.\apps\simhub\build.ps1 -SimHubPath $sim
.\apps\simhub\tests\test.ps1 -SimHubPath $sim
python tools/test.py --zig $zig --native --web --cache build/web/race-cached.wasm --simhub
```

- 构建不会安装到 SimHub 或操作串口。部署时按[插件说明](../apps/simhub/README.md)复制 4 个文件。
- C# 测试在 `build/tests/simhub/` 中生成模拟遥测、逐条地图包与 x64、x86 界面截图。默认使用空白缓存。需要检查本机缓存时可加 `-UseLocalMaps`，并可用 `-IbtFolder` 指定记录目录。测试目录含第三方运行库及可能的本地信息，不随发行包分发。
- 最后一行比对 Python 与 C# 地图，运行 C 协议和浏览器测试，生成 `build/web/Circuits.html`，在 Windows 逐帧比较插件与网页的 LVGL 像素及文字。只复核画面可运行 `python apps/simhub/tests/compare_dashboard.py`。
- 需要将 C# 测试输出放在别处时，给 `test.ps1` 传入 `-OutputPath`，并在 `--simhub` 后填写同一目录。

## 4. 独立管理器

先完成第 2 步。管理器使用单独的 Python 环境。

```powershell
.\apps\manager\setup-manager.cmd
.\apps\manager\.venv\Scripts\python.exe tools/test.py --manager
.\apps\manager\start-manager.cmd --source sample
```

[管理器说明](../apps/manager/README.md)列出数据源和端口。测试用匿名回放、模拟设备和临时本机 HTTP 服务。连接真实游戏或设备的程序集中在 [diagnostics](../apps/manager/diagnostics/)，按需单独运行。连接实板时只保留一个串口发送端。

## 5. 仓库与发行包

```powershell
python tools/check_project.py
python tools/package.py --hardware-only --out dist-hardware
python tools/package.py --out dist
```

第一条命令检查 Git 索引中列出的工作树文件。新文件暂存后再检查。源码 ZIP 没有索引时检查解压目录。硬件打包只需 Python 标准库，生成的 3D-Print 包自带 6 个 STL 和离线指南。全量打包另生成含软硬件的 Complete 整机包，需要第 1–3 步产物，详见[发布流程](RELEASING.md)。
