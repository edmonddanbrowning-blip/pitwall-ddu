#!/usr/bin/env python3
"""Dimension sheets and 1:1 fit templates from the same model parameters."""
from pathlib import Path
import json
import cairosvg

HERE=Path(__file__).resolve().parent
p=json.loads((HERE/'parameters.json').read_text(encoding='utf-8'));out=HERE/'exports'
r=json.loads((out/'build-report.json').read_text(encoding='utf-8'));m=r['base_reference']
usb_side='rear-right' if p['usb_side_opening'].get('side_sign',-1)>0 else 'rear-left'
a=p.get('lcd_adjustment',{})
span=a.get('slot_center_span_y_mm',0)
slot_width=a.get('slot_width_mm',p['lcd_clearance'])

def capsule(cx,cy,width,scale,style):
    return f'<rect x="{cx-width*scale/2}" y="{cy-(width+span)*scale/2}" width="{width*scale}" height="{(width+span)*scale}" rx="{width*scale/2}" {style}/>'

def export(name,content):
    if name.startswith('fit-'):
        content=content.replace('</svg>', '<text x="95%" y="6.5" fill="#455566" text-anchor="end" font-family="Arial,sans-serif" font-size="2.65">PITWALL DDU  /  v0.29  /  NON-COMMERCIAL ONLY</text></svg>')
    (out/(name+'.svg')).write_text(content,encoding='utf-8')
    cairosvg.svg2pdf(bytestring=content.encode(),write_to=str(out/(name+'.pdf')))

head='''<svg xmlns="http://www.w3.org/2000/svg" width="297mm" height="210mm" viewBox="0 0 1188 840">
<rect width="1188" height="840" fill="white"/>
<style>text{font-family:Arial,DejaVu Sans,sans-serif;fill:#203942} .outline{fill:#edf2f3;stroke:#42646f;stroke-width:1.4} .dim{fill:none;stroke:#42646f;stroke-width:1}</style>'''
s=[head]
def text(x,y,t,size=15):s.append(f'<text x="{x}" y="{y}" font-size="{size}">{t}</text>')
def line(x1,y1,x2,y2):s.append(f'<path d="M{x1} {y1} L{x2} {y2}" class="dim"/>')
text(35,40,'PITWALL DDU   /   WAVESHARE 7 + DD PRO     v0.29',25)
text(35,68,'2 PRINTED PARTS: monolithic LED DDU shell + 5.0 mm replaceable DD Pro adapter (ultra-slim 36x16 4xM4 + key)',14)
text(35,94,'FIT PROTOTYPE: Verify the screen, posts and mount on your own hardware.   /   NON-COMMERCIAL USE ONLY',13)
cx,cy,k=270,285,2
width,height=p['body_width'],p['body_height']
inner_w,inner_h=width-2*p['wall'],height-2*p['wall']
s.append(f'<rect x="{cx-width}" y="{cy-height}" width="{width*2}" height="{height*2}" rx="{p["body_radius"]*2}" class="outline"/>')
s.append(f'<rect x="{cx-inner_w}" y="{cy-inner_h}" width="{inner_w*2}" height="{inner_h*2}" rx="{(p["body_radius"]-p["wall"])*2}" fill="white" stroke="#b8c8ce"/>')
s.append(f'<rect x="{cx-p["lens_width"]}" y="{cy-p["lens_height"]}" width="{p["lens_width"]*2}" height="{p["lens_height"]*2}" rx="{p["lens_radius_assumed"]*2}" fill="none" stroke="#1a997e" stroke-dasharray="5,3"/>')
hy=r['lcd_hole_center_y'];hx=r.get('lcd_hole_center_x',0)
px=p['lcd_pitch_x']/2;py=p['lcd_pitch_y']/2
for x in [hx-px,hx+px]:
    for y in [hy-py,hy+py]:
        s.append(capsule(cx+2*x,cy-2*y,p['lcd_counterbore_diameter'],2,'fill="#a7bbc1" stroke="#196956"'))
        s.append(capsule(cx+2*x,cy-2*y,slot_width,2,'fill="white" stroke="#196956" stroke-width="1.5"'))
