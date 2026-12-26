#!/usr/bin/env python3
"""Generate A3 v0.29 CNC/machining engineering drawings (PDF + layered 1:1 DXF + PNG preview)
from the exported v0.29 STEP models using OCP exact HLRBRep projection and cross-sections."""
from pathlib import Path
from xml.sax.saxutils import escape
import json
import math

import cadquery as cq
import cairosvg
import ezdxf
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepLib import BRepLib
from OCP.GCPnts import GCPnts_QuasiUniformDeflection
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
from OCP.HLRAlgo import HLRAlgo_Projector
from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape
from OCP.TopAbs import TopAbs_EDGE
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

HERE = Path(__file__).resolve().parent
EXP = HERE / 'exports'
OUT = EXP / 'cnc_drawings'

PAGE_W, PAGE_H = 420.0, 297.0  # A3 Landscape (mm)


def project_hlr(shape_val, view_dir, up_dir, deflection=0.06):
    """Project an OCCT TopoDS_Shape along view_dir (pointing toward viewer) with up_dir as +Y."""
    vx, vy, vz = view_dir
    ux, uy, uz = up_dir
    # Orthonormal right-handed frame: X = up x view_dir, Y = view_dir x X
    xx = uy * vz - uz * vy
    xy = uz * vx - ux * vz
    xz = ux * vy - uy * vx
    ax2 = gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(vx, vy, vz), gp_Dir(xx, xy, xz))
    hlr = HLRBRep_Algo()
    hlr.Add(shape_val.wrapped)
    hlr.Projector(HLRAlgo_Projector(ax2))
    hlr.Update()
    hlr.Hide()
    h2s = HLRBRep_HLRToShape(hlr)

    def extract(comp):
        lines = []
        if comp.IsNull():
            return lines
        exp = TopExp_Explorer(comp, TopAbs_EDGE)
        while exp.More():
            e = TopoDS.Edge_s(exp.Current())
            BRepLib.BuildCurve3d_s(e)
            c = BRepAdaptor_Curve(e)
            disc = GCPnts_QuasiUniformDeflection(c, deflection)
            if disc.IsDone() and disc.NbPoints() >= 2:
                pts = []
                for i in range(1, disc.NbPoints() + 1):
                    pt = c.Value(disc.Parameter(i))
                    pts.append((pt.X(), pt.Y()))
                lines.append(pts)
            exp.Next()
        return lines

    vis = extract(h2s.VCompound()) + extract(h2s.OutLineVCompound())
    hid = extract(h2s.HCompound()) + extract(h2s.OutLineHCompound())
    return vis, hid


def bounds_of(polylines):
    xs = [x for pl in polylines for x, _ in pl]
    ys = [y for pl in polylines for _, y in pl]
    return min(xs), max(xs), min(ys), max(ys)


