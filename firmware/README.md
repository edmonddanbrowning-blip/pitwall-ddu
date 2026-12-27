# Pitwall DDU 固件 2.1.0-pitwall

**只适用于微雪 ESP32-S3-Touch-LCD-7 N16R8**。屏幕为 800 × 480 ST7262 RGB，触摸为 GT911，16 MB Flash、8 MB 八线 PSRAM。7B、其他尺寸和其他接线的板卡不可直接套用。板卡与接线请对照[微雪资料](https://www.waveshare.com/wiki/ESP32-S3-Touch-LCD-7)。

只需更新 SimHub 总览的完整仪表预览时，无需刷机。源码用户可从仓库根目录按 `docs/BUILD.md` 构建，生成的镜像在 `firmware/build/`。

发布包内的三个镜像是一套。请先解压完整目录，保留子目录结构。以下使用 Windows PowerShell 和已激活的 ESP-IDF 5.4.2 环境，命令按 [esptool v4 语法](https://docs.espressif.com/projects/esptool/en/release-v4/esp32s3/esptool/basic-commands.html)编写，本地检查使用 4.14.0。每一步检查结果，报错就停止。使用其他版本时以对应工具帮助为准。

## 读回和备份

1. 退出 SimHub、串口终端及独立管理器。用数据线将原生 USB 口接到电脑。核对设备管理器中插拔对应的 COM 端口。下例把 `COMx` 换成该端口。不要在不确定设备身份的情况下写入。
2. 在解压后有 `flash_args` 的目录打开终端。确认芯片为 ESP32-S3、Flash 容量为 16 MB。若启用了安全启动、Flash 加密或访问受限，请遵循该设备的原有部署流程，本通用包不适用。

```powershell
$port = "COMx"
python -m esptool version
python -m esptool --chip esp32s3 --port $port flash_id
python -m esptool --chip esp32s3 image_info --version 2 spa_race_display.bin
```

3. 读回整片并私下保存，备份可能包含设备信息与设置。不要将其提交到 GitHub。备份文件应为 16,777,216 字节，先确认读回和校验均成功再继续。

```powershell
$backup = Join-Path $HOME ("Pitwall-before-" + (Get-Date -Format yyyyMMdd-HHmmss) + ".bin")
python -m esptool --chip esp32s3 --port $port read_flash 0x0 0x1000000 $backup
if ($LASTEXITCODE -or (Get-Item -LiteralPath $backup).Length -ne 16777216) { throw "Backup failed" }
Get-FileHash -Algorithm SHA256 -LiteralPath $backup
python -m esptool --chip esp32s3 --port $port verify_flash 0x0 $backup
```

## 选择一种写入方式

- **首次安装或需要匹配的引导和分区表**。下列命令读取包里的 `flash_args`，写入引导程序、分区表和应用。覆盖原固件，会改变不兼容的旧分区布局。先确认已经备份。不要加入整片擦除选项。

```powershell
python -m esptool --chip esp32s3 --port $port --baud 460800 write_flash "@flash_args"
```

- **只升级应用**。仅限已确认引导兼容、分区表完全相同且正在使用此 factory 应用的设备。可从上述整片备份取出偏移 `0x8000` 起的 3072 字节（以包内文件实际长度为准），与发布包的分区表逐字节比较。如果不清楚原固件布局，先核实再决定。此命令仅写应用。

```powershell
python -m esptool --chip esp32s3 --port $port --baud 460800 write_flash 0x10000 spa_race_display.bin
```

| 地址 | 内容 | 说明 |
|---|---|---|
| `0x0000` | `bootloader/bootloader.bin` | 本机型引导 |
| `0x8000` | `partition_table/partition-table.bin` | 分区表 |
| `0x9000` | NVS | 不随包写入，本机设置 |
| `0xF000` | PHY | 不随包写入 |
| `0x10000` | `spa_race_display.bin` | 4 MiB factory 应用分区 |
| `0x410000` | layouts | 预留 1 MiB，未附本机数据 |

## 验收与回退

写完检查校验输出，复位后重新确认端口。打开 SimHub 插件连接原生 USB，依次验证版本、模拟画面、触控切页和主题保存。换主题后等待插件提示已保存再断电。无法进入下载模式时，先关闭占用串口的程序，按板卡说明使用 BOOT 和复位键进入下载模式。

如需回退，先关闭串口客户端，核实此前备份文件和记录的 SHA-256 一致。只向同一块未加密、未启用安全启动的板写回其自己的完整备份。整片写回会覆盖当前设置和应用。

```powershell
python -m esptool --chip esp32s3 --port $port --baud 460800 write_flash 0x0 $backup
```

本版公开包做过独立编译、镜像离线校验和模拟遥测测试。尚未用这套公开镜像做实板刷写及真实多人比赛验收。