line(cx+2*(hx-px),cy-2*(hy+py)-25,cx+2*(hx+px),cy-2*(hy+py)-25)
text(cx-56,cy-2*(hy+32.825)-34,'126.20 mm',14)
line(cx+150,cy-2*(hy+32.825),cx+150,cy-2*(hy-32.825))
text(cx+158,cy,'65.65',13)
line(cx-p['body_width'],cy+142,cx+p['body_width'],cy+142);text(cx-30,cy+164,f'{p["body_width"]:.2f} mm',14)
text(56,468,f'LCD slots {slot_width:g} x {slot_width+span:g}; recess 7 x 12 x {p["lcd_counterbore_depth"]:g} mm deep ({r["depth_stack_check"]["M3_head_seat_to_brass_face_mm"]:g} mm floor).',14)
body_depth=p['rear_inner_z']+p['back_thickness']-p.get('integrated_led',{}).get('lamp_depth_mm',0)-p.get('integrated_led',{}).get('glass_standoff_mm',0)
led_front=-p['integrated_led']['glass_standoff_mm']-p['integrated_led']['lamp_depth_mm']
total_shell_depth=p['rear_inner_z']+p['back_thickness']-led_front
rim_depth=p['rim_inner_z']+p['rim_back_thickness']-led_front
outer_h=p['body_top_y']-p['body_bottom_y']
text(56,492,f'Monolithic 1-piece + 3-side LED: {p["body_width"]:.2f} x {outer_h:.2f} mm; wing {rim_depth:.1f} / pod {total_shell_depth:.1f} mm.',12)
text(56,516,f'LED front {led_front:g} / glass 0 / rim {p["rim_inner_z"]:g}-{p["rim_inner_z"]+p["rim_back_thickness"]:g} / brass {p["stud_seating_z_assumed"]:g} / pod {p["rear_inner_z"]:g}-{p["rear_inner_z"]+p["back_thickness"]:g} mm.',12)
text(56,540,f'Rear view. Hole group X={hx:g} / Y={hy:g} mm from center. USB {usb_side}.',12)
text(650,151,'REPLACEABLE ADAPTER / SLIM 36x16 4xM4',17)
ax,ay=844,265
ref=r['reference_mount']
points=ref['mounting_foot_xy_relative_to_hole_midpoint'];cut=max(q[1] for q in points)
ri=next(i for i,q in enumerate(points) if q[0]>0 and abs(q[1]-cut)<.001)
li=next(i for i,q in enumerate(points) if q[0]<0 and abs(q[1]-cut)<.001)
rx,ry=points[ri];lx,ly=points[li]
rs=(rx-points[ri-1][0])/(ry-points[ri-1][1]);ls=(lx-points[li+1][0])/(ly-points[li+1][1])
lead=p['base_shoulder_lead_mm'];top=cut+p['base_shoulder_rise_mm'];half=p['neck_width']/2;end=p['base_shoulder_end_tangent_mm']
def pt(x,y):return f'{ax+2.5*x:.3f},{ay-2.5*y:.3f}'
path='M'+pt(*points[0])+''.join(' L'+pt(*q) for q in points[1:ri+1])
path+=' C'+pt(rx+rs*lead,ry+lead)+' '+pt(half,top-end)+' '+pt(half,top)
path+=' L'+pt(-half,top)+' C'+pt(-half,top-end)+' '+pt(lx+ls*lead,ly+lead)+' '+pt(lx,ly)
path+=''.join(' L'+pt(*q) for q in points[li+1:])+' Z'
s.append(f'<path d="{path}" class="outline"/>')
for sign in [-1,1]:
    center=ax+sign*p['front_hole_nominal_pitch']/2*2.5
    s.append(f'<circle cx="{center}" cy="{ay}" r="13.75" fill="#8facb6" stroke="#42646f"/>')
    s.append(f'<circle cx="{center}" cy="{ay}" r="8.75" fill="white" stroke="#42646f"/>')