class Sheet:
    """Simultaneously builds an A3 vector SVG/PDF engineering drawing and a 1:1 mm layered DXF."""

    def __init__(self, part_code, title_cn, title_en, material, tolerance, scale_text, revision, dfm_badge=None):
        self.part_code = part_code
        self.title_cn = title_cn
        self.title_en = title_en
        self.material = material
        self.tolerance = tolerance
        self.scale_text = scale_text
        self.revision = revision
        self.dfm_badge = dfm_badge

        self.svg = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{PAGE_W:g}mm" height="{PAGE_H:g}mm" viewBox="0 0 {PAGE_W:g} {PAGE_H:g}">',
            f'<rect width="{PAGE_W:g}" height="{PAGE_H:g}" fill="white"/>',
            '<g font-family="Noto Sans SC, Noto Sans CJK SC, Microsoft YaHei, sans-serif">',
        ]
        # DXF in true 1:1 mm units (modelspace views laid out cleanly in mm)
        self.dxf = ezdxf.new('R2010')
        self.dxf.units = 4  # mm
        self.msp = self.dxf.modelspace()
        for lname, color, ltype in [
            ('OUTLINE', 7, 'CONTINUOUS'),
            ('HIDDEN', 8, 'DASHED'),
            ('SECTION', 1, 'CONTINUOUS'),
            ('CENTER', 3, 'CENTER'),
            ('DIM', 5, 'CONTINUOUS'),
            ('TEXT', 7, 'CONTINUOUS'),
        ]:
            if ltype != 'CONTINUOUS' and ltype not in self.dxf.linetypes:
                if ltype == 'DASHED':
                    self.dxf.linetypes.add('DASHED', pattern=[0.6, 0.4, -0.2])
                elif ltype == 'CENTER':
                    self.dxf.linetypes.add('CENTER', pattern=[1.2, 0.8, -0.15, 0.1, -0.15])
            self.dxf.layers.add(lname, color=color, linetype=ltype)

        self._draw_frame()

    def _draw_frame(self):
        # Outer A3 trim & inner GB/T drawing border (left 20 mm binding margin, others 8 mm)
        self.rect(8, 8, PAGE_W - 16, PAGE_H - 16, '#1a2a36', 0.45)
        self.rect(10, 10, PAGE_W - 20, PAGE_H - 20, '#1a2a36', 0.20)
        # Title block bottom-right (150 x 44 mm)
        tx, ty, tw, th = PAGE_W - 160, PAGE_H - 54, 150, 44
        self.rect(tx, ty, tw, th, '#1a2a36', 0.40, fill='#f7fafb')
        self.line(tx, ty + 14, tx + tw, ty + 14, '#1a2a36', 0.25)
        self.line(tx, ty + 24, tx + tw, ty + 24, '#1a2a36', 0.25)
        self.line(tx, ty + 34, tx + tw, ty + 34, '#1a2a36', 0.25)
        self.line(tx + 82, ty + 14, tx + 82, ty + th, '#1a2a36', 0.25)
        self.line(tx + 116, ty + 24, tx + 116, ty + th, '#1a2a36', 0.25)

        self.text(tx + 3, ty + 6.2, self.title_cn, 4.4, '#10202b', bold=True)
        self.text(tx + 3, ty + 11.4, f'{self.part_code} · {self.title_en}', 2.6, '#48606e')
        self.text(tx + 3, ty + 18.2, '材料 / Material', 2.2, '#5a7280')
        self.text(tx + 3, ty + 22.3, self.material, 2.8, '#10202b', bold=True)
        self.text(tx + 84, ty + 18.2, '未注公差 / General Tol.', 2.2, '#5a7280')
        self.text(tx + 84, ty + 22.3, self.tolerance, 2.8, '#10202b', bold=True)

        self.text(tx + 3, ty + 28.0, '图号 / Rev', 2.2, '#5a7280')
        self.text(tx + 3, ty + 32.2, self.revision, 2.7, '#10202b')
        self.text(tx + 84, ty + 28.0, '比例 / Scale', 2.2, '#5a7280')
        self.text(tx + 84, ty + 32.2, self.scale_text, 2.8, '#10202b', bold=True)
        self.text(tx + 118, ty + 28.0, '单位 / Unit', 2.2, '#5a7280')
        self.text(tx + 118, ty + 32.2, 'mm (GB/T)', 2.7, '#10202b', bold=True)

        self.text(tx + 3, ty + 38.0, 'PITWALL DDU   /   非商业使用   NON-COMMERCIAL ONLY', 2.4, '#364d59')
        self.text(tx + 3, ty + 42.0, 'DXF 图档为 1:1 真实毫米比例 · 以配套 STEP 三维数模为最终基准', 2.2, '#5a7280')
        self.text(tx + 84, ty + 38.0, '视角 / Proj.', 2.2, '#5a7280')
        self.text(tx + 84, ty + 42.0, '正交视图', 2.6, '#10202b')
        self.text(tx + 118, ty + 38.0, '幅面 / Size', 2.2, '#5a7280')
        self.text(tx + 118, ty + 42.0, 'A3 (420×297)', 2.6, '#10202b')

        if self.dfm_badge:
            color, bg, label = self.dfm_badge
            self.rect(14, 13.5, 165, 8.5, color, 0.35, fill=bg)
            self.text(17, 19.2, label, 2.85, color, bold=True)

    def rect(self, x, y, w, h, stroke, sw=0.25, fill='none', dash=''):
        extra = f' stroke-dasharray="{dash}"' if dash else ''
        self.svg.append(f'<rect x="{x:.3f}" y="{y:.3f}" width="{w:.3f}" height="{h:.3f}" fill="{fill}" stroke="{stroke}" stroke-width="{sw:g}"{extra}/>')

    def line(self, x1, y1, x2, y2, stroke='#1a2a36', sw=0.22, dash=''):
        extra = f' stroke-dasharray="{dash}"' if dash else ''
        self.svg.append(f'<line x1="{x1:.3f}" y1="{y1:.3f}" x2="{x2:.3f}" y2="{y2:.3f}" stroke="{stroke}" stroke-width="{sw:g}"{extra}/>')

    def text(self, x, y, txt, size=3.0, color='#1a2a36', anchor='start', bold=False, rotate=0):
        rot = f' transform="rotate({rotate:g} {x:.3f} {y:.3f})"' if rotate else ''
        wt = 'bold' if bold else 'normal'
        self.svg.append(f'<text x="{x:.3f}" y="{y:.3f}" font-size="{size:g}" fill="{color}" text-anchor="{anchor}" font-weight="{wt}"{rot}>{escape(txt)}</text>')

    def arrow(self, x, y, dx, dy, color='#0f4c81'):
        pts = [(x, y), (x + 1.8 * dx - 0.5 * dy, y + 1.8 * dy + 0.5 * dx), (x + 1.8 * dx + 0.5 * dy, y + 1.8 * dy - 0.5 * dx)]
        pstr = ' '.join(f'{a:.3f},{b:.3f}' for a, b in pts)
        self.svg.append(f'<polygon points="{pstr}" fill="{color}"/>')

    def place_view(self, vis, hid, cx, cy, scale, label, dxf_offset=(0, 0), is_section=False, show_hidden=True, label_dy=7.5):
        """Draw projected polylines centered around their own bbox at SVG (cx, cy) with scale,
        and also emit true 1:1 mm geometry into the DXF at dxf_offset."""
        x0, x1, y0, y1 = bounds_of(vis)
        mx, my = (x0 + x1) / 2.0, (y0 + y1) / 2.0

        def map_svg(px, py):
            return cx + (px - mx) * scale, cy - (py - my) * scale

        def map_dxf(px, py):
            return dxf_offset[0] + (px - mx), dxf_offset[1] + (py - my)

        # Hidden lines first
        if show_hidden and hid:
            for pl in hid:
                d = 'M' + ' L'.join(f'{map_svg(px, py)[0]:.3f},{map_svg(px, py)[1]:.3f}' for px, py in pl)
                self.svg.append(f'<path d="{d}" fill="none" stroke="#8ea1ad" stroke-width="0.16" stroke-dasharray="1.1,0.7"/>')
                self.msp.add_lwpolyline([map_dxf(px, py) for px, py in pl], dxfattribs={'layer': 'HIDDEN'})

        # Visible outlines (or section cut bold)
        stroke_col = '#9e1c20' if is_section else '#10202b'
        stroke_w = 0.42 if is_section else 0.32
        layer = 'SECTION' if is_section else 'OUTLINE'
        for pl in vis:
            d = 'M' + ' L'.join(f'{map_svg(px, py)[0]:.3f},{map_svg(px, py)[1]:.3f}' for px, py in pl)
            self.svg.append(f'<path d="{d}" fill="none" stroke="{stroke_col}" stroke-width="{stroke_w:g}" stroke-linecap="round" stroke-linejoin="round"/>')
            self.msp.add_lwpolyline([map_dxf(px, py) for px, py in pl], dxfattribs={'layer': layer})

        # Label below view
        half_h = (y1 - y0) * scale / 2.0
        self.text(cx, cy + half_h + label_dy, label, 3.2, '#10202b', anchor='middle', bold=True)
        self.msp.add_text(label, height=4.0, dxfattribs={'layer': 'TEXT'}).set_placement((dxf_offset[0], dxf_offset[1] - (y1 - y0) / 2.0 - 9.0))
        return {'mx': mx, 'my': my, 'x0': x0, 'x1': x1, 'y0': y0, 'y1': y1, 'cx': cx, 'cy': cy, 'scale': scale, 'map_svg': map_svg}

    def dim_h(self, view, x_a, x_b, y_ref, y_offset_mm, text_val, tol=''):
        """Horizontal dimension in view coordinates (y_offset_mm in SVG paper mm; negative = above, positive = below)."""
        sx1, sy1 = view['map_svg'](x_a, y_ref)
        sx2, sy2 = view['map_svg'](x_b, y_ref)
        if sx1 > sx2:
            sx1, sx2 = sx2, sx1
        y_dim = sy1 + y_offset_mm
        sign = 1 if y_offset_mm > 0 else -1
        # Extension lines
        self.line(sx1, sy1 + sign * 1.0, sx1, y_dim + sign * 1.5, '#0f4c81', 0.16)
        self.line(sx2, sy2 + sign * 1.0, sx2, y_dim + sign * 1.5, '#0f4c81', 0.16)
        # Dimension line & arrows
        self.line(sx1, y_dim, sx2, y_dim, '#0f4c81', 0.22)
        self.arrow(sx1, y_dim, 1, 0)
        self.arrow(sx2, y_dim, -1, 0)
        label = f'{text_val} {tol}'.strip()
        self.text((sx1 + sx2) / 2.0, y_dim - 1.2, label, 2.8, '#0f4c81', anchor='middle', bold=True)

    def dim_v(self, view, y_a, y_b, x_ref, x_offset_mm, text_val, tol=''):
        """Vertical dimension in view coordinates (x_offset_mm in SVG paper mm; negative = left, positive = right)."""
        sx1, sy1 = view['map_svg'](x_ref, y_a)
        sx2, sy2 = view['map_svg'](x_ref, y_b)
        if sy1 > sy2:
            sy1, sy2 = sy2, sy1
        x_dim = sx1 + x_offset_mm
        sign = 1 if x_offset_mm > 0 else -1
        self.line(sx1 + sign * 1.0, sy1, x_dim + sign * 1.5, sy1, '#0f4c81', 0.16)
        self.line(sx2 + sign * 1.0, sy2, x_dim + sign * 1.5, sy2, '#0f4c81', 0.16)
        self.line(x_dim, sy1, x_dim, sy2, '#0f4c81', 0.22)
        self.arrow(x_dim, sy1, 0, 1)
        self.arrow(x_dim, sy2, 0, -1)
        label = f'{text_val} {tol}'.strip()
        tx = x_dim - 1.3 if sign < 0 else x_dim + 3.2
        self.text(tx, (sy1 + sy2) / 2.0, label, 2.8, '#0f4c81', anchor='middle', bold=True, rotate=-90)

    def callout(self, view, px, py, dx_mm, dy_mm, lines, align='start', color='#0f4c81'):
        """Leader callout from view coordinate (px, py) to paper offset (dx_mm, dy_mm)."""
        sx, sy = view['map_svg'](px, py)
        ex, ey = sx + dx_mm, sy + dy_mm
        self.svg.append(f'<circle cx="{sx:.3f}" cy="{sy:.3f}" r="0.6" fill="{color}"/>')
        self.line(sx, sy, ex, ey, color, 0.22)
        shelf = 12.0 if align == 'start' else -12.0
        self.line(ex, ey, ex + shelf, ey, color, 0.22)
        tx = ex + (1.2 if align == 'start' else -1.2)
        for i, ln in enumerate(lines):
            self.text(tx, ey - 1.0 + i * 3.5, ln, 2.55, color, anchor=align, bold=(i == 0))

    def notes_box(self, x, y, w, h, heading, bullets, border='#1a2a36', bg='#fbfcfd', heading_col='#10202b'):
        self.rect(x, y, w, h, border, 0.30, fill=bg)
        self.text(x + 3.0, y + 5.2, heading, 3.1, heading_col, bold=True)
        self.line(x + 2.5, y + 6.8, x + w - 2.5, y + 6.8, border, 0.18)
        for i, b in enumerate(bullets):
            self.text(x + 3.0, y + 11.0 + i * 4.2, b, 2.45, '#1e303c')

    def save(self, stem):
        self.svg.append('</g></svg>')
        svg_str = '\n'.join(self.svg)
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / f'{stem}.svg').write_text(svg_str,encoding='utf-8')
        cairosvg.svg2pdf(bytestring=svg_str.encode(), write_to=str(OUT / f'{stem}.pdf'))
        cairosvg.svg2png(bytestring=svg_str.encode(), write_to=str(OUT / f'{stem}.png'), output_width=2400)
        self.dxf.saveas(OUT / f'{stem}.dxf')
        print(f'Exported: {OUT / stem}.pdf / .dxf / .png', flush=True)


