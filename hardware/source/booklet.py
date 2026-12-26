"""Assemble the printable v0.29 guide from the release drawings without rescaling.

Reads the reviewed files in hardware/drawings and hardware/renders. It only
writes source/exports. Run after reviewing and promoting regenerated drawings.
"""
import base64
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

import cairosvg
from pypdf import PdfReader, PdfWriter
from pypdf.generic import BooleanObject, DictionaryObject, NameObject

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DEST = HERE / 'exports' / 'Pitwall-DDU-3D-Print-v0.29.pdf'
INK, NAVY, MUTED, TEAL, PALE, ORANGE = '#14283D', '#091C32', '#506880', '#006E69', '#EDF3F7', '#AA3A10'


class Sheet:
    """All page layout coordinates are in millimeters."""
    def __init__(self, index, title):
        self.code = [
            '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
            'width="210mm" height="297mm" viewBox="0 0 210 297">',
            '<rect width="210" height="297" fill="#fff"/>',
            '<g font-family="Noto Sans SC,Noto Sans CJK SC,Microsoft YaHei,sans-serif">'
        ]
        self.box(14, 12, 5, 2, '#EF433A')
        self.box(20, 12, 5, 2, '#FFC400')
        self.text(28, 14.4, 'PITWALL   /   DDU', 3.4, NAVY, True)
        self.text(196, 14.4, 'HARDWARE     0.29     /     ' + index, 3.2, MUTED, False, 'end')
        self.text(14, 31, title, 8.0, NAVY, True)
        self.box(14, 277, 182, .35, '#C7D5DF')
        self.text(14, 284, '仅限非商业使用     /     NON-COMMERCIAL ONLY', 3.15, TEAL, True)
        self.text(196, 284, '尺寸单位 mm     ·     试配原型     ·     尚未实装验证', 3.1, MUTED, False, 'end')

    def text(self, x, y, value, size=3.55, color=INK, bold=False, anchor='start'):
        weight = 'bold' if bold else 'normal'
        self.code.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" '
                         f'font-weight="{weight}" text-anchor="{anchor}">{escape(value)}</text>')

    def box(self, x, y, w, h, color):
        self.code.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{color}"/>')

    def image(self, stem, x, y, w, h):
        raw = (ROOT / 'renders' / f'{stem}.png').read_bytes()
        data = base64.b64encode(raw).decode('ascii')
        self.code.append(f'<image x="{x}" y="{y}" width="{w}" height="{h}" '
                         f'preserveAspectRatio="xMidYMid meet" xlink:href="data:image/png;base64,{data}"/>')

    def heading(self, y, value):
        self.text(14, y, value, 4.9, NAVY, True)

    def tip(self, y, line1, line2):
        self.box(14, y, 182, 22, '#FFF3EB')
        self.box(14, y, 1.1, 22, '#E8542A')
        self.text(19, y+8.3, line1, 3.7, ORANGE, True)
        self.text(19, y+16.1, line2, 3.35, INK)

    def pdf(self):
        svg = '\n'.join([*self.code, '</g></svg>'])
        return PdfReader(BytesIO(cairosvg.svg2pdf(bytestring=svg.encode('utf-8'))))


def start():
    s = Sheet('01', '赛车仪表外壳  /  3D 打印与试配')
    s.text(14, 40, 'Waveshare ESP32-S3-Touch-LCD-7     ×     Fanatec GT DD Pro  ·  QR2', 3.95, MUTED)
    s.box(14, 48, 182, 96, NAVY)
    s.image('09_pitwall', 16, 49, 178, 94)
    s.text(14, 151, '装配效果示意。外圈灯槽和匀光板为选配结构，当前固件只驱动屏内转速灯。', 3.3, MUTED)
    s.heading(166, '先核对屏幕，再打印两个主件')
    for y, name, info in [
        (178, '01   主壳', '198.96 × 118.28 × 34.40 mm，含背部定位键。屏幕从底部滑入。'),
        (190, '02   转接板', '88.90 × 82.29 × 6.00 mm，连接主壳背座与 DD Pro 前端双孔。'),
        (202, '03   匀光板', '可选的 1 mm 平面片材，使用独立切割轮廓。无需打印。'),
    ]:
        s.text(14, y, name, 3.8, TEAL, True)
        s.text(48, y, info, 3.55)
    s.tip(211, '屏幕玻璃高度有 107.76 和 110.76 mm 两种记录，相差 3 mm。',
          '请先量玻璃、铜柱和孔距。核对图中绿色轮廓为设计值，紫色虚线为参考图数据。')
    s.text(14, 245, '按页选择纸张', 4.0, NAVY, True)
    s.text(14, 254, '第 2–3 页看打印和装配。第 4–8 页用 A4，第 9–11 页为 A3 工程图。')
    s.text(14, 262, '仅第 4–7 页用于等比例比对。选择实际大小或 100%，关闭适应纸张，量准 100 mm 校准线。')
    s.text(14, 270, '图纸只用于核对。切片请使用原尺寸 STL，禁止商用、销售成品或开展收费代打。', 3.45, MUTED)
    return s.pdf()


