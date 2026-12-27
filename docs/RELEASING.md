# 发布 Pitwall DDU

[构建与测试](BUILD.md) · [验证记录](VALIDATION.md) · [更新记录](CHANGELOG.md) · [许可范围](../LICENSE)

## 预检

1. 在干净的工作树中按构建说明生成固件、网页、原生预览、插件与赛道图册。插件、桌面版、固件和机械设计各自编号。核对 [package.py](../tools/package.py) 和版本记录。
2. 在 CAD 环境执行 `python hardware/source/verify.py`。几何改动需按[机械重建步骤](../hardware/source/README.md)复核模型和图纸。仅当发布文件确有调整时执行 `python tools/check_project.py --refresh-hardware` 并检查新摘要。
3. 检查 `git status --short`、`git diff --cached --stat`、`git diff --cached --check`。暂存预期文件后运行 `python tools/check_project.py`。确认没有用户遥测、配置、设备备份、私有路线、未授权图形、编译器或 SimHub 依赖程序集进入提交。阅读[第三方声明](../licenses/README.md)。
4. 对待发布提交做一次干净克隆和构建。确认 `git status --porcelain` 仍为空，再用 `python tools/package.py --out dist` 生成发行附件。若使用独立的固件构建目录，可指定 `--firmware-build`。

## 发行附件

| 文件 | 内容 |
|---|---|
| `Pitwall-DDU-2.1.1-Complete.zip` | 一次下载完成制作。6 个 STL、手册、工程图、STEP、BOM、固件、插件与桌面端，解压后打开 `START-HERE.html` |
| `Pitwall-DDU-2.1.1-SimHub.zip` | 插件、两个 Windows 预览组件、网页、赛道图册和安装说明 |
| `Pitwall-DDU-2.1.0-Desktop.zip` | 离线仪表、赛道图册和独立 iRacing 管理器 |
| `Pitwall-DDU-2.1.0-Firmware.zip` | 引导、分区表、应用镜像和备份与烧录说明 |
| `Pitwall-DDU-0.29-3D-Print.zip` | 离线指南、主壳和底座 STL、4 个量规、11 页手册、工程图与 BOM |
| `Pitwall-DDU-0.29-STEP-DXF.zip` | 装配体、零件 STEP、加工图和独立切割轮廓 |
| `SHA256SUMS.txt` | 以上六个压缩包的摘要 |

整机包的 `hardware/print/stl/` 与源码目录一致，纯打印包的模型在 `stl/`。两者都从 [docs/MAKE.html](MAKE.html) 生成离线指南，打包时会核对所有模型链接。

每个包还有内部 SHA-256 清单，打包后会解压校验文件、链接和摘要。脚本固定文件顺序和条目时间。重新编译产生的固件和 DLL 可能包含不同的构建标识。若目录中有不同内容的同名包，打包器会停止。确认确需替换后可传 `--replace`，也可另选目录。

仅分发机械资料时，运行 `python tools/package.py --hardware-only --out dist-hardware`。输出为两个硬件包和 `SHA256SUMS-hardware.txt`。

## 上传到 GitHub

在账号下创建空仓库，建议使用 `pitwall-ddu`。根目录直接放置本项目的 README、许可和源码。下列示例中的 `OWNER` 替换为发布账号。若已有 `origin`，先运行 `git remote -v` 检查地址，跳过添加远端的命令。

```powershell
git remote add origin https://github.com/OWNER/pitwall-ddu.git
git push -u origin main
```

检查 GitHub Actions 的结果。选定发布提交后再创建版本标签，如 `v2.1.1-kit.1`。已有同名标签时核对指向，保留旧版的标签与历史。确认以下两次输出相同后，再执行 `git push origin v2.1.1-kit.1`。

```powershell
git rev-parse HEAD
git rev-list -n 1 v2.1.1-kit.1
```

以该标签创建 Release，上传表中的六个压缩包和校验清单。GitHub 会从标签提供源码快照。说明中应列出各组件版本，写明更新插件无需重刷 `2.1.0-pitwall` 固件。外壳、衍生设计及实物仅限非商业使用，打印前须核对玻璃高度和 100 mm 校准线。公开库内含 389 个布局，用户本地地图与原始遥测不随包分发。

## 下载后校验

在下载全部附件的目录打开 PowerShell。通过可信发布渠道获取摘要清单。

```powershell
Get-Content -LiteralPath .\SHA256SUMS.txt -Encoding UTF8 | ForEach-Object {
    $expected, $file = $_ -split "  ", 2
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash -ne $expected) {
        throw "Checksum mismatch for $file"
    }
    Write-Output "OK $file"
}
```
