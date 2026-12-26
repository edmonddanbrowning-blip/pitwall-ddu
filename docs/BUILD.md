# 从源码构建

仅打印硬件可直接使用[现成模型和图纸](../hardware/README.md)。需要改模型时看 [CAD 重建](../hardware/source/README.md)。下列命令都从仓库根目录运行，默认终端为 PowerShell。Windows 建议把源码解压或克隆到短的纯英文路径，例如 `C:\src\pitwall-ddu`。ESP-IDF、Python 管理器和 CAD 各用独立环境。

| 目标 | 已验证环境 | 输出 |
|---|---|---|
| 固件 | ESP-IDF 5.4.2、ESP32-S3、LVGL 9.2.2 | `build/` |
| 网页 | Python 3.12、Zig 0.13.0、LVGL 9.2.2、Node.js 24 | `RaceDisplay.html` |
| SimHub | Windows x64、SimHub 9.12.8、.NET Framework 4.x 的 csc 与 WPF | `SimHub/dist/` |
| 管理器 | Windows、Python 3.12 x64 | `.venv/` |
| 机械 | Python 3.12、CadQuery 2.6.1、可选 Blender 4.5 LTS | `hardware/source/exports/` |

## 1. 固件

使用[乐鑫 ESP-IDF 5.4.2 环境](https://docs.espressif.com/projects/esp-idf/en/v5.4.2/esp32s3/get-started/)。打开已激活 ESP-IDF 的终端。首次构建需要从组件仓库获取锁定的依赖，版本见 [dependencies.lock](../dependencies.lock)。

```powershell
$env:IDF_TARGET = "esp32s3"
idf.py build
python -m esptool --chip esp32s3 image_info --version 2 build/spa_race_display.bin
```

生成文件包括引导、分区表、应用、`flash_args` 和用于包校验的 `project_description.json`。保持目录结构。锁定的上游组件 `esp_lvgl_port` 2.6.2 在其通用触控适配文件中调用了已标记弃用的接口，编译器会提示一次。当前版本能完成编译，后续升级依赖时需复核触控行为。首次安装前请读[烧录与回退](FLASH.md)。仅运行构建不会写入实板。

## 2. 网页与 C 测试

切回普通 Python 3.12 终端。安装 [Zig 0.13.0](https://ziglang.org/download/) 和 [Node.js 24](https://nodejs.org/) 并加入 PATH。网页构建不需要 npm 包。这里假设已完成固件构建，可重用已获取的 LVGL。

```powershell
$zig = (Get-Command zig.exe).Source
$lvgl = (Resolve-Path .\managed_components\lvgl__lvgl).Path
python desktop/build.py --zig $zig --lvgl $lvgl --build-dir build-web
python desktop/build.py --zig $zig --lvgl $lvgl --build-dir build-web --cache-test
python tools/test.py --native --zig $zig --web --cache build-web/race-cached.wasm
```

如果只构建网页，可以单独取得 [LVGL v9.2.2](https://github.com/lvgl/lvgl/tree/v9.2.2) 并把 `$lvgl` 指向含 `lvgl.h`、`lv_version.h` 与 `src/` 的目录。示例命令可在上面的 `$lvgl` 赋值处代入。

```powershell
git clone --depth 1 --branch v9.2.2 https://github.com/lvgl/lvgl.git build-lvgl
$lvgl = (Resolve-Path .\build-lvgl).Path
```

Linux 和 macOS 可用 `--zig "$(command -v zig)"`，C 测试有系统 `cc` 时直接运行 `python tools/test.py --native`。默认网页为单文件，支持离线运行。`--cache-test` 生成双缓冲对照模块，保留普通网页。

十套配色在 [themes.json](../assets/themes.json)。[liveries.py](../assets/liveries.py) 会在 CMake 和桌面构建中生成同一套 RGB565 图形。修改界面、主题或画面样例后，先重建两种网页模块，再按下列命令刷新插件预览。纯验证省略 `--write`。

```powershell
node desktop/check_liveries.mjs --write --cache build-web/race-cached.wasm
```

## 3. SimHub 插件

需要在 Windows 上先生成网页，再从本机 [SimHub](https://www.simhubdash.com/) 安装目录引用依赖。测试目录设在仓库之外。请使用自己的路径。

```powershell
$sim = Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'SimHub'
$qa = Join-Path $env:TEMP ("pitwall-test-" + [guid]::NewGuid().ToString("N"))
.\SimHub\build.ps1 -SimHubPath $sim
.\SimHub\tests\test.ps1 -SimHubPath $sim -OutputPath $qa
python tools/test.py --zig $zig --native --web --simhub $qa --cache build-web/race-cached.wasm
```

C# 测试生成模拟遥测、逐条地图包、临时程序集和界面截图。默认使用空白地图目录。需要检查自己的缓存时，才给 `test.ps1` 加 `-UseLocalMaps`，并可选用 `-IbtFolder` 指定记录目录。测试输出含第三方运行库及可能的本地数据，不可随项目发布。

最后一行逐条比较 Python 与 C# 地图，验证 C 端解码、车手排序、胎况和显示，生成 `verification/Circuits.html`。运行这些命令不会安装或更新本机插件。安装时看[使用说明](../SimHub/使用说明.md)。

## 4. Windows 独立管理器

```powershell
.\setup-manager.cmd
.\.venv\Scripts\python.exe tools/test.py --bridge
.\start-manager.cmd --source sample
```

[独立管理器说明](DESKTOP.md)列出数据源和端口。测试使用回放、模拟设备和本机临时 HTTP 服务。`bridge/check_live.py`、`check_themes.py` 等实况或物理设备脚本需另行运行，常规测试不会占用板子。

## 5. 仓库与发行包

```powershell
python tools/check_project.py
python tools/package.py --hardware-only --out dist-hardware
python tools/package.py --firmware-build build --out dist
```

第一条命令按 Git 索引列出的路径检查工作树文件。源码 ZIP 没有索引时，检查解压目录。新增文件应先暂存，修改后重新暂存再核对差异。硬件打包只需要 Python 标准库。全量打包需要前面的固件、网页、插件和离线图册。详见[发布流程](RELEASING.md)和[验证记录](VALIDATION.md)。
