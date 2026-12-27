# Pitwall DDU 外壳与 3D 打印

**外壳 v0.29**　微雪 ESP32-S3-Touch-LCD-7 × Fanatec GT DD Pro（QR2）　·　[仅限非商业使用](LICENSE.md)

[打开 11 页打印图纸](print/Pitwall-DDU-3D-Print-v0.29.pdf)　·　[主壳 STL](print/stl/01_monolithic_DDU_shell.stl)　·　[底座 STL](print/stl/02_base_mount_DDPro.stl)　·　[五金清单](BOM.csv)　·　[装配 STEP](cad/step/assembly.step)

| 装配示意 | 主壳背面与可换底座 |
|:--:|:--:|
| ![装到基座的示意图](renders/01_installed_front.png) | ![主壳与转接板分解图](renders/08_modular_mount_exploded.png) |

> [!IMPORTANT]
> 这是配合原型。参考图的玻璃高度为 **107.76 mm**，设计采用 **110.76 mm**。打印前先核对屏幕、铜柱、USB 插头和基座。已检查数字模型，尚未完成实物装配、振动和承载测试。渲染中的方向盘、基座和电子件只用于示意。

## 3D 打印图纸与模型

先看[打印和装配说明](print/README.md)，只需要打印主壳和转接板各一件。工作单位为毫米。

| 零件 | 打印或加工文件 | 三维数模 | 工程图 |
|---|---|---|---|
| 01 一体式主壳 | [STL](print/stl/01_monolithic_DDU_shell.stl) | [STEP](cad/step/01_monolithic_DDU_shell.step) | [A3 PDF](drawings/a3/01_monolithic_DDU_shell.pdf) · [DXF](drawings/a3/01_monolithic_DDU_shell.dxf) |
| 02 DD Pro 转接板 | [STL](print/stl/02_base_mount_DDPro.stl) | [STEP](cad/step/02_base_mount_DDPro.step) | [A3 PDF](drawings/a3/02_base_mount_DDPro.pdf) · [DXF](drawings/a3/02_base_mount_DDPro.dxf) |
| 03 可选匀光板 | [1 mm 切割轮廓](cad/cut/03_U_diffuser_outline_1mm.dxf) | [STEP](cad/step/03_U_diffuser_reference.step) | [A3 PDF](drawings/a3/03_U_diffuser_1mm.pdf) · [DXF](drawings/a3/03_U_diffuser_1mm.dxf) |

A3 多视图用于读数和核对，实际下料只用 `cad/cut/` 内的独立闭合轮廓。另见[加工说明](cad/README.md)。

## 先做试配

将仪表安装脚朝下。面对屏幕时 USB-C 在左边，从背面看在右边。下载 PDF 在本机按实际大小打印，检查 100 mm 校准线。纸张方向跟随各页。不要从网页截图量尺寸。

| 需要确认 | A4 图纸 | 试配量规 STL |
|---|---|---|
| 前视长孔中心到内边的距离 | [正面孔位与边距](drawings/a4/hole-edge-dimensions-current.pdf) | [长孔与螺丝头](print/stl/gauges/fit_LCD_adjustable_slot.stl) |
| 玻璃高度和 4 个安装孔 | [背面玻璃与孔位](drawings/a4/fit-glass-and-holes-100-percent.pdf) | [M3 孔距](print/stl/gauges/fit_screen_M3_126.2x65.65.stl) |
| 玻璃边缘和四角 | [玻璃外框](drawings/a4/fit-glass-outline-100-percent.pdf) | [玻璃试配环](print/stl/gauges/fit_glass_outline_193.96x111.76.stl) |
| DD Pro 双孔和屏幕孔距 | [两组孔距](drawings/a4/fit-templates-100-percent.pdf) | [基座孔距](print/stl/gauges/fit_DDPro_55.65.stl) |

[尺寸概览](drawings/a4/dimension-overview.pdf)用于读图。玻璃槽为 193.96 × 111.76 mm，R8.5。四个 M3 长孔的中心距为 126.20 × 65.65 mm，槽宽 3.8 mm、长 8.8 mm。±2.5 mm 指螺丝在长孔中的纵向调整量。玻璃在壳内还受四边间隙约束。

<details>
<summary>查看正面孔位边距图</summary>

![正面长孔边距](drawings/a4/hole-edge-dimensions-current.png)

</details>

## 结构与复核

| 实物或文件 | 外接尺寸（mm） |
|---|---|
| 主壳，含背部定位键 | 198.96 × 118.28 × 34.40 |
| 转接板，含接触垫 | 88.90 × 82.29 × 6.00 |
| 装配体，含下伸安装脚 | 198.96 × 139.69 × 39.20 |
| 主壳 STL 的预摆放包络 | 96.97 × 106.16 × 198.96 |

打印方向与装配方向不同。主壳实体约 103.78 cm³，转接板约 24.33 cm³，实际耗材取决于填充、支撑和切片策略。背面接口采用 36 × 16 mm 四孔阵列和 20 × 10 × 1.2 mm 定位键。换用其他基座需要另做转接板并重新验证载荷和活动范围。

| 背面 | 侧面 | 内部 |
|:--:|:--:|:--:|
| ![背部](renders/02_onepiece_rear.png) | ![侧面](renders/03_side_profile.png) | ![内部支座](renders/04_integrated_standoffs.png) |
| 基座螺丝 | USB-C 窗口 | 屏幕护边 |
| ![螺丝](renders/05_base_screw_access.png) | ![USB-C](renders/06_USB_TypeC_access.png) | ![正面](renders/07_front_protective_rim.png) |

这是由 APEX DDU `v0.29-stiff-bottom-chin-hy20` 整理出的机械版本，保留原模型几何。固件只控制屏内转速灯。前壳灯槽、暗道和匀光板为外部灯带预留，项目没有提供外接灯带驱动或供电方案。

[参数化源码及重建](source/README.md)　·　[几何复核记录](source/validation.json)　·　[返回项目首页](../README.md)