line(ax-55.65*1.25,ay+55,ax+55.65*1.25,ay+55)
text(790,ay+78,'55.65 mm',14)
text(650,376,'Foot detail only. See drawing 02 for the full adapter.',13)
text(650,403,'Through bores: 7 mm. Flat counterbores: 11 x 2.5 mm.',13)
text(650,430,'Plate: 5.0 mm thick; 2.5 mm floor + 1 mm pad = 3.5 mm.',13)
text(650,457,'Universal hub (5.2 mm): 4x M4x8 on 36x16 mm + 20x10 key.',13)
text(650,484,'Side-load DIN 934 M4 hex nuts; swap only 5.0 mm adapter.',12)
text(35,563,'ASSEMBLY / DATUMS',19)
for i,t in enumerate([
    f'Part 1 (01_monolithic_DDU_shell): rear pod, X-ribs, 4.8 mm LED trough, {p["integrated_led"]["bottom_bezel_thickness_mm"]:g} mm recessed chin and slim 5.2 mm 4xM4 hub.',
    'Part 2 (02_base_mount_DDPro): flat-printable 5.0 mm solid DD Pro adapter; bolts via 4x M4x8 + 4x DIN 934 M4 hex nuts.',
    'Slide the screen UP from open bottom along bilateral split brass-post rails (Z=16.5 mm); locks via 4x M3x6/M3x8.',
    f'Outer wing {rim_depth:.1f} mm incl. {p["integrated_led"]["lamp_depth_mm"]:g} mm LED trough (4-side unified front bezel); screen centre {p["screen_center_above_mount_holes_mm"]:.2f} mm above holes.',
    'Internal 8 x 2.6 mm 45-deg wire chute at x=-42 mm (above Sensor AD GPIO6 and I2C 5V); bilateral rail gap clears LED and USB plugs.',
    f'{p["component_clearance_requested_mm"]:g} mm pod headroom + 26.2 mm deep flush HY2.0 plug corridor (X=-48 mm, +6.1 mm bend clearance); {usb_side} USB window {p["usb_side_opening"]["height_y_mm"]:g} x {p["usb_side_opening"]["depth_z_mm"]:g} mm.',
    'Print Part 1 side-on/diagonal, Part 2 flat front-down at 100% size. The optional diffuser uses a separate 1 mm sheet.',
    'Check glass height first (107.76 or 110.76 mm). The two interfaces must be test-fitted before use.',
]):text(35,594+i*27,t,13)
s.append('</svg>');export('dimension-overview','\n'.join(s))

# Both interfaces on a single A4 sheet at exact 1:1 scale.
g=['<svg xmlns="http://www.w3.org/2000/svg" width="210mm" height="297mm" viewBox="0 0 210 297">',
   '<rect width="210" height="297" fill="white"/>',
   '<g font-family="Arial,DejaVu Sans,sans-serif" font-size="3.3" fill="black">',
   '<text x="15" y="15">PITWALL DDU / FIT TEMPLATES / PRINT ACTUAL SIZE 100%</text>',
   '<text x="15" y="24">LCD M3 pitch: 126.20 x 65.65 mm</text>',
   '<text x="15" y="158">DD PRO FRONT / 55.65 mm pitch / verify with hardware</text>',
   '<text x="15" y="166">Use to locate holes only; confirm actual thread separately.</text></g>',
   '<g fill="none" stroke="black" stroke-width=".25">']
for x in [-63.1,63.1]:
    for y in [-32.825,32.825]:
        xx,yy=105+x,79+y
        g.append(f'<circle cx="{xx}" cy="{yy}" r="{p["lcd_clearance"]/2}"/><path d="M{xx-4} {yy} H{xx+4} M{xx} {yy-4} V{yy+4}"/>')
g.append('<rect x="31.9" y="36.175" width="146.2" height="85.65" rx="4"/>')
for sign in [-1,1]:
    xx=105+sign*p['front_hole_nominal_pitch']/2
    g.append(f'<circle cx="{xx}" cy="195" r="3.5"/><path d="M{xx-5} 195 H{xx+5} M{xx} 190 V200"/>')
points=' '.join(f'{105+x},{195-y}' for x,y in ref['mounting_foot_xy_relative_to_hole_midpoint'])
g.append(f'<polygon points="{points}"/>')
g.extend([
          '<path d="M55 248 H155 M55 245 V251 M155 245 V251"/></g>',
          '<text x="63" y="260" font-family="Arial,DejaVu Sans,sans-serif" font-size="3.5">Check this bar = 100 mm</text></svg>'])
export('fit-templates-100-percent','\n'.join(g))
# Full-size glass outline and the opening surrounding it on a separate A4 page.
wrap=r['screen_edge_wrap'];x0,y0=148.5,88
g=['<svg xmlns="http://www.w3.org/2000/svg" width="297mm" height="210mm" viewBox="0 0 297 210">',
   '<rect width="297" height="210" fill="white"/>',
   '<g font-family="Arial,DejaVu Sans,sans-serif" font-size="3.2" fill="black">',
   '<text x="12" y="16">GLASS EDGE FIT / PRINT ACTUAL SIZE 100%</text>',
   f'<text x="12" y="25">Opening {wrap["opening_width_mm"]:.2f} x {wrap["opening_height_mm"]:.2f} mm; 0.5 mm each side</text></g>']