def printing():
    s = Sheet('02', '选对文件与摆放方向')
    s.text(14, 41, '两个主件各打印 1 件。下表尺寸为导入切片软件后的 X × Y × Z 包络，单位 mm。', 3.6, MUTED)
    s.box(14, 49, 182, 10, NAVY)
    for x, word in [(18, 'STL 文件'), (105, '切片包络'), (169, '姿态或用途')]:
        s.text(x, 55.7, word, 3.35, 'white', True)
    items = [
        ('01_monolithic_DDU_shell', '96.97 × 106.16 × 198.96', '侧立斜放'),
        ('02_base_mount_DDPro', '88.90 × 82.29 × 6.00', '正面朝下'),
        ('fit_glass_outline_193.96x111.76', '198.96 × 116.76 × 1.60', '玻璃量规'),
        ('fit_screen_M3_126.2x65.65', '146.20 × 85.65 × 1.60', '屏幕孔距'),
        ('fit_LCD_adjustable_slot', '17.00 × 21.00 × 7.76', '长孔试片'),
        ('fit_DDPro_55.65', '88.90 × 23.69 × 1.60', '基座孔距'),
    ]
    for i, row in enumerate(items):
        y = 59 + 11*i
        if i % 2 == 0:
            s.box(14, y, 182, 11, PALE)
        for x, word in zip([18, 105, 169], row):
            s.text(x, y+7.1, word, 3.48, TEAL if i < 2 else INK, i < 2)
    s.text(14, 132, '后四个 fit_ 文件在 stl/gauges 中，按需试打。它们不参与最终装配。', 3.4, MUTED)
    s.heading(148, 'FDM 起始设置')
    for i, line in enumerate([
        '主件可先试 PETG 或 ASA。以 0.4 mm 喷嘴、0.2 mm 层高为起点，用小样确认材料收缩。',
        '主壳可试 3–4 道外墙、25–35% 填充和 5–8 mm 裙边。底座可试 4–5 道外墙、40–60% 填充。',
        '主壳高度接近 199 mm。核对可用行程、裙边与支撑占位，保持 100% 比例。',
    ]):
        s.text(14, 158+i*8, line, 3.51)
    s.heading(191, '切片预览和清理')
    for i, (tag, line) in enumerate([
        ('灯槽', '保留 1.2 mm 沉台和 8 × 2.6 mm 暗道。避免在封闭处生成无法取出的支撑。'),
        ('主壳', '检查 USB 窗、导轨和装屏口。清理四处 7.3 × 3.4 mm 侧插螺母槽的支撑或余粉。'),
        ('底座', '检查两处平底沉孔和中央定位槽。去除毛刺，保留两块 1 mm 接触垫。'),
        ('量规', '先试玻璃薄环、四孔与底座孔距。长孔试片单独检查螺丝头、铜柱和压紧面。'),
    ]):
        s.text(14, 202+i*10, tag, 3.6, TEAL, True)
        s.text(34, 202+i*10, line, 3.46)
    s.tip(246, '主壳含玻璃槽、斜向穿线暗道和侧插螺母盲槽。',
          '保留一体打印结构。切勿用多视图 DXF 直接下料，或把主壳当成普通三轴铣削件。')
    return s.pdf()


