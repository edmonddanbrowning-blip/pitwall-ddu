# 发布流程

发布前请先阅读[许可范围](../LICENSE)和[第三方声明](../THIRD_PARTY.md)。GitHub 仓库根目录应直接包含 `README.md`、`SimHub/`、`main/`、`hardware/` 和 `.github/`。在独立的 `pitwall-ddu` 仓库内操作。保留桌面工作目录、设备备份和个人版工程在仓库以外。

## 准备版本

1. 在干净的工作目录中按[构建与测试](BUILD.md)重建固件、网页、插件和赛道图册。确认 [CHANGELOG](../CHANGELOG.md)、界面、固件版本及 `tools/package.py` 的版本号一致。机械 v0.29 单独编号。
2. 在 CAD 环境执行 `python hardware/source/verify.py`。改了几何时按[重建说明](../hardware/source/README.md)核对 STEP、STL、切割轮廓、图纸和试配。涉及发布区文件的改动才运行 `python tools/check_project.py --refresh-hardware`。仔细核对清单变化。
3. 检查 `git status --short`、`git diff --cached --stat`、`git diff --cached --check`。先暂存预期文件，确认没有固件备份、本机地图、账户数据、未经授权的素材、绝对用户路径、编译器或第三方程序。执行 `python tools/check_project.py`。
4. 以提交为准做一次干净克隆和构建，核查 `git status --porcelain` 没有受版本控制的内容被构建改动。运行 `python tools/package.py --firmware-build build --out dist`。默认拒绝覆盖内容不同的同名包，确需重建时指定新目录，或确认目标后用 `--replace`。

## 首次发布

在自己的账号下创建空的 `pitwall-ddu` 仓库。项目自带说明和多种许可，初始化时无需额外生成 README、.gitignore 或许可证。先核实仓库所有者和可见性，确认可以公开全部文件后再执行上传。下列命令中的 `OWNER` 需替换为实际账号。若已有 origin，先检查 `git remote -v`，跳过添加远端的命令。

```powershell
git remote add origin https://github.com/OWNER/pitwall-ddu.git
git push -u origin main
```

检查 GitHub Actions 结果。确认版本标签指向审核过的提交。如果尚无标签，可在该提交运行 `git tag v2.1.0`。先运行下列两条命令，确认两个提交编号相同，再单独推送标签。

```powershell
git rev-parse HEAD
git rev-list -1 v2.1.0
```

```powershell
git push origin v2.1.0
```

在 GitHub 的 Releases 页面为此标签新建草稿。标题可用 `Pitwall DDU 2.1.0 · 7 英寸赛车仪表与 v0.29 可打印外壳`，正文参考[版本记录](../CHANGELOG.md)和[验证范围](VALIDATION.md)。上传以下 6 件附件，检查下载和校验值后再发布。源码由 GitHub 从标签生成。

| 附件 | 面向人群 |
|---|---|
| `Pitwall-DDU-0.29-3D-Print.zip` | 直接切片、打印纸样、使用试配量规 |
| `Pitwall-DDU-0.29-STEP-DXF.zip` | 结构调整、几何复核和加工 |
| `Pitwall-DDU-2.1.0-Firmware.zip` | 有对应微雪板卡的用户 |
| `Pitwall-DDU-2.1.0-SimHub.zip` | 已安装 SimHub 的用户 |
| `Pitwall-DDU-2.1.0-Desktop.zip` | 网页预览、独立 iRacing 管理器 |
| `SHA256SUMS.txt` | 校验上述五个压缩包 |

仅分发机械资料也可以运行 `python tools/package.py --hardware-only --out dist`，会得到两个独立带授权说明的硬件包和 `SHA256SUMS-hardware.txt`。所有压缩包内还有自己的 `SHA256SUMS.txt`。打包器固定归档条目顺序与时间，并对每个条目解压校验。不同时间重新编译的 DLL、固件和 PDF 可能带有不同的构建标识。

## 下载后确认

在发布附件目录打开 PowerShell，执行以下核对。下载后的校验值用于检查文件传输。请通过信任的发布渠道获取清单。

```powershell
Get-Content -LiteralPath .\SHA256SUMS.txt -Encoding UTF8 | ForEach-Object {
    $expected, $file = $_ -split "  ", 2
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $file).Hash -ne $expected) {
        throw "Checksum mismatch for $file"
    }
    Write-Output "OK $file"
}
```

说明中请保留三点。外壳、衍生设计与制成品仅限非商业使用。打印前必须核对玻璃高度和 100 mm 校准线。软件公开版带 389 个布局，个人补充库和原始遥测不随包分发。
