#!/usr/bin/env python3
"""Dimension the CURRENT hole positions; never edit or regenerate CAD geometry."""
from pathlib import Path
import argparse
import hashlib
import json
from xml.sax.saxutils import escape

import cairosvg

HERE = Path(__file__).resolve().parent
PAGE_W, PAGE_H = 297, 210
STEM = 'hole-edge-dimensions-current'


def generate():
    p = json.loads((HERE / 'parameters.json').read_text(encoding='utf-8'))
    report = json.loads((HERE / 'exports/build-report.json').read_text(encoding='utf-8'))
    assert report['parameters'] == p, 'Rebuild CAD before drawing dimensions'
    # Front view mirrors horizontal coordinates only; the base stays below.
    centers = [(-x,y) for x,y in report['lcd_hole_registration']['new_centers_rear_view_mm']]
    centers = sorted(centers, key=lambda point: (-point[1], point[0]))
    assert len(centers) == 4
    out = HERE / 'exports'
    before = {name: hashlib.sha256((out / name).read_bytes()).hexdigest()
              for name in ['01_monolithic_DDU_shell.stl',
                           '01_monolithic_DDU_shell.step']}
    iw = p['body_width'] - 2*p['wall']
    ih = p['body_height'] - 2*p['wall']
    width = p['lcd_adjustment']['slot_width_mm']
    length = width + p['lcd_adjustment']['slot_center_span_y_mm']
    cx, cy = 148.5, 90
    left, right = cx-iw/2, cx+iw/2
    top, bottom = cy-ih/2, cy+ih/2
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{PAGE_W}mm" height="{PAGE_H}mm" viewBox="0 0 {PAGE_W} {PAGE_H}">',
         '<rect width="297" height="210" fill="white"/>',
         '<g font-family="Noto Sans SC, Noto Sans CJK SC, Microsoft YaHei, sans-serif">']

    def text(x, y, value, size=3.6, color='#243440', anchor='start', bold=False, extra=''):
        s.append(f'<text x="{x:g}" y="{y:g}" font-size="{size:g}" fill="{color}" text-anchor="{anchor}" font-weight="{"bold" if bold else "normal"}" {extra}>{escape(value)}</text>')

    def line(x1, y1, x2, y2, color='#1d303d', stroke=.22, extra=''):
        s.append(f'<line x1="{x1:g}" y1="{y1:g}" x2="{x2:g}" y2="{y2:g}" stroke="{color}" stroke-width="{stroke:g}" {extra}/>')

    def arrow(x, y, dx, dy):
        # Arrow tip sits exactly on the measured endpoint.
        pts=[(x,y),(x+1.5*dx-.45*dy,y+1.5*dy+.45*dx),
             (x+1.5*dx+.45*dy,y+1.5*dy-.45*dx)]
        s.append('<polygon points="'+' '.join(f'{a:g},{b:g}' for a,b in pts)+'" fill="#1d303d"/>')

    def horizontal(x1, x2, y, value):
        line(x1,y,x2,y)
        arrow(x1,y,1,0); arrow(x2,y,-1,0)
        line(x1,y-2,x1,y+2)
        text((x1+x2)/2,y-1.6,f'{value:.2f}',3.9,anchor='middle',bold=True)

    def vertical(x, y1, y2, value, label_side):
        line(x,y1,x,y2)
        arrow(x,y1,0,1); arrow(x,y2,0,-1)
        line(x-2,y1,x+2,y1); line(x-2,y2,x+2,y2)
        tx=x+label_side*2.3; ty=(y1+y2)/2
        text(tx,ty,f'{value:.2f}',3.9,anchor='middle',bold=True,
             extra=f'transform="rotate(-90 {tx:g} {ty:g})"')

    text(12,12,'四个安装孔到边缘的距离',6.2,bold=True)
    text(12,20,f'当前 {p["revision"].split("-",1)[0]} · 正面看（屏幕朝你）· 安装脚朝下 · 单位 mm',3.8)
    text(12,26,'黑色尺寸：长孔基准中心 → 外壳内边',3.5)
    for w,h,r,fill,stroke,sw,dash in [
        (p['body_width'],p['body_height'],p['body_radius'],'#e9eef1','#8b9ba6',.28,''),
        (iw,ih,p['body_radius']-p['wall'],'white','#1d303d',.42,''),
        (p['lens_width'],p['lens_height'],p['lens_radius_assumed'],'none','#158568',.23,'stroke-dasharray="1.4,.7"')]:
        s.append(f'<rect x="{cx-w/2:g}" y="{cy-h/2:g}" width="{w:g}" height="{h:g}" rx="{r:g}" fill="{fill}" stroke="{stroke}" stroke-width="{sw:g}" {dash}/>')
    text(cx,28,'上',3.5,anchor='middle')
    usb = p['usb_side_opening']
    sign = -usb['side_sign']
    usb_x = right if sign > 0 else cx-p['body_width']/2
    usb_y = cy-usb['center_y_mm']-usb['height_y_mm']/2
    s.append(f'<rect x="{usb_x:g}" y="{usb_y:g}" width="{p["wall"]:g}" height="{usb["height_y_mm"]:g}" fill="#f8ad57" opacity=".9"/>')
    end = cx+sign*(p['body_width']/2+11)
    label_x = end+sign*2
    line(cx+sign*p['body_width']/2,97,end,97,'#bd601a',.4)
    anchor = 'start' if sign > 0 else 'end'
    text(label_x,94,'Type-C',3.6,'#ad5312',anchor,bold=True)
    text(label_x,101,'外壳开口侧',3.1,'#ad5312',anchor)
    text(cx-sign*(p['body_width']/2+6),96,'另一侧',3.4,'#6b7f8c','end' if sign>0 else 'start')

    holes = []
    for name,(x,y) in zip('ABCD',centers):
        xx,yy=cx+x,cy-y
        recess_w=p['lcd_counterbore_diameter']
        recess_h=recess_w+p['lcd_adjustment']['slot_center_span_y_mm']
        s.append(f'<rect x="{xx-recess_w/2:g}" y="{yy-recess_h/2:g}" width="{recess_w:g}" height="{recess_h:g}" rx="{recess_w/2:g}" fill="#eff5ff" stroke="#9ab7dd" stroke-width=".2"/>')
        s.append(f'<rect x="{xx-width/2:g}" y="{yy-length/2:g}" width="{width:g}" height="{length:g}" rx="{width/2:g}" fill="white" stroke="#175eab" stroke-width=".38"/>')
        side=-1 if x<0 else 1
        upper=y>0
        hdist=iw/2-abs(x)
        vdist=ih/2-abs(y)
        horizontal(left,xx,yy,hdist) if side<0 else horizontal(xx,right,yy,hdist)
        vertical(xx,top,yy,vdist,-1) if upper else vertical(xx,yy,bottom,vdist,-1)
        line(xx-3,yy,xx+3,yy,'#175eab',.18)
        line(xx,yy-3,xx,yy+3,'#175eab',.18)
        text(xx-side*7,yy+1.4,name,3.7,'#175eab','start' if side<0 else 'end',True)
        inner={k:round(v,3) for k,v in {'left':x+iw/2,'right':iw/2-x,'top':ih/2-y,'bottom':ih/2+y}.items()}
        glass={k:round(v-p['glass_xy_clearance_per_side_mm'],3) for k,v in inner.items()}
        holes.append({'id':name,'front_view_center_xy_mm':[x,y],'model_rear_center_xy_mm':[-x,y],
                      'center_to_inner_edges_mm':inner,'center_to_nominal_glass_edges_mm':glass})

    # Keep the glass-edge reference in the middle, away from the inner-edge arrows.
    s.append('<rect x="106" y="72" width="85" height="39" rx="2" fill="#f3faf7" stroke="#c7e2d7" stroke-width=".2"/>')
    glass = report['lcd_hole_registration']['glass_edge_to_hole_center_mm']
    text(cx,79,'孔中心 → 名义玻璃边',3.8,'#126b53','middle',True)
    text(cx,88,f'左 {glass["rear_right"]:.2f}     右 {glass["rear_left"]:.2f}',4.1,'#126b53','middle')
    text(cx,96,f'上 {glass["top"]:.2f}     下 {glass["bottom"]:.2f}',4.1,'#126b53','middle')
    text(cx,105,f'孔距 {p["lcd_pitch_x"]:.2f} × {p["lcd_pitch_y"]:.2f}',3.4,'#5d7770','middle')
    line(cx,153,cx,162,'#6b7f8c',.35)
    s.append(f'<polygon points="{cx-1.2},160 {cx+1.2},160 {cx},163" fill="#6b7f8c"/>')
    text(cx,169,'下／DD Pro 安装脚方向',3.6,anchor='middle')
    text(284,12,'PITWALL DDU  /  仅限非商业使用',3.1,'#5a7280',anchor='end')
    line(98.5,178,198.5,178)
    line(98.5,176.5,98.5,179.5);line(198.5,176.5,198.5,179.5)
    text(cx,184,'校准线 100 mm · PDF 按 100% 打印',3.2,anchor='middle')
    text(12,189,'尺寸从长孔基准中心起算。通孔边缘与螺丝头凹槽边缘均不作基准。',3.2)
    text(12,195,f'灰色：外壳外边　黑色：内边　绿色虚线：名义玻璃边（{p["lens_width"]:.2f} × {p["lens_height"]:.2f} mm）',3.2)
    text(12,201,'尺寸对应当前版本模型；具体边距与上下定位仍需实物试配核对。',3.2,'#98602a')
    s.extend(['</g>','</svg>'])
    svg='\n'.join(s)
    (out/(STEM+'.svg')).write_text(svg,encoding='utf-8')
    cairosvg.svg2pdf(bytestring=svg.encode(),write_to=str(out/(STEM+'.pdf')))
    cairosvg.svg2png(bytestring=svg.encode(),write_to=str(out/(STEM+'.png')),output_width=2376,output_height=1680)
    metadata={'revision':p['revision'],'view':'front orthographic, screen facing observer, DD Pro mount below',
              'transform_from_model_rear':'front X = -rear X, front Y = rear Y',
              'case_TypeC_window_side':'right' if sign>0 else 'left',
              'measurement':'nominal slot center to edge, not slot boundary',
              'page_mm':[PAGE_W,PAGE_H],'holes':holes,'CAD_sha256':before,
              'physical_fit_verified':False}
    for name,digest in before.items():assert hashlib.sha256((out/name).read_bytes()).hexdigest()==digest
    (out/(STEM+'.json')).write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(out/(STEM+'.png'),flush=True)