for w,h,rad,color in [(p['body_width'],p['body_height'],p['body_radius'],'#808080'),
                    (wrap['opening_width_mm'],wrap['opening_height_mm'],p['body_radius']-p['wall'],'black'),
                    (p['lens_width'],p['lens_height'],p['lens_radius_assumed'],'#138b6b')]:
    g.append(f'<rect x="{x0-w/2}" y="{y0-h/2}" width="{w}" height="{h}" rx="{rad}" fill="none" stroke="{color}" stroke-width=".18"/>')
g.extend(['<g font-family="Arial,DejaVu Sans,sans-serif" font-size="3.2" fill="black">',
          '<text x="12" y="162">Black = opening; green = glass; grey = perimeter at the glass seat.</text>',
          '<text x="12" y="171">A printed thin frame also checks printer clearance and corners.</text>',
          '<text x="106" y="202">Check this bar = 100 mm</text></g>',
          '<path d="M98.5 190 H198.5 M98.5 187 V193 M198.5 187 V193" fill="none" stroke="black" stroke-width=".25"/>',
          '</svg>'])
export('fit-glass-outline-100-percent','\n'.join(g))
print('Dimension overview and A4 1:1 interface templates exported.')

# Unlike the pitch-only gauge, this sheet relates the four holes to the glass
# and housing in one drawing. The viewing direction is deliberately explicit.
registration=r['lcd_hole_registration'];cx,cy=148.5,96
g=['<svg xmlns="http://www.w3.org/2000/svg" width="297mm" height="210mm" viewBox="0 0 297 210">',
   '<rect width="297" height="210" fill="white"/>',
   '<g font-family="Arial,DejaVu Sans,sans-serif" font-size="3.3" fill="#17364d">',
   '<text x="12" y="14">LCD HOLES + GLASS DATUM / REAR VIEW / BASE MOUNT AT BOTTOM</text>',
   f'<text x="12" y="23">Pattern center X={hx:g}, Y={hy:g} mm. Larger Type-C-side margin faces the {usb_side} window. Base below.</text>',
   '<text x="12" y="31">Print 100%. Adjustment +/-2.5 mm up/down, +/-0.25 mm sideways. Check actual glass and posts.</text></g>']
for w,h,rad,color in [(p['body_width'],p['body_height'],p['body_radius'],'#808080'),
                      (inner_w,inner_h,p['body_radius']-p['wall'],'#25394c'),
                      (p['lens_width'],p['lens_height'],p['lens_radius_assumed'],'#159278')]:
    g.append(f'<rect x="{cx-w/2}" y="{cy-h/2}" width="{w}" height="{h}" rx="{rad}" fill="none" stroke="{color}" stroke-width=".2"/>')
source=p.get('lcd_glass_registration')
if source:
    sw,sh=source['source_glass_width_height_mm']
    g.append(f'<rect x="{cx-sw/2}" y="{cy-sh/2}" width="{sw}" height="{sh}" rx="8" fill="none" stroke="#8c4fad" stroke-width=".2" stroke-dasharray="1.2,.6"/>')
for point in registration['new_centers_rear_view_mm']:
    x,y=point;xx,yy=cx+x,cy-y
    g.append(capsule(xx,yy,slot_width,1,'fill="none" stroke="#155cb3" stroke-width=".25"'))
    g.append(f'<path d="M{xx-3} {yy} H{xx+3} M{xx} {yy-3} V{yy+3}" stroke="#155cb3" stroke-width=".15"/>')
g.extend(['<g font-family="Arial,DejaVu Sans,sans-serif" font-size="3.2" fill="#17364d">',
          '<text x="12" y="165">Blue = v0.29 mounting slots. Pitch 126.20 x 65.65 mm. Grey = perimeter at the glass seat.</text>',
          '<text x="12" y="174">Green = current 110.76 mm glass; purple = PDF 107.76 mm glass, centers aligned as an assumption.</text>',
          '<text x="12" y="183">Opening retained at 193.96 x 111.76 mm. Use blue slots for v0.29. Check your own board.</text>',
          '<text x="148.5" text-anchor="middle" y="201">Check this bar = 100 mm</text></g>',
          '<path d="M98.5 194 H198.5 M98.5 191 V197 M198.5 191 V197" fill="none" stroke="black" stroke-width=".25"/>','</svg>'])
export('fit-glass-and-holes-100-percent','\n'.join(g))

# Separate annotated front-view sheet: every hole center to the nearest edges.
from annotate_hole_edges import generate as generate_hole_edge_dimensions
generate_hole_edge_dimensions()