def build_adapter_drawing(p, r):
    """Sheet 1: 02_base_mount_DDPro — 3-axis CNC reference (6061-T6 aluminum or POM)."""
    raw = cq.importers.importStep(str(EXP / '02_base_mount_DDPro.step'))
    # Shift to local frame centered on hub X=0, DD Pro mount holes at Y=0, front face Z=0
    adapter = raw.translate((0, -p['mount_hole_y_mm'], -p['neck_front_z_mm']))
    um = p['universal_mount_interface']
    hub_y = p['screen_center_y_mm'] + um['hub_center_y_mm'] - p['mount_hole_y_mm']  # +55.596 mm above DD Pro holes

    # Views: Front (facing shell, view_dir=(0,0,-1)), Rear (facing DD Pro, view_dir=(0,0,1)), Right side (1,0,0)
    v_front, h_front = project_hlr(adapter.val(), (0, 0, -1), (0, 1, 0))
    v_rear, h_rear = project_hlr(adapter.val(), (0, 0, 1), (0, 1, 0))
    v_side, h_side = project_hlr(adapter.val(), (1, 0, 0), (0, 1, 0))
    # Vertical section through X = +18.0 mm (M4 counterbore + plate) and horizontal section at Y = 0 (DD Pro counterbore + 1mm pad)
    sl_m4 = adapter.intersect(cq.Workplane('XY', origin=(18.0, 40.0, -5)).box(0.04, 130, 20, centered=(True, True, False)))
    v_sec_m4, _ = project_hlr(sl_m4.val(), (1, 0, 0), (0, 1, 0))
    sl_dd = adapter.intersect(cq.Workplane('XY', origin=(0, 0, -5)).box(110, 0.04, 20, centered=(True, True, False)))
    v_sec_dd, _ = project_hlr(sl_dd.val(), (0, -1, 0), (0, 0, 1))

    sh = Sheet(
        part_code='02_base_mount_DDPro',
        title_cn='DD Pro 可换底座转接板 CNC 加工工程图',
        title_en='Replaceable DD Pro Base Adapter (Universal 36x16 4xM4)',
        material='6061-T6 铝合金（喷砂阳极黑）或 POM 黑赛钢',
        tolerance='建议 ±0.10 mm',
        scale_text='1.32 : 1 (A3)',
        revision=p['revision'],
        dfm_badge=('#0e6b4e', '#eaf8f2', '转接板  /  双面加工参考 · 定位槽内圆角 R2.65 mm · 试配后确定最终公差'),
    )
    sc = 1.32
    vf = sh.place_view(v_front, h_front, 108, 114, sc, '正面视图（朝向 DDU 主壳贴合面）', dxf_offset=(0, 0), label_dy=23.5)
    vr = sh.place_view(v_rear, h_rear, 246, 114, sc, '背面视图（朝向 DD Pro 基座面）', dxf_offset=(125, 0), label_dy=23.5)
    vs = sh.place_view(v_side, h_side, 355, 114, sc, '右视图', dxf_offset=(220, 0), label_dy=17.0)
    vsm = sh.place_view(v_sec_m4, [], 388, 114, sc, 'A-A 剖视 (X=18)', dxf_offset=(255, 0), is_section=True, show_hidden=False, label_dy=17.0)
    vsd = sh.place_view(v_sec_dd, [], 150, 224, 1.75, 'B-B 水平剖视（1.75:1，DD Pro 双孔 Y=0，显示 Ø11×2.5 沉孔 + Ø14×1.0 接触垫）', dxf_offset=(0, -85), is_section=True, show_hidden=False, label_dy=11.0)

    # Dimensions on Front view (view_dir=(0,0,-1) => projected X = -world_X, projected Y = world_Y)
    sh.dim_h(vf, -44.45, 44.45, vf['y0'], 15.5, '88.90')
    sh.dim_h(vf, -27.825, 27.825, vf['y0'], 7.5, '55.65', '±0.05')
    sh.dim_h(vf, -26.0, 26.0, vf['y1'], -8.0, '52.00')
    sh.dim_h(vf, -18.0, 18.0, vf['y1'], -16.5, '36.00', '±0.05')
    sh.dim_h(vf, -17.0, 17.0, 26.0, 0.0, '34.00')
    sh.dim_v(vf, vf['y0'], vf['y1'], vf['x0'], -11.0, '82.29')
    sh.dim_v(vf, 0.0, hub_y, vf['x0'], -21.0, f'{hub_y:.2f}', '±0.10')
    sh.dim_v(vf, hub_y - 15.0, hub_y + 15.0, vf['x1'], 18.0, '30.00')
    sh.dim_v(vf, hub_y - 8.0, hub_y + 8.0, vf['x1'], 8.0, '16.00', '±0.05')

    sh.callout(vf, 0.0, hub_y, -46, -24, ['中央防旋定位凹槽（正面铣槽）', '20.30(+0.10/0) × 10.30(+0.10/0)', '深 1.45 ±0.05 · 四角 R2.65'], align='end')
    sh.callout(vf, 27.825, 0.0, -20, -14, ['2× DD Pro 安装孔', '通孔 Ø7.0 (+0.15/0)', '正面沉孔 Ø11.0 × 深 2.50'], align='end')

    # Dimensions on Rear view (view_dir=(0,0,1) => projected X = world_X, projected Y = world_Y)
    sh.callout(vr, 18.0, hub_y + 8.0, 14, -22, ['4× M4 紧固孔（背面沉孔）', '通孔 Ø4.4 (+0.10/0)', '背面平底沉孔 Ø8.2 × 深 2.50', '实锁底厚 2.50 ±0.05'], align='start')
    sh.callout(vr, 27.825, 0.0, 16, 18, ['2× 一体接触凸台（背面）', 'Ø14.0 × 高 1.00 ±0.05', '总夹紧厚 2.5+1.0 = 3.50 mm'], align='start')

    # Thickness dimensions on Side view
    sh.dim_h(vs, -6.0, 0.0, vs['y1'], -11.0, '6.00', '(总厚)')
    sh.dim_h(vs, -5.0, 0.0, vs['y0'], 8.5, '5.00', '±0.05')

    # B-B section dimensions
    sh.dim_v(vsd, 0.0, 5.0, vsd['x0'], -10.0, '5.00')
    sh.dim_v(vsd, 5.0, 6.0, vsd['x1'], 10.0, '1.00')
    sh.dim_v(vsd, 0.0, 2.5, vsd['x1'], 22.0, '2.50 (底厚)')

    sh.notes_box(
        14, 248, 238, 37,
        '转接板加工参考 · 使用量规核实基座孔位',
        [
            '1. 推荐材质：6061-T6 铝合金（180目喷砂 + 阳极氧化亚光黑，约 66 g）或黑色 POM 赛钢（约 34 g）；不需攻丝，全为光孔/沉孔。',
            '2. 装夹与刀具：标准三轴 CNC 正反两面装夹即可成型，零倒扣；中央定位槽内圆角 R2.65 mm，常规 Ø4–Ø5 立铣刀直接清角。',
            '3. 关键尺寸公差：孔距 36.00×16.00、55.65 控制 ±0.05 mm；定位槽 20.30×10.30 控制 +0.10/0 mm（与主壳 20.0×10.0 键单边间隙 0.15 mm）。',
            '4. 表面与毛刺：全部锐边倒角 C0.2–0.3 去毛刺，表面粗糙度 Ra 1.6；配合五金为 4× M4×8 螺丝 + 2× DD Pro 原装基座螺丝。',
            '5. 用于 v0.29 主壳。实体体积约 24.33 cm³，建议毛坯尺寸 ≥ 92 × 86 × 8 mm。先核实基座螺纹和螺丝有效长度。',
        ],
    )
    sh.save('02_base_mount_DDPro')