def fit():
    s = Sheet('03', '试装与五金核对')
    s.text(14, 41, '安装脚朝下。正面看屏幕时 Type-C 在左侧，背面看主板时在右侧。', 3.6, MUTED)
    s.image('04_integrated_standoffs', 14, 48, 89, 71.2)
    s.image('08_modular_mount_exploded', 107, 48, 89, 71.2)
    s.text(14, 126, '正面内部    /    四处长孔与铜柱支座', 3.4, TEAL, True)
    s.text(107, 126, '背面分解    /    定位键与转接板', 3.4, TEAL, True)
    s.heading(141, '所需五金')
    for i, (count, item) in enumerate([
        ('4 颗', 'M3×6 或 M3×8，平底，头径 5.5–6.0 mm，头高 ≤3 mm。先量铜柱有效牙深。'),
        ('4 颗', 'M4×8，平底低头，头径 ≤8 mm，头高 ≤2.4 mm。孔底为平面。'),
        ('4 枚', 'M4 六角螺母，DIN 934，对边 7 mm，厚 3.2 mm。由主壳背座侧面插入。'),
        ('2 颗', 'DD Pro 前端原装螺丝。安装叠厚 3.5 mm，核对原厂允许的长度与啮合。'),
    ]):
        s.text(14, 152+i*9, count, 3.6, TEAL, True)
        s.text(32, 152+i*9, item, 3.5)
    s.heading(195, '试装顺序')
    for i, line in enumerate([
        '断开电源。对照第 4–7 页，检查 126.20 × 65.65 mm 屏幕孔距和 55.65 mm 基座孔距。',
        '屏幕从底部沿导轨滑入，检查玻璃四边和连接器。遇阻先退出检查，不用螺丝硬拉。',
        '四个铜柱贴合后，用 M3 螺丝均匀固定。确认 USB 插头能完全插入，线缆无挤压。',
        '侧插螺母，对准中央定位键和 36 × 16 mm 孔阵，再从转接板后方装入四颗 M4 螺丝。',
        '核对基座原装螺丝及工具空间，试装底座。检查方向盘、拨片、快拆和线缆的完整行程。',
    ]):
        s.text(14, 206+i*8, f'0{i+1}', 3.6, TEAL, True)
        s.text(25, 206+i*8, line, 3.49)
    s.tip(246, '数字模型已经核对，未完成实物试装、振动或承载验证。',
          '若有干涉、开裂、松动或线缆受压，请停止使用并重新核对。详见硬件目录的装配说明和许可。')
    return s.pdf()


def main():
    pages = [('封面与打印比例', start()), ('切片与试配量规', printing()), ('五金与装配', fit())]
    for label, path in [
        ('A4  ·  正面孔位边距', 'a4/hole-edge-dimensions-current'),
        ('A4  ·  背面玻璃与孔位', 'a4/fit-glass-and-holes-100-percent'),
        ('A4  ·  玻璃轮廓', 'a4/fit-glass-outline-100-percent'),
        ('A4  ·  屏幕与基座孔距', 'a4/fit-templates-100-percent'),
        ('A4  ·  尺寸概览', 'a4/dimension-overview'),
        ('A3  ·  主壳', 'a3/01_monolithic_DDU_shell'),
        ('A3  ·  DD Pro 转接板', 'a3/02_base_mount_DDPro'),
        ('A3  ·  匀光板', 'a3/03_U_diffuser_1mm'),
    ]:
        pages.append((label, PdfReader(ROOT / 'drawings' / (path+'.pdf'))))
    pdf = PdfWriter()
    for n, (label, src) in enumerate(pages):
        page = src.pages[0]
        mm = sorted(round(float(x)*25.4/72) for x in [page.mediabox.width, page.mediabox.height])
        if len(src.pages) != 1 or mm != ([210,297] if n < 8 else [297,420]):
            raise ValueError('Unexpected page size in ' + label)
        pdf.add_page(page)
        pdf.add_outline_item(title=label, page_number=n)
    pdf.root_object[NameObject('/ViewerPreferences')] = DictionaryObject({
        NameObject('/PrintScaling'): NameObject('/None'),
        NameObject('/PickTrayByPDFSize'): BooleanObject(True),
    })
    pdf.add_metadata({'/Title':'Pitwall DDU · v0.29 · 3D 打印与试配', '/Author':'Pitwall DDU',
                      '/Subject':'Waveshare ESP32-S3-Touch-LCD-7 / Fanatec GT DD Pro / 仅限非商业使用'})
    DEST.parent.mkdir(exist_ok=True)
    pdf.write(DEST)
    print('Wrote', DEST.name, 'with', len(pages), 'pages')


if __name__ == '__main__':
    main()
