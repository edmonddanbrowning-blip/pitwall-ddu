# 重建 Pitwall DDU 外壳 v0.29

[打印图纸与模型](../README.md) · [仅限非商业使用](../LICENSE.md) · [复核记录](validation.json)

已提供可直接切片的 STL。需要调整参数、复核尺寸或重画工程图时才需要以下工具。从仓库根目录运行。按毫米建模，保持原参数文件的 UTF-8、LF 行尾。已使用 Windows x64、Python 3.12 和 Blender 4.5.8 LTS 验证。

## 建模和复核

在单独的虚拟环境安装 [Python 依赖](requirements.txt)。命令行示例使用 PowerShell。Linux 可将 `.venv-cad\Scripts\python.exe` 换成 `.venv-cad/bin/python`。

```powershell
py -3.12 -m venv .venv-cad
$python = ".\.venv-cad\Scripts\python.exe"
& $python -m pip install -r hardware/source/requirements.txt
& $python hardware/source/verify.py
& $python hardware/source/build.py
& $python hardware/source/verify.py --rebuild
```

- [parameters.json](parameters.json) 管理玻璃、孔位、导轨、壳体和底座。基座的测绘值放在 [reference-mount-measurements.json](reference-mount-measurements.json)。[build.py](build.py) 与 [cad_core_build.py](cad_core_build.py) 创建 2 个主件、4 个量规、匀光板和装配体。输出进入本目录下的 `exports/`，不会改写已发布的模型。
- 默认验证使用简化的控制板包络。若有与本版匹配且坐标系未变化的微雪 PCBA 参考 STEP，将它放在 `hardware/reference/esp32-s3-touch-lcd-7.stp`，或给 `build.py` 传入 `--board-step "板卡模型路径"`。原厂文件不随包发布。参考文件的实体验证覆盖范围与结果见 [validation.json](validation.json)。找不到可选文件时会打印 SKIP，仍会完成其他几何检查。
- [verify.py](verify.py) 校验已发布文件的参数快照、STL 封闭性和方向、0.2 mm 层高下各层中面的轮廓闭合情况、STEP 几何及装配干涉、DXF 轮廓、图册页序与校准线。`--rebuild` 还比较重新生成的网格包络和体积、STEP 表面积与实体布尔差、切割轮廓。此命令用于复现已有版本。刻意调整设计时，先复核修改后的模型和实物，再为新版本更新基准和图纸。
- STEP 与 PDF 会包含生成时间或对象编号。比较重建模型时以几何为准，核对下载文件时使用 [SHA-256 清单](../SHA256SUMS.txt)。

## 出图和渲染

CairoSVG 还需要系统 Cairo 运行库。Linux 例如 `libcairo2`。Windows 将 Cairo DLL 及依赖所在的目录加至该终端的 `PATH`。出图前准备带简体中文的字体并检查字体替代和标注。仅检查现成图纸无需重新排版。

```powershell
& $python hardware/source/drawing.py
& $python hardware/source/cnc_drawings.py
blender --background --factory-startup --python-exit-code 1 --python hardware/source/render.py
& $python hardware/source/booklet.py
```

1. [drawing.py](drawing.py) 输出 A4 图，调用 [annotate_hole_edges.py](annotate_hole_edges.py) 标明孔边距。该脚本的可选 `--show` 桌面预览另需 PySide6。[cnc_drawings.py](cnc_drawings.py) 读取重建的 STEP，生成 A3 多视图和剖面。包含标注的工程图请看 PDF。真正的切割轮廓由建模脚本另行输出。
2. [render.py](render.py) 从 `exports/assembly_meshes/` 和 [仪表预览](../../apps/simhub/assets/timing.png) 构建场景。`renders/` 接收 9 张图，场景保存在 `exports/Pitwall_QR2.blend`。这些工作文件不提交，避免本地路径进入仓库。
3. [booklet.py](booklet.py) 读取已审阅的 `hardware/drawings/` 与 `hardware/renders/`，输出到 `hardware/source/exports/`。修改设计后，请先检查并手动替换发布区的单页图与渲染图，再生成并审阅总册。检查页 4–7 的 100 mm 线，使用实际大小打印。
4. 修改发布文件后，从仓库根目录运行 `python tools/check_project.py --refresh-hardware`，复查校验清单的差异。该命令不替代工程复核或实物测试。

外壳和基座对应的实物尚未试装和做承载测试。取用试配原型前先看[打印与装配说明](../print/README.md)。