def build_diffuser_drawing(p, r):
    """Sheet 3: 03_U_diffuser_1mm — planar cutting reference."""
    diff = cq.importers.importStep(str(EXP / '03_U_diffuser_reference.step'))
    dbb = diff.val().BoundingBox()
    diff_flat = diff.translate((0, 0, -dbb.zmin))  # Z in [0, 1.0]
    v_front, _ = project_hlr(diff_flat.val(), (0, 0, -1), (0, 1, 0))
    v_side, _ = project_hlr(diff_flat.val(), (1, 0, 0), (0, 1, 0))
    x0, x1, y0, y1 = bounds_of(v_front)
    w_tot, h_tot = x1 - x0, y1 - y0
    ls = r['integrated_led_summary']
    led = p['integrated_led']
    # Exact inner cutout bounds
    ol = led['rabbet_outer_lip_mm']; il = led['rabbet_inner_lip_mm']; rxy = led['rabbet_xy_clearance_mm']
    bevel = led['inner_bevel_mm']; slope = bevel / led['lamp_depth_mm']
    top_ov = led['user_top_black_border_mm'] - led['active_edge_margin_mm'] - led['settle_allowance_mm']
    side_ov = led['user_side_black_border_mm'] - led['active_edge_margin_mm'] - led['settle_allowance_mm']
    lamp_bot = p['lens_height'] / 2 - top_ov
    side_in = p['lens_width'] / 2 - side_ov
    in_half_x = side_in + slope * led['lamp_depth_mm'] + il + rxy
    in_top_y = lamp_bot + slope * led['lamp_depth_mm'] + il + rxy
    side_bar_w = (w_tot / 2.0) - in_half_x
    top_bar_h = y1 - in_top_y

    sh = Sheet(
        part_code='03_U_diffuser_outline_1mm',
        title_cn='1 mm 倒 U 型光学匀光盖板 CNC / 激光切割工程图',
        title_en='1.0 mm Flush Recessed Milky Acrylic Optical Diffuser',
        material='1.0 mm 乳白透光亚克力 (PMMA, 透光率 45–60%) / PC',
        tolerance='±0.10 mm',
        scale_text='1.12 : 1 (A3)',
        revision=p['revision'],
        dfm_badge=('#0e6b4e', '#eaf8f2', '1.0 mm 板材  /  下料仅使用 03_U_diffuser_outline_1mm.dxf · 单位 mm'),
    )
    sc = 1.12
    vf = sh.place_view(v_front, [], 156, 122, sc, '正面轮廓视图（1:1 切割轮廓以 03_U_diffuser_outline_1mm.dxf 为准）', dxf_offset=(0, 0), show_hidden=False, label_dy=24.0)
    vs = sh.place_view(v_side, [], 334, 122, sc, '右视图（板厚 1.00 mm）', dxf_offset=(140, 0), show_hidden=False, label_dy=24.0)

    sh.dim_h(vf, x0, x1, y1, -13.0, f'{w_tot:.2f}', '±0.10')
    sh.dim_h(vf, -in_half_x, in_half_x, y0, 11.0, f'{2 * in_half_x:.2f}', '±0.10')
    sh.dim_h(vf, x0, -in_half_x, y0, 17.5, f'{side_bar_w:.2f}', '(侧臂)')
    sh.dim_v(vf, y0, y1, x0, -14.0, f'{h_tot:.2f}', '±0.10')
    sh.dim_v(vf, in_top_y, y1, x1, 12.0, f'{top_bar_h:.2f}', '(顶臂宽)')
    sh.dim_v(vf, y0, in_top_y, in_half_x, -12.0, f'{in_top_y - y0:.2f}')

    sh.callout(vf, x0 + 3.0, y1 - 3.0, 16, -24, ['外上圆角 R9.60 × 2'], align='start')
    sh.callout(vf, -in_half_x + 1.0, in_top_y - 1.0, 18, 18, ['内上圆角 R2.40 × 2', 'CNC 精雕建议 Ø2–Ø3 铣刀'], align='start')
    sh.callout(vf, x1 - 1.0, y0 + 1.0, 16, 14, ['底端外圆角 R1.60 × 2', '两处底端内角为直角'], align='start')

    sh.dim_h(vs, -1.0, 0.0, vs['y1'], -12.0, '1.00', '±0.10')

    sh.notes_box(
        14, 240, 238, 45,
        '光学盖板 CNC 精雕 / 激光切割技术要求',
        [
            '1. 材质：1.00 ±0.10 mm 厚度乳白半透亚克力（PMMA，推荐透光率 45–60%，兼顾亮度和柔光消灯珠颗粒子感）或乳白扩散 PC 片。',
            '2. 工艺建议：根据材料选择适用的切割方式，先试切样片并评估边缘质量。切缝补偿后检查外轮廓 ±0.10 mm。',
            '3. 装配间隙：已按主壳 1.20 mm 深嵌入式沉台四周单边预留 0.20 mm 落位间隙，含胶层总厚度按 1.20 mm 试配，禁止放大轮廓。',
            '4. 包装要求：保留板材双面保护膜，装配时揭除；边缘轻去毛刺，勿做火焰抛光防尺寸变形。',
            '5. 直接下料文件：使用 03_U_diffuser_outline_1mm.dxf（Z=0 闭合单轮廓，mm 单位，比例 100%）。',
        ],
    )
    sh.save('03_U_diffuser_1mm')