def show():
    # A native Qt window draws the mm-based SVG at monitor-reported 1:1 scale.
    # This is not a browser view and does not rescale any model files.
    import sys
    from PySide6.QtCore import QRectF, QTimer
    from PySide6.QtGui import QPainter, QColor
    from PySide6.QtSvg import QSvgRenderer
    from PySide6.QtWidgets import QApplication, QWidget

    app=QApplication(sys.argv[:1])

    class Sheet(QWidget):
        def __init__(self):
            super().__init__()
            self.setWindowTitle('Pitwall 当前孔位边距标注 · 正面 · 按显示器尺寸 1:1')
            self.svg=QSvgRenderer(str(HERE/'exports'/(STEM+'.svg')))
            screen=app.primaryScreen();size=screen.physicalSize();pixels=screen.geometry()
            self.ppmx=pixels.width()/size.width();self.ppmy=pixels.height()/size.height()
            self.resize(round(PAGE_W*self.ppmx)+32,round(PAGE_H*self.ppmy)+32)
            self.move(screen.availableGeometry().center()-self.rect().center())
        def paintEvent(self,event):
            painter=QPainter(self);painter.fillRect(self.rect(),QColor('#dce4e9'))
            painter.setRenderHint(QPainter.Antialiasing)
            w=PAGE_W*self.ppmx;h=PAGE_H*self.ppmy
            self.svg.render(painter,QRectF((self.width()-w)/2,(self.height()-h)/2,w,h))

    window=Sheet();window.show()
    def capture():
        window.grab().save(str(HERE/'exports'/(STEM+'-desktop.png')))
        screen=window.windowHandle().screen();dpr=screen.devicePixelRatio()
        scale={'monitor':screen.name(),'drawing_page_mm':[PAGE_W,PAGE_H],
               'display_100mm_pixels_xy':[100*window.ppmx*dpr,100*window.ppmy*dpr],
               'calibration':'monitor-reported physical size; verify 100 mm line with a real ruler'}
        (HERE/'exports'/(STEM+'-desktop-scale.json')).write_text(json.dumps(scale,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    QTimer.singleShot(1000,capture)
    sys.exit(app.exec())


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--show',action='store_true');args=parser.parse_args()
    generate()
    if args.show:show()