def build_shell_drawing(p, r):
    """Sheet 2: 01_monolithic_DDU_shell — complete multi-view + exact XZ/YZ cross-sections + CNC DFM callout."""
    raw = cq.importers.importStep(str(EXP / '01_monolithic_DDU_shell.step'))
    local = raw.translate((0, -p['screen_center_y_mm'], -p['screen_front_z_mm']))
    um = p['universal_mount_interface']
    pod = p['stepped_pod']
    hy20 = pod['hy20_plug_corridor']

    # Orthographic views
    v_front, h_front = project_hlr(local.val(), (0, 0, -1), (0, 1, 0), deflection=0.10)
    v_rear, h_rear = project_hlr(local.val(), (0, 0, 1), (0, 1, 0), deflection=0.10)
    v_side, h_side = project_hlr(local.val(), (1, 0, 0), (0, 1, 0), deflection=0.10)

    # Exact A-A horizontal cross-section at Y = -2.0 mm (shows LED trough, glass slot, pod wall, HY2.0 corridor, 4xM4 hub & nut pocket, USB window!)
    sl_aa = local.intersect(cq.Workplane('XY', origin=(0, -2.0, -10)).box(240, 0.04, 60, centered=(True, True, False)))
    v_aa, _ = project_hlr(sl_aa.val(), (0, -1, 0), (0, 0, 1), deflection=0.08)

    # Exact B-B vertical cross-section at X = -64.63 mm (through left M3 brass seat, 3.0 mm bottom chin, top LED trough!)
    x_left_m3 = r['lcd_hole_center_x'] - p['lcd_pitch_x'] / 2.0
    sl_bb = local.intersect(cq.Workplane('XY', origin=(x_left_m3, 0, -10)).box(0.04, 150, 60, centered=(True, True, False)))
    v_bb, _ = project_hlr(sl_bb.val(), (1, 0, 0), (0, 1, 0), deflection=0.08)

    sh = Sheet(
        part_code='01_monolithic_DDU_shell',
        title_cn='一体带灯主体外壳 总尺寸与剖面工程图（含 CNC 工艺评估）',
        title_en='Monolithic LED DDU Shell (v0.29 Reference & Section Drawing)',
        material='SLS 尼龙 / SLA 工程树脂 / PETG（CNC 需拆两片式）',
        tolerance='建议 ±0.15 mm',
        scale_text='0.60 : 1 (A3)',
        revision=p['revision'],
        dfm_badge=('#a63603', '#fff5eb', 'CNC 工艺提示：本件为 3D 打印一体版，含 3 处内部倒扣（见左下说明），全金属 CNC 加工须拆分为【前框 + 后壳】两件'),
    )
    sc = 0.60
    vf = sh.place_view(v_front, h_front, 84, 76, sc, '正视图（正面灯槽与 3.0 mm 加厚下挡条）', dxf_offset=(0, 0), show_hidden=False, label_dy=10.0)
    vr = sh.place_view(v_rear, h_rear, 240, 76, sc, '后视图（4×M3 孔槽 + 4×M4 座 + HY2.0 插头槽）', dxf_offset=(240, 0), show_hidden=False, label_dy=15.0)
    vs = sh.place_view(v_side, h_side, 360, 76, sc, '右视图（Type-C 窗）', dxf_offset=(410, 0), show_hidden=True, label_dy=15.0)

    # Exact cross-sections along lower-middle row
    vaa = sh.place_view(v_aa, [], 132, 174, 0.80, 'A-A 水平剖视 (0.80:1, Y = -2.0 mm)  /  前灯槽 / 玻璃槽 / 21.0 主板舱 / 26.2 HY2.0 槽 / 4×M4 螺母槽', dxf_offset=(0, -110), is_section=True, show_hidden=False, label_dy=10.0)
    vbb = sh.place_view(v_bb, [], 332, 178, 0.76, 'B-B 竖直剖视 (0.76:1, X = -64.63 mm)  /  3.0 下挡条 / 16.5 铜柱 / M3 沉孔', dxf_offset=(240, -110), is_section=True, show_hidden=False, label_dy=10.0)

    # Key Front dimensions
    sh.dim_h(vf, vf['x0'], vf['x1'], vf['y1'], -8.5, f'{p["body_width"]:.2f}')
    sh.dim_v(vf, vf['y0'], vf['y1'], vf['x0'], -9.0, f'{p["body_top_y"] - p["body_bottom_y"]:.2f}')
    sh.callout(vf, -40.0, -51.5, -14, 19, ['加厚内退下挡条', '厚 3.00 mm (Z=-3.5~-0.5)', '后方 Z≥0 全开放底滑'], align='end')

    # Key Rear dimensions
    hx = r['lcd_hole_center_x']; hy = r['lcd_hole_center_y']
    px = p['lcd_pitch_x'] / 2.0; py = p['lcd_pitch_y'] / 2.0
    sh.dim_h(vr, hx - px, hx + px, vr['y1'], -9.0, '126.20', '±0.10')
    sh.dim_v(vr, hy - py, hy + py, vr['x1'], 9.0, '65.65', '±0.10')
    sh.dim_h(vr, -18.0, 18.0, vr['y0'], 7.5, '36.00', '±0.05')
    sh.callout(vr, hy20['center_x_mm'], 0.0, -34, 10, ['HY2.0 垂直插头槽', '内宽 11.0 / 外宽 15.0', '内深 26.2 / 外深 28.2'], align='end')
    sh.callout(vr, hx + px, hy + py, 24, -18, ['4× M3 长孔 3.8×8.8', '沉孔 7×12×深 5.0', '锁紧底厚 2.50 mm'], align='start')

    # Side view depth dimensions (view_dir=(1,0,0) => proj X = -Z, proj Y = Y)
    sh.dim_h(vs, -7.8, 4.8, vs['y1'], -8.0, '12.60', '(外翼)')
    sh.dim_h(vs, -23.2, 4.8, vs['y1'], -16.5, '28.00', '(主舱)')
    sh.dim_h(vs, -29.6, 4.8, vs['y0'], 7.5, '34.40', '(含键)')
    usb = p['usb_side_opening']
    sh.dim_v(vs, usb['center_y_mm'] - usb['height_y_mm'] / 2, usb['center_y_mm'] + usb['height_y_mm'] / 2, vs['x1'], 8.5, '54.00')
    sh.callout(vs, -13.75, 16.0, 16, -24, ['USB-C 侧窗', 'Z = 7.50 ~ 20.00', '(净高 12.50 mm)'], align='start')

    # A-A horizontal section Z-stack (proj X = world_X, proj Y = Z in [-4.8, 29.6])
    sh.dim_v(vaa, 0.0, 21.0, 42.0, 8.0, '21.00')
    sh.dim_v(vaa, 0.0, 26.2, -56.0, -10.0, '26.20')
    sh.dim_v(vaa, -4.8, 28.4, 99.48, 9.0, '33.20', '(座面)')
    sh.callout(vaa, 0.0, 28.4, 18, -8, ['4×M4 通用座面 Z=28.40', '定位键 20×10×1.20 (Z=29.60)', '4×侧插 M4 螺母槽 7.3×3.4'], align='start')
    sh.callout(vaa, -92.0, -4.8, -10, -29, ['灯槽前口 Z=-4.80', '沉台 1.20 / 灯腔 2.00'], align='start')

    # B-B vertical section (proj X = -Z, proj Y = Y)
    sh.dim_h(vbb, -16.5, 0.0, vbb['y1'], -8.5, '16.50', '(铜柱面)')
    sh.dim_h(vbb, -21.0, 0.0, 0.0, 0.0, '21.00')
    sh.callout(vbb, 2.0, -52.5, 10, 4, ['下挡条 3.00 mm', '(Z=-3.5~-0.5)'], align='start')

    sh.notes_box(
        14, 224, 238, 61,
        '关键尺寸基准与 CNC 加工可制造性（DFM）重要说明',
        [
            '1. 深度基准（以屏幕玻璃正面 Z = 0.00 mm 起算）：灯槽前口 -4.80 / 下挡条 -3.50~-0.50 / 玻璃前隙 0.50 / 外翼后壁 5.80~7.80 /',
            '   铜柱支座面 16.50 / 主板舱内壁 21.00 / 主板舱外壁 23.20 / HY2.0 槽内壁 26.20 / HY2.0 槽外壁 28.20 / 4×M4 贴合面 28.40 mm。',
            '2. 微雪屏幕的玻璃高度资料有 107.76 和 110.76 mm 两种。请先用 1:1 模板核对实物，确认铜柱位置、插头及线缆间隙。',
            '3. 【CNC 加工 DFM 警示】本件 01 原为 3D 打印一体成型设计，包含 3 处三轴/常规五轴 CNC 无法一体直接铣削的封闭倒扣：',
            '   ① 前灯槽与后翼之间 16.5 mm 深三边玻璃插槽内倒扣；② 顶部 x=-42 mm 处 8×2.6 mm 45° 封闭穿线暗道；③ 背面 4 个盲腔侧插 M4 螺母槽。',
            '4. 若确认要用【CNC 6061 铝合金】加工主壳 01：请改为【CNC 两片式前后壳】（前灯框 + 后主壳，4 颗 M2.5/M3 螺丝合体，背面 4×M4 改直接攻牙 M4-6H，',
            '   穿线改为直通铣槽）。此处为改型思路。未提供分体金属主壳数模，请勿直接用于一体铣削。',
        ],
        border='#a63603',
        bg='#fffaf6',
        heading_col='#8c2d04',
    )
    sh.save('01_monolithic_DDU_shell')


def main():
    p = json.loads((HERE / 'parameters.json').read_text(encoding='utf-8'))
    r = json.loads((EXP / 'build-report.json').read_text(encoding='utf-8'))
    assert r['parameters'] == p, 'Rebuild CAD before generating CNC drawings.'
    build_adapter_drawing(p, r)
    build_diffuser_drawing(p, r)
    build_shell_drawing(p, r)


if __name__ == '__main__':
    main()
