#!/usr/bin/env python3
"""Pitwall one-piece shell and removable DD Pro adapter, dimensions mm."""
from pathlib import Path
import argparse
import csv
import cad_core_build as core
import json
import math
import cadquery as cq
import trimesh

HERE=Path(__file__).resolve().parent


def volume(shape):return sum(s.Volume() for s in shape.solids().vals())


def hole_y(p):
    return p['backplate_height']/2-p['lcd_top_inset']-p['lcd_pitch_y']/2+p['backing_glass_y_offset_assumed']+p.get('lcd_hole_shift_up_mm',0)


def hole_x(p):
    # X points right when looking at the REAR: front-view left is positive X.
    return p.get('lcd_hole_shift_front_left_mm',0)


def usb_side_sign(p):
    sign=p['usb_side_opening'].get('side_sign',-1)
    assert sign in (-1,1),'USB side is -1 rear-left or +1 rear-right'
    return sign


def pose(shape,p):
    return shape.rotate((0,0,0),(1,0,0),p['fixed_tilt_deg']).translate((0,p['screen_center_y_mm'],p['screen_front_z_mm']))


def lcd_points(p):
    return [(x,y) for x in [hole_x(p)-p['lcd_pitch_x']/2,hole_x(p)+p['lcd_pitch_x']/2]
            for y in [hole_y(p)-p['lcd_pitch_y']/2,hole_y(p)+p['lcd_pitch_y']/2]]


def lcd_slot(p,x,y,width,depth,z):
    """Vertical capsule: extend the bore, head recess and support together."""
    span=p.get('lcd_adjustment',{}).get('slot_center_span_y_mm',0)
    if not span:return core.cyl(x,y,width/2,depth,z)
    return core.slot(x,y,width+span,width,depth,z)


def controller_reference(p):
    q=p.get('controller_proxy_reference')
    if not q:return {'center_x_mm':5,'center_y_mm':-4.9,'width_mm':106,'height_mm':73}
    left_hole=hole_x(p)-p['lcd_pitch_x']/2
    upper_hole=hole_y(p)+p['lcd_pitch_y']/2
    left=left_hole+q['left_LCD_hole_to_left_M2_5_hole_mm']-q['left_PCB_edge_to_left_M2_5_hole_mm']
    top=upper_hole-q['upper_LCD_hole_to_upper_M2_5_hole_down_mm']+q['top_PCB_edge_to_upper_M2_5_hole_mm']
    return {'center_x_mm':left+q['width_mm']/2,'center_y_mm':top-q['height_mm']/2,
            'width_mm':q['width_mm'],'height_mm':q['height_mm'],'source':q,
            'physical_fit_verified':False}


def rounded_wire(w,h,r,z):
    hw,hh=w/2,h/2;k=r*(1-math.sqrt(.5))
    return (cq.Workplane('XY',origin=(0,0,z))
            .moveTo(-hw+r,-hh).lineTo(hw-r,-hh)
            .threePointArc((hw-k,-hh+k),(hw,-hh+r)).lineTo(hw,hh-r)
            .threePointArc((hw-k,hh-k),(hw-r,hh)).lineTo(-hw+r,hh)
            .threePointArc((-hw+k,hh-k),(-hw,hh-r)).lineTo(-hw,-hh+r)
            .threePointArc((-hw+k,-hh+k),(-hw+r,-hh)).close().val())


def asym_wire(hw,top,bottom,r_top,r_bot,z):
    """Closed XY rounded outline with independent top/bottom Y and corner radii."""
    d=math.sqrt(.5)
    cx=hw-r_top;cy=top-r_top
    w=cq.Workplane('XY',origin=(0,0,z)).moveTo(-cx,top).lineTo(cx,top)
    w=w.threePointArc((cx+r_top*d,cy+r_top*d),(hw,cy)).lineTo(hw,bottom+r_bot)
    w=w.threePointArc((hw-r_bot+r_bot*d,bottom+r_bot-r_bot*d),(hw-r_bot,bottom)).lineTo(-hw+r_bot,bottom)
    w=w.threePointArc((-hw+r_bot-r_bot*d,bottom+r_bot-r_bot*d),(-hw,bottom+r_bot)).lineTo(-hw,cy)
    return w.threePointArc((-cx-r_top*d,cy+r_top*d),(-cx,top)).close()


def lofted_asym(hw0,t0,b0,rt0,rb0,z0,hw1,t1,b1,rt1,rb1,z1):
    return cq.Workplane('XY').add(cq.Solid.makeLoft([
        asym_wire(hw0,t0,b0,rt0,rb0,z0).val(),
        asym_wire(hw1,t1,b1,rt1,rb1,z1).val()],ruled=True))


def normalize_cut_dxf(path):
    """Flatten the optical diffuser DXF to Z=0 and explicitly tag mm units."""
    import ezdxf
    from ezdxf import bbox
    drawing=ezdxf.readfile(path);bounds=bbox.extents(drawing.modelspace())
    assert abs(bounds.extmax.z-bounds.extmin.z)<1e-6
    for entity in drawing.modelspace():entity.translate(0,0,-bounds.extmin.z)
    drawing.units=4
    drawing.saveas(path)


def tapered_rib(p1,p2,width,h1,h2,z0):
    """Smooth structural rib tapering from height h1 at p1 to h2 at p2, centered on centerline."""
    dx,dy=p2[0]-p1[0],p2[1]-p1[1];length=math.hypot(dx,dy)
    angle=math.degrees(math.atan2(dy,dx))
    profile=[(0,-0.4),(length,-0.4),(length,h2),(0,h1)]
    rib=(cq.Workplane('XZ',origin=(0,0,z0))
         .polyline(profile).close().extrude(width/2,both=True)
         .rotate((0,0,0),(0,0,1),angle).translate((p1[0],p1[1],0)))
    return rib


def box(x,y,z,sx,sy,sz):
    return cq.Workplane('XY',origin=(x,y,z)).box(sx,sy,sz,centered=(True,True,False))


def enclosure(p):
    """Monolithic 1-piece slim stepped enclosure + integrated 3-side inverted-U LED trough.

    Screen loads upward from the open bottom along twin vertical brass-post guide rails
    and locks via the 4 M3 rear slots; LED wires run internally from the PCB bay straight
    into the front LED trough strictly above the glass top edge.
    """
    start=p['front_rim_z'];inside=p['rear_inner_z'];back=inside+p['back_thickness']
    pod=p['stepped_pod'];led=p['integrated_led']
    rim_inner=p['rim_inner_z'];rim_outer=rim_inner+p['rim_back_thickness']
    hw=p['body_width']/2;top_y=p['body_top_y'];bot_y=p['body_bottom_y']
    inner_hw=hw-p['wall'];inner_top=(p['body_height']-2*p['wall'])/2;inner_r=p['body_radius']-p['wall']

    # 1. Slim 8.1 mm outer frame wrapping top, left and right; bottom opens cleanly at bot_y.
    shell=asym_wire(hw,top_y,bot_y,p['body_radius'],3.0,start).extrude(rim_outer-start)
    shell=shell.faces('>Z').edges().chamfer(.5)
    # 2. Integrated front 3-side continuous inverted-U LED housing (Z = -7.6 to -1.0 mm)
    #    fused flush with the 198.96 mm outer perimeter (no step, no double walls).
    lamp_back=p['glass_front_z']-led['glass_standoff_mm']
    lamp_front=lamp_back-led['lamp_depth_mm']
    top_overlap=led['user_top_black_border_mm']-led['active_edge_margin_mm']-led['settle_allowance_mm']
    side_overlap=led['user_side_black_border_mm']-led['active_edge_margin_mm']-led['settle_allowance_mm']
    lamp_bottom=p['lens_height']/2-top_overlap
    side_inner=p['lens_width']/2-side_overlap
    side_bottom=led['side_bottom_y_mm']
    bot_overlap=led.get('bottom_bezel_overlap_mm',0.0)
    bot_thick=led.get('bottom_bezel_thickness_mm',led['lamp_depth_mm'])
    bevel=led['inner_bevel_mm'];slope=bevel/led['lamp_depth_mm']
    # Outer 3-side LED bezel extends seamlessly forward from Z=0.5 to lamp_front (-4.8 mm).
    led_outer=asym_wire(hw,top_y,side_bottom,p['body_radius'],3.0,lamp_front).extrude(0.5-lamp_front)
    led_outer=led_outer.faces('<Z').edges().chamfer(.35)
    # Cut central display window with matching 2.2 mm viewing-angle bevels (>=20 deg combined frustum).
    def win_top(z):return lamp_bottom+slope*(lamp_back-z)
    def win_x(z):return side_inner+slope*(lamp_back-z)
    flush_chin=bot_overlap>0 and bot_thick>=led['lamp_depth_mm']-1e-6
    bot_bar_top=-p['lens_height']/2+bot_overlap
    def win_bot(z):return bot_bar_top-slope*(lamp_back-z)
    za,zb=lamp_front-1,0.6
    display_cut=lofted_asym(win_x(za),win_top(za),win_bot(za) if flush_chin else side_bottom-30,3.0,3.0 if flush_chin else 1.0,za,
                            win_x(zb),win_top(zb),win_bot(zb) if flush_chin else side_bottom-30,3.0,3.0 if flush_chin else 1.0,zb)
    led_outer=led_outer.cut(display_cut)
    # Thin recessed bottom bezel lip (Z = lamp_back-bot_thick .. lamp_back) matching the LED floor thickness,
    # keeping the 3-side LED halo raised cleanly while closing the bottom black border seamlessly.
    bot_chin_front_z=lamp_back-bot_thick
    if bot_overlap>0 and not flush_chin:
        chin_x=win_x(bot_chin_front_z)+1.4
        chin_yz=[(side_bottom,bot_chin_front_z),(win_bot(bot_chin_front_z),bot_chin_front_z),
                 (bot_bar_top,lamp_back),(side_bottom,lamp_back)]
        bottom_chin=(cq.Workplane('YZ',origin=(-chin_x,0,0)).polyline(chin_yz).close().extrude(2*chin_x))
        led_outer=led_outer.union(bottom_chin)
    shell=shell.union(led_outer)
    # Cut the front-loading/bottom-sliding glass & LCD cavity cleanly from Z=-1.0 to rim_inner (5.8 mm),
    # leaving the full 1.0 mm air gap between Z=0 glass and Z=-1.0 LED rear floor.
    glass_slot=asym_wire(inner_hw,inner_top,bot_y-30,inner_r,2.0,lamp_back).extrude(rim_inner-lamp_back)
    shell=shell.cut(glass_slot)

    # 3. Chamfered central electronics pod (open at the bottom for PCB & brass-post slide-in).
    obw,otw=pod['outer_base_width_mm']/2,pod['outer_top_width_mm']/2
    obt,ott=pod['outer_base_height_mm']/2,pod['outer_top_height_mm']/2
    ibw,itw=pod['inner_base_width_mm']/2,pod['inner_top_width_mm']/2
    ibt,itt=pod['inner_base_height_mm']/2,pod['inner_top_height_mm']/2
    outer_pod=(asym_wire(obw,obt,bot_y,pod['outer_base_radius_mm'],4.0,rim_outer-.5).extrude(.6)
               .union(lofted_asym(obw,obt,bot_y,pod['outer_base_radius_mm'],4.0,rim_outer,
                                  otw,ott,bot_y,pod['outer_top_radius_mm'],4.0,back)))
    inner_pod=(asym_wire(ibw,ibt,bot_y-30,pod['inner_base_radius_mm'],3.0,rim_inner-.5).extrude(.6)
               .union(lofted_asym(ibw,ibt,bot_y-30,pod['inner_base_radius_mm'],3.0,rim_inner,
                                  itw,itt,bot_y-30,pod['inner_top_radius_mm'],3.0,inside)))
    # Local external bridge over the 45-deg mitered internal wire chute (>=1.6 mm closed wall).
    wc=led['internal_wire_channel']
    wire_bridge=core.rounded(wc['width_mm']+4.4,13.0,2.2,3.0,rim_outer-.4).translate((wc['x_mm'],53.5,0))
    shell=shell.union(outer_pod).union(wire_bridge).cut(inner_pod)

    # 4. Continuous inverted-U LED trough cavity + 1.2 mm deep flush recessed diffuser rabbet.
    cut_start=lamp_front-1;cut_end=lamp_back-led['lamp_back_wall_mm']
    rabbet_depth=led['rabbet_depth_mm'];rabbet_floor=lamp_front+rabbet_depth
    channel_outer_x=hw-led['lamp_wall_mm']
    channel_inner_x=channel_outer_x-led['side_cavity_width_mm']
    channel_top=top_y-led['lamp_wall_mm']
    channel_bottom=side_bottom+led['lamp_wall_mm']
    def ch_inner_top(z):
        return max(lamp_bottom+led['lamp_wall_mm'],
                   lamp_bottom+slope*(lamp_back-z)+led['inner_wall_mm']*math.sqrt(1+slope*slope))
    outer_void=asym_wire(channel_outer_x,channel_top,channel_bottom,
                         led['cavity_outer_corner_radius_mm'],1.5,cut_start).extrude(cut_end-cut_start)
    inner_void=lofted_asym(channel_inner_x,ch_inner_top(cut_start),side_bottom-30,led['cavity_inner_corner_radius_mm'],3.0,cut_start,
                           channel_inner_x,ch_inner_top(cut_end),side_bottom-30,led['cavity_inner_corner_radius_mm'],3.0,cut_end)
    continuous_cavity=outer_void.cut(inner_void).clean()
    assert len(continuous_cavity.solids().vals())==1
    # Flush recessed rabbet pocket (Z = lamp_front to rabbet_floor) framing the 1 mm diffuser.
    ol=led['rabbet_outer_lip_mm'];il=led['rabbet_inner_lip_mm'];rxy=led['rabbet_xy_clearance_mm']
    rab_ox=hw-ol;rab_top=top_y-ol;rab_bot=side_bottom+ol;rab_or=p['body_radius']-ol;rab_br=1.8
    rab_ix=win_x(lamp_front)+il;rab_itop=win_top(lamp_front)+il;rab_ir=2.2
    rab_out=asym_wire(rab_ox,rab_top,rab_bot,rab_or,rab_br,lamp_front-.5).extrude(rabbet_depth+.5)
    rab_in=asym_wire(rab_ix,rab_itop,side_bottom-30,rab_ir,3.0,lamp_front-1).extrude(rabbet_depth+2)
    rabbet_void=rab_out.cut(rab_in).clean()
    assert len(rabbet_void.solids().vals())==1
    shell=shell.cut(continuous_cavity).cut(rabbet_void)
    # Discreet underside pry notches (3.5 x 1.0 mm) on both lower ends of the diffuser rabbet
    # so the 1 mm flush diffuser can be popped out cleanly with a fingernail or spudger.
    pry_x=(channel_inner_x+channel_outer_x)/2
    for sign in [-1,1]:
        shell=shell.cut(box(sign*pry_x,side_bottom+.8,rabbet_floor-.9,3.5,2.6,1.0))

    # 5. Smooth 45-deg mitered internal board-to-LED wire chute on rear-left (x=-42 mm,
    #    directly above Sensor AD GPIO6 & I2C 5V headers), strictly above glass top (y=55.88 mm).
    wy_bot=wc['bottom_y_mm'];wy_top=wy_bot+wc['height_mm']
    chute_yz=[(wy_bot,cut_end-.4),(wy_top,cut_end-.4),(wy_top,7.2),(wy_top-2.0,9.0),
              (46.0,9.0),(46.0,6.2),(wy_bot-1.8,6.2),(wy_bot,6.2)]
    wire_chute=(cq.Workplane('YZ',origin=(wc['x_mm']-wc['width_mm']/2,0,0))
                .polyline(chute_yz).close().extrude(wc['width_mm']))
    wire_pod=box(wc['x_mm'],47.5,6.2,wc['width_mm'],5.0,5.0)
    wire_path=wire_chute.union(wire_pod).clean()
    assert len(wire_path.solids().vals())==1,'Internal wire route must be one connected channel'
    shell=shell.cut(wire_path)

    # 6. Integral 10.6 mm internal M3 boss pillars + bilateral split vertical brass-post guide rails
    #    inside the deepened pod (Z = 16.50 to 21.00 mm). Both left (-X, LED PH2.0 / Battery side)
    #    and right (+X, Type-C / UART2 side) rails open cleanly across Y in [-24.5, +25.0] mm with
    #    45-deg chamfered lead-in ramps so upper brass posts glide cleanly while all side connectors
    #    and plugged-in USB-C / LED PH2.0 wires keep unobstructed side clearance.
    pts=lcd_points(p)
    xs_sorted=sorted({x for x,_ in pts});ys_sorted=sorted({y for _,y in pts})
    stud_z=p['stud_seating_z_assumed'];support_h=inside-stud_z
    rail_top=ys_sorted[1]+9.0
    gap_y0=pod.get('rail_gap_y_min_mm',-24.5);gap_y1=pod.get('rail_gap_y_max_mm',25.0)
    ramp_len=max(2.5,support_h)
    rail_bot_flat=bot_y+1.0+ramp_len
    def add_rail(rx,y0,y1):
        nonlocal shell
        rail=box(rx,(y0+y1)/2,stud_z,p['integrated_stud_od'],y1-y0,support_h+.4)
        lead_profile=[(y0-ramp_len,inside+.2),(y0+.5,inside+.2),(y0+.5,stud_z)]
        lead=cq.Workplane('YZ',origin=(rx-p['integrated_stud_od']/2,0,0)).polyline(lead_profile).close().extrude(p['integrated_stud_od'])
        shell=shell.union(rail).union(lead)
    for rx in xs_sorted:
        add_rail(rx,rail_bot_flat,gap_y0)
        add_rail(rx,gap_y1,rail_top)
    boss_in_w=pod.get('internal_boss_width_mm',10.6)
    for x,y in pts:
        shell=shell.union(lcd_slot(p,x,y,boss_in_w,support_h+.4,stud_z))

    # 7. Slim Universal 36x16 4xM4 rear mounting hub (5.2 mm) + 20x10x1.2 mm central anti-rotation alignment key +
    #    4 side-load captive DIN 934 M4 hex nut pockets + Option A zero-depth-penalty HY2.0 vertical plug corridor +
    #    triangulated X-frame stiffening ribs.
    um=p['universal_mount_interface']
    hub_y=um['hub_center_y_mm'];hub_h=um['hub_depth_mm'];hub_top=back+hub_h
    boss_h=pod['boss_outer_protrusion_mm'];boss_top=back+boss_h
    hub=core.rounded(um['hub_width_mm'],um['hub_height_mm'],4.0,hub_h+.4,back-.4).translate((0,hub_y,0))
    key_h=um['alignment_key_depth_mm']
    key=core.rounded(um['alignment_key_width_mm'],um['alignment_key_height_mm'],um['alignment_key_radius_mm'],
                     key_h+.4,hub_top-.4).translate((0,hub_y,0))
    key=key.faces('>Z').edges().chamfer(.3)
    shell=shell.union(hub).union(key)
    hy20=pod.get('hy20_plug_corridor',{})
    corridor_inner=None
    if hy20.get('enabled'):
        hc_x=hy20['center_x_mm'];hc_iw=hy20['inner_width_mm'];hc_w=hy20['wall_mm']
        hc_itop=hy20['inner_top_y_mm'];hc_iz=hy20['inner_z_mm'];hc_oz=hy20['outer_z_mm']
        corridor_outer=(asym_wire(hc_iw/2+hc_w,hc_itop+hc_w,bot_y,4.0,1.5,back-.5)
                        .extrude(hc_oz-(back-.5)).translate((hc_x,0,0)))
        corridor_outer=corridor_outer.faces('>Z').edges().chamfer(.8)
        shell=shell.union(corridor_outer)
    # Anchor X-ribs cleanly to the top/bottom corners of the hub (completely clear of all 4 captive M4 nut entry slots).
    for x,y in pts:
        ax=(14.0 if x>0 else -14.0)
        ay=hub_y+(14.0 if y>hub_y else -14.0)
        shell=shell.union(tapered_rib((ax,ay),(x,y),pod['rib_width_mm'],pod['rib_height_mm'],boss_h,back))
    for ty in ys_sorted:
        shell=shell.union(tapered_rib((xs_sorted[0],ty),(xs_sorted[1],ty),pod['tie_rib_width_mm'],boss_h,boss_h,back))
    # Cut the HY2.0 vertical plug corridor cavity AFTER unioning ribs so it stays 100% open to the bottom loading mouth.
    if hy20.get('enabled'):
        hc_x=hy20['center_x_mm'];hc_iw=hy20['inner_width_mm']
        hc_itop=hy20['inner_top_y_mm'];hc_iz=hy20['inner_z_mm']
        corridor_inner=(asym_wire(hc_iw/2,hc_itop,bot_y-30,2.5,1.0,inside-.5)
                        .extrude(hc_iz-(inside-.5)).translate((hc_x,0,0)))
        shell=shell.cut(corridor_inner)
        inner_pod=inner_pod.union(corridor_inner)
    # Cut 4x M4 blind bolt bores (stopping safely 1.4 mm above Z=16.0 PCB cavity) + side-load M4 nut slots.
    nut_z0=back+um['nut_pocket_bottom_z_from_pod_mm']
    nut_t=um['nut_pocket_thickness_mm'];nut_w=um['nut_pocket_width_mm']
    blind_z=back-um['bolt_blind_depth_into_pod_mm']
    for sx in [-1,1]:
        mx=sx*um['bolt_pitch_x_mm']/2
        for sy in [-1,1]:
            my=hub_y+sy*um['bolt_pitch_y_mm']/2
            shell=shell.cut(core.cyl(mx,my,um['adapter_bolt_clearance_mm']/2,hub_top-blind_z+1,blind_z))
            edge_x=sx*(um['hub_width_mm']/2+1.5)
            stop_x=mx-sx*(nut_w/2)
            shell=shell.cut(box((edge_x+stop_x)/2,my,nut_z0,abs(edge_x-stop_x),nut_w,nut_t))

    # 8. Four local 1.0 mm proud chamfered rear M3 screw bosses + slots & flat-bottom counterbores.
    span=p.get('lcd_adjustment',{}).get('slot_center_span_y_mm',0)
    for x,y in pts:
        boss_anchor=lcd_slot(p,x,y,pod['boss_outer_diameter_mm'],.5,back-.4)
        out_wires=[]
        for width,z in [(pod['boss_outer_diameter_mm'],back),(pod['boss_top_diameter_mm'],boss_top)]:
            wp=cq.Workplane('XY',origin=(x,y,z))
            out_wires.append((wp.slot2D(width+span,width,90) if span else wp.circle(width/2)).val())
        shell=shell.union(boss_anchor).union(cq.Workplane('XY').add(cq.Solid.makeLoft(out_wires,ruled=True)))
    slot_w=p.get('lcd_adjustment',{}).get('slot_width_mm',p['lcd_clearance'])
    for x,y in pts:
        shell=shell.cut(lcd_slot(p,x,y,slot_w,boss_top-p['stud_seating_z_assumed']+3,p['stud_seating_z_assumed']-1))
        shell=shell.cut(lcd_slot(p,x,y,p['lcd_counterbore_diameter'],p['lcd_counterbore_depth']+2,boss_top-p['lcd_counterbore_depth']))

    # 9. USB Type-C opening in the beveled pod wall directly above the thin outer wing (Z=7.5..20.0 mm).
    usb=p['usb_side_opening'];sign=usb_side_sign(p)
    usb_x=sign*(pod['outer_top_width_mm']/2+10)
    opening=core.rounded(42,usb['height_y_mm'],2.5,usb['depth_z_mm'],usb['bottom_z_mm']).translate((usb_x,usb['center_y_mm'],0))
    shell=shell.cut(opening)

    # 10. Ventilation & weight-relief slots inside non-structural rib triangles (keeping HY2.0 plug corridor solid & dust-proof).
    for vx in [-20,-10,0,10,20]:
        shell=shell.cut(core.slot(vx,21,13,3.4,6,inside-1))
    if hy20.get('enabled'):
        shell=shell.cut(core.slot(-34,-5,18,3.6,6,inside-1))
        for vx in [45,54]:
            shell=shell.cut(core.slot(vx,-2,22,3.8,6,inside-1))
    else:
        for vx in [-54,-45,45,54]:
            shell=shell.cut(core.slot(vx,-2,22,3.8,6,inside-1))

    # Build the companion 1 mm flat milky U-diffuser sized to drop flush inside the 1.2 mm rabbet.
    diff_z=lamp_front
    diffuser=asym_wire(rab_ox-rxy,rab_top-rxy,rab_bot+rxy,rab_or-rxy,rab_br-rxy,diff_z).extrude(led['diffuser_thickness_mm'])
    diff_in=asym_wire(rab_ix+rxy,rab_itop+rxy,side_bottom-30,rab_ir+rxy,3.0,diff_z-1).extrude(led['diffuser_thickness_mm']+2)
    diffuser=diffuser.cut(diff_in).clean()
    assert len(diffuser.solids().vals())==1 and diffuser.val().isValid()

    led_info={'continuous_cavity':continuous_cavity,'wire_path':wire_path,'inner_pod':inner_pod,
              'diffuser':diffuser,'lamp_front_z_mm':lamp_front,'lamp_back_z_mm':lamp_back,
              'rabbet_floor_z_mm':rabbet_floor,'rabbet_depth_mm':rabbet_depth,
              'rabbet_shelf_width_mm':round(rab_ox-rxy-channel_outer_x,3),
              'channel_outer_x_mm':channel_outer_x,'channel_inner_x_mm':channel_inner_x,
              'channel_top_y_mm':channel_top,'channel_bottom_y_mm':channel_bottom,
              'front_top_opening_height_mm':round(channel_top-ch_inner_top(lamp_front),3),
              'side_opening_width_mm':led['side_cavity_width_mm'],
              'usable_depth_mm':round(cut_end-rabbet_floor,3),
              'bottom_bezel_front_height_mm':round(win_bot(bot_chin_front_z)-side_bottom,3) if bot_overlap>0 else 0.0,
              'bottom_bezel_back_height_mm':round(win_bot(lamp_back)-side_bottom,3) if bot_overlap>0 else 0.0,
              'bottom_bezel_thickness_mm':round(bot_thick,3) if bot_overlap>0 else 0.0,
              'bottom_bezel_front_z_mm':round(bot_chin_front_z,3) if bot_overlap>0 else 0.0,
              'diffuser_front_z_mm':diff_z,'side_slot_x_mm':(channel_inner_x+channel_outer_x)/2,
              'lamp_y_mm':(lamp_bottom+top_y)/2}
    return shell.clean(),led_info


def base_plate(p,ref,gauge=False):
    # Preserve the reference foot's mounting position and exact 3.5 mm bolt clamping stack (2.5 mm floor + 1 mm pad).
    depth=1.6 if gauge else p['front_adapter_thickness']
    z=0 if gauge else p['neck_front_z_mm'];y=0 if gauge else p['mount_hole_y_mm']
    cb_depth=p.get('universal_mount_interface',{}).get('ddpro_counterbore_depth_mm',4.5)
    points=ref['mounting_foot_xy_relative_to_hole_midpoint']
    profile=cq.Workplane('XY',origin=(0,y,z))
    if gauge:
        profile=profile.polyline(points).close()
    else:
        cut_y=max(point[1] for point in points)
        right=next(i for i,point in enumerate(points) if point[0]>0 and abs(point[1]-cut_y)<.001)
        left=next(i for i,point in enumerate(points) if point[0]<0 and abs(point[1]-cut_y)<.001)
        rx,ry=points[right];lx,ly=points[left]
        right_slope=(rx-points[right-1][0])/(ry-points[right-1][1])
        left_slope=(lx-points[left+1][0])/(ly-points[left+1][1])
        half=p['neck_width']/2;top=cut_y+p['base_shoulder_rise_mm']
        lead=p['base_shoulder_lead_mm'];finish=p['base_shoulder_end_tangent_mm']
        profile=profile.polyline(points[:right+1])
        profile=profile.bezier([(rx+right_slope*lead,ry+lead),(half,top-finish),(half,top)],includeCurrent=True)
        profile=profile.lineTo(-half,top)
        profile=profile.bezier([(-half,top-finish),(lx+left_slope*lead,ly+lead),(lx,ly)],includeCurrent=True)
        profile=profile.polyline(points[left+1:],includeCurrent=True).close()
    shape=profile.extrude(depth)
    for sign in [-1,1]:
        x=sign*p['front_hole_nominal_pitch']/2
        if not gauge:shape=shape.union(core.cyl(x,y,7,1.1,z+depth-.1))
        shape=shape.cut(core.cyl(x,y,3.5,depth+3,z-1))
        if not gauge:shape=shape.cut(core.cyl(x,y,5.5,cb_depth+.01,z-.01))
    return shape.clean()


def ddpro_adapter(p,ref):
    """Replaceable slim 5.5 mm solid flat-printable DD Pro base adapter mating to the universal 36x16 4xM4 hub."""
    um=p['universal_mount_interface']
    depth=um['adapter_thickness_mm']
    z=p['neck_front_z_mm']
    plate=base_plate(p,ref)
    hub_world_y=p['screen_center_y_mm']+um['hub_center_y_mm']
    flange=core.rounded(um['hub_width_mm'],um['hub_height_mm'],4.0,depth,z).translate((0,hub_world_y,0))
    # Continuous solid 5.5 mm coplanar spine joining the curved DD Pro foot shoulders to the upper universal flange.
    spine_bot=p['mount_hole_y_mm']+12.0+p['base_shoulder_rise_mm']-4.0
    spine_top=hub_world_y
    spine=box(0,(spine_bot+spine_top)/2,z,p['neck_width'],spine_top-spine_bot,depth)
    flare_bot=hub_world_y-um['hub_height_mm']/2-12.0;flare_top=hub_world_y-um['hub_height_mm']/2+1.0
    hw_s=p['neck_width']/2;hw_f=um['hub_width_mm']/2-3.0
    flare_pts=[(-hw_s,flare_bot),(hw_s,flare_bot),(hw_f,flare_top),(-hw_f,flare_top)]
    flare=cq.Workplane('XY',origin=(0,0,z)).polyline(flare_pts).close().extrude(depth)
    adapter=plate.union(spine).union(flare).union(flange).clean()
    # Matching central alignment pocket on front mating face (Z = z to z+1.65 mm).
    c=um['alignment_pocket_xy_clearance_mm']
    pocket=core.rounded(um['alignment_key_width_mm']+2*c,um['alignment_key_height_mm']+2*c,
                        um['alignment_key_radius_mm']+c,um['alignment_key_depth_mm']+.25,z-.05).translate((0,hub_world_y,0))
    adapter=adapter.cut(pocket)
    # 4x M4 clearance bores + rear flat-bottom counterbores (2.7 mm solid clamping floor for M4x8 bolts).
    cb_d=um['adapter_counterbore_depth_mm'];cb_r=um['adapter_counterbore_diameter_mm']/2
    for sx in [-1,1]:
        mx=sx*um['bolt_pitch_x_mm']/2
        for sy in [-1,1]:
            my=hub_world_y+sy*um['bolt_pitch_y_mm']/2
            adapter=adapter.cut(core.cyl(mx,my,um['adapter_bolt_clearance_mm']/2,depth+3,z-1))
            adapter=adapter.cut(core.cyl(mx,my,cb_r,cb_d+.5,z+depth-cb_d))
    assert adapter.val().isValid() and len(adapter.solids().vals())==1,'Adapter must be ONE solid'
    return adapter.clean()


def screen_gauge(p):
    g=core.rounded(146.2,85.65,4,1.6).cut(core.rounded(108,47,3,3,-.5))
    for x in [-p['lcd_pitch_x']/2,p['lcd_pitch_x']/2]:
        for y in [-p['lcd_pitch_y']/2,p['lcd_pitch_y']/2]:g=g.cut(core.cyl(x,y,p['lcd_clearance']/2,3,-.5))
    return g


def glass_fit_gauge(p):
    # A thin outline coupon checks the actual glass including all four corners.
    outer=core.rounded(p['body_width'],p['body_height'],p['body_radius'],1.6)
    inner=core.rounded(p['body_width']-2*p['wall'],p['body_height']-2*p['wall'],
        p['body_radius']-p['wall'],3,-.5)
    return outer.cut(inner)


def round_connections(model,p):
    def tapered_fillet(plane_z,profiles,direction):
        # Quarter-circle cross sections fade out smoothly before nearby edges
        # and screw seats; a global edge fillet would alter those mating faces.
        wires=[];x=p['neck_width']/2
        for y,radius in profiles:
            middle=(x+radius*(1-math.sqrt(.5)),plane_z+direction*radius*(1-math.sqrt(.5)))
            wire=cq.Workplane('XZ',origin=(0,y,0)).moveTo(x,plane_z+direction*radius)
            wire=wire.threePointArc(middle,(x+radius,plane_z)).lineTo(x,plane_z).close().val()
            wires.append(wire)
        return cq.Workplane('XY').add(cq.Solid.makeLoft(wires,ruled=False))

    z=p['screen_front_z_mm']+p['rear_inner_z']+p['back_thickness']
    pod_bottom=p['screen_center_y_mm']+p['body_bottom_y']
    hub_low=p['screen_center_y_mm']+p['rear_spreader_center_y']-p['rear_spreader_height']/2
    lower=tapered_fillet(z,[(pod_bottom+1.5,.05),(pod_bottom+4.5,2.2),(hub_low-2.0,2.2),(hub_low+.2,.05)],1)
    model=model.union(lower).union(lower.mirror('YZ')).clean()
    assert model.val().isValid() and len(model.solids().vals())==1
    return model


def print_pose(shape):
    # Side-on keeps the long load path in the layer plane. Diagonal placement
    # keeps the fixed-height silhouette inside a 220 x 220 mm bed.
    shape=shape.rotate((0,0,0),(0,1,0),-90).rotate((0,0,0),(0,0,1),45)
    box=shape.val().BoundingBox()
    return shape.translate((-box.xmin,-box.ymin,-box.zmin))


def build(p,out,step_path=None):
    if not __debug__:
        raise RuntimeError("Geometry checks require assertions. Run without -O.")
    if step_path is None:
        step_path=HERE.parent/"reference"/"esp32-s3-touch-lcd-7.stp"
    out.mkdir(parents=True,exist_ok=True)
    ref=json.loads((HERE/'reference-mount-measurements.json').read_text(encoding='utf-8'))
    pod=p['stepped_pod'];led=p['integrated_led']
    assert abs((p['rear_inner_z']-p['controller_rear_z_assumed'])-p['component_clearance_requested_mm'])<1e-6 and p['component_clearance_requested_mm']>0
    support_length=p['rear_inner_z']-p['stud_seating_z_assumed']
    assert support_length>0
    assert p['stud_root_height']<=support_length
    assert p['lcd_counterbore_root_reinforcement']<=support_length
    clearance=p['glass_xy_clearance_per_side_mm']
    assert abs(p['body_width']-2*p['wall']-p['lens_width']-2*clearance)<.001
    assert abs(p['body_height']-2*p['wall']-p['lens_height']-2*clearance)<.001
    assert p['front_rim_z']==-p['protective_rim_above_glass_mm']
    local_shell,led_info=enclosure(p)
    back=p['rear_inner_z']+p['back_thickness']
    boss_top=back+pod['boss_outer_protrusion_mm']
    rim_outer=p['rim_inner_z']+p['rim_back_thickness']
    um=p['universal_mount_interface']
    shell=pose(local_shell,p)
    adapter=ddpro_adapter(p,ref)
    assert shell.val().isValid() and len(shell.solids().vals())==1,'Main DDU shell must be ONE solid'
    assert adapter.val().isValid() and len(adapter.solids().vals())==1,'DD Pro adapter must be ONE solid'
    # Verify exact zero-interference fit between the modular shell alignment key and adapter pocket.
    interpart_clash=round(volume(shell.intersect(adapter)),6)
    assert interpart_clash<.001,('Shell and DD Pro adapter collide:',interpart_clash)
    model=shell.union(adapter).clean()
    diffuser=led_info['diffuser']
    diff_bb=diffuser.val().BoundingBox()
    diff_dims=[round(getattr(diff_bb,a+'len'),3) for a in 'xyz']
    report={'revision':p['revision'],'units':'mm','physical_fit_verified':False,'parameters':p,'parts':{},
        'main_solid_count':2,'modular_base_mount':True,'interpart_clash_mm3':interpart_clash,
        'integral_lcd_standoffs':4,'integral_base_contact_pads':2,
        'separate_structural_fasteners':4,
        'hardware_required':'4x M3x6 or M3x8 LCD screws + 4x M4x8 screws & 4x DIN 934 M4 hex nuts (slim modular mount) + 2x DD Pro base screws + 1 mm U-diffuser sheet',
        'component_clearance_mm':p['component_clearance_requested_mm'],'fixed_pose':{'screen_center_above_mount_holes_mm':p['screen_center_above_mount_holes_mm'],'tilt_deg':p['fixed_tilt_deg']},
        'lcd_hole_center_x':hole_x(p),'lcd_hole_center_y':hole_y(p),'universal_mount_interface':um,'reference_mount':ref,
        'integrated_led_summary':{
            'monolithic_one_piece':True,'loading_direction':'slide upward from open bottom along twin brass-post guide rails',
            'diffuser_mount':'1.2 mm deep flush recessed rabbet (1.0 mm full perimeter tape shelf, 0.2 mm XY drop-in clearance)',
            'rabbet_depth_mm':led_info['rabbet_depth_mm'],'rabbet_shelf_width_mm':led_info['rabbet_shelf_width_mm'],
            'lamp_front_z_mm':led_info['lamp_front_z_mm'],'lamp_back_z_mm':led_info['lamp_back_z_mm'],
            'usable_depth_mm':led_info['usable_depth_mm'],'front_top_opening_height_mm':led_info['front_top_opening_height_mm'],
            'side_opening_width_mm':led_info['side_opening_width_mm'],
            'bottom_bezel_front_height_mm':led_info['bottom_bezel_front_height_mm'],
            'bottom_bezel_back_height_mm':led_info['bottom_bezel_back_height_mm'],
            'bottom_bezel_thickness_mm':led_info['bottom_bezel_thickness_mm'],
            'bottom_bezel_front_z_mm':led_info['bottom_bezel_front_z_mm'],'diffuser_dimensions_mm':diff_dims,
            'diffuser_front_z_mm':led_info['diffuser_front_z_mm'],'side_slot_x_mm':led_info['side_slot_x_mm'],
            'lamp_y_mm':led_info['lamp_y_mm'],'channel_top_y_mm':led_info['channel_top_y_mm'],
            'channel_bottom_y_mm':led_info['channel_bottom_y_mm'],
            'wire_route':f'100% internal 45-deg mitered 8x2.6 mm chute at x={led["internal_wire_channel"]["x_mm"]:g} mm (above Sensor AD GPIO6 & I2C 5V)'},
        'pending_measurements':['screen M3 thread depth and fit tolerance','glass-to-backplate registration','actual DD Pro insert engagement and shaft-relative location','QR2 and paddle swept envelope','LED strip thickness and single-USB current limit']}
    report['depth_reference']=p['depth_reference']
    dx=hole_x(p);dy=p.get('lcd_hole_shift_up_mm',0)
    moved=lcd_points(p);before=[(x-dx,y-dy) for x,y in moved]
    assert all(abs((x-a)-dx)<1e-6 and abs((y-b)-dy)<1e-6 for (x,y),(a,b) in zip(moved,before))
    assert abs(moved[2][0]-moved[0][0]-p['lcd_pitch_x'])<1e-6
    assert abs(moved[1][1]-moved[0][1]-p['lcd_pitch_y'])<1e-6
    if 'lcd_glass_registration' in p:
        registration=p['lcd_glass_registration']
        edges=registration['source_glass_edge_distances_mm']
        source_w,source_h=registration['source_glass_width_height_mm']
        assert abs(edges['PCB_TypeC_side']+p['lcd_pitch_x']+edges['opposite_side']-source_w)<1e-6
        assert abs(edges['ribbon_side']+p['lcd_pitch_y']+edges['opposite_ribbon_side']-source_h)<1e-6
        expected_x=-usb_side_sign(p)*(edges['PCB_TypeC_side']-edges['opposite_side'])/2
        expected_y=registration['vertical_hold_center_y_mm']
        assert abs(hole_x(p)-expected_x)<1e-6 and abs(hole_y(p)-expected_y)<1e-6
        assert registration['preserved_case_opening_width_height_mm']==[p['body_width']-2*p['wall'],p['body_height']-2*p['wall']]
        report['lcd_glass_registration']=registration
    report['lcd_hole_registration']={
        'basis':p.get('lcd_hole_shift_basis',{}),'front_view_left_up_mm':[dx,dy],
        'rear_view_x_y_delta_mm':[dx,dy],'pitch_mm':[p['lcd_pitch_x'],p['lcd_pitch_y']],
        'old_centers_rear_view_mm':[[round(x,5),round(y,5)] for x,y in before],
        'new_centers_rear_view_mm':[[round(x,5),round(y,5)] for x,y in moved],
        'glass_edge_to_hole_center_mm':{'rear_left':p['lens_width']/2+min(x for x,y in moved),
            'rear_right':p['lens_width']/2-max(x for x,y in moved),
            'top':p['lens_height']/2-max(y for y in [y for _,y in moved]),
            'bottom':p['lens_height']/2+min(y for _,y in moved)},
        'physical_fit_verified':False}
    report['lcd_hole_registration']['inner_edge_to_hole_center_mm']={
        key:round(value+clearance,5) for key,value in report['lcd_hole_registration']['glass_edge_to_hole_center_mm'].items()}
    report['screen_edge_wrap']={'outer_width_mm':p['body_width'],'outer_height_mm':round(p['body_top_y']-p['body_bottom_y'],3),
        'opening_width_mm':p['body_width']-2*p['wall'],'opening_height_mm':p['body_height']-2*p['wall'],
        'per_side_clearance_mm':clearance,'wall_mm':p['wall'],'raised_rim_mm':-p['front_rim_z'],
        'outer_wing_depth_with_led_mm':round(rim_outer-led_info['lamp_front_z_mm'],3),
        'center_pod_depth_with_led_mm':round(back-led_info['lamp_front_z_mm'],3),
        'bottom_slide_loading':True,'overlaps_black_border_only':True,'extra_fasteners':0}
    report['integral_support_length_mm']=support_length
    floor_z=boss_top-p['lcd_counterbore_depth']
    report['depth_stack_check']={'front_glass_datum_mm':0,'led_front_mm':led_info['lamp_front_z_mm'],
        'diffuser_front_mm':led_info['diffuser_front_z_mm'],'brass_post_face_mm':p['stud_seating_z_assumed'],
        'rim_inner_wall_mm':p['rim_inner_z'],'rim_outer_wall_mm':rim_outer,
        'rim_wing_depth_with_led_mm':round(rim_outer-led_info['lamp_front_z_mm'],3),
        'support_length_mm':support_length,'inner_wall_mm':p['rear_inner_z'],'outer_wall_mm':back,
        'screw_boss_outer_mm':boss_top,'printed_body_depth_mm':round(back-led_info['lamp_front_z_mm'],3),
        'hy20_corridor_inner_mm':pod.get('hy20_plug_corridor',{}).get('inner_z_mm',p['rear_inner_z']),
        'hy20_corridor_outer_mm':pod.get('hy20_plug_corridor',{}).get('outer_z_mm',back),
        'M3_head_seat_to_brass_face_mm':round(floor_z-p['stud_seating_z_assumed'],3)}
    report['height_reference']=p['height_reference']
    report['connection_blends']={'lower_spine_nominal_radius_mm':2.2,'rib_height_mm':pod['rib_height_mm'],
        'rib_width_mm':pod['rib_width_mm'],'method':'tapered X-frame stiffening ribs + twin internal brass-post guide rails'}
    report['base_outline_transition']={'type':'broad tangent curved shoulders with central weight-relief slot',
        'rise_above_old_foot_top_mm':p['base_shoulder_rise_mm'],
        'start_above_mount_holes_mm':12,'end_above_mount_holes_mm':12+p['base_shoulder_rise_mm'],
        'upper_neck_width_mm':p['neck_width'],'mount_pitch_mm':p['front_hole_nominal_pitch'],
        'bore_mm':7,'head_recess_mm':[11,4.5]}
    report['base_reference']={key:p[key] for key in ['base_top_y_assumed','base_height','base_width','base_depth','wheel_axle_y_assumed']}
    report['base_reference']['base_front_z_assumed']=-20.0

    # Electronics, real official Waveshare 3D STEP, glass, optical sight-line, wire-channel, and bottom-slide insertion checks.
    pcb=controller_reference(p);report['controller_reference']=pcb
    pcb_x,pcb_y=pcb['center_x_mm'],pcb['center_y_mm']
    pcb_left=pcb_x-pcb['width_mm']/2;pcb_right=pcb_x+pcb['width_mm']/2
    pcb_top=pcb_y+pcb['height_mm']/2;pcb_bot=pcb_y-pcb['height_mm']/2
    glass_local=core.rounded(p['lens_width'],p['lens_height'],p['lens_radius_assumed'],1.8)
    lcd_local=core.rounded(p['backplate_width'],p['backplate_height'],2,5.0,0.0)
    # Build exact STEP-derived PCBA + tall rear socket envelopes (official PDF: PCB front 8.50, back 10.10, PH2.0 top 18.40 mm).
    pcb_board_local=box(pcb_x,pcb_y,8.50,pcb['width_mm'],pcb['height_mm'],1.60)
    def step_box(sx0,sx1,sy0,sy1,sz0,sz1,flip_y=False):
        ex0,ex1=pcb_right-sx1,pcb_right-sx0
        ey0,ey1=pcb_top-sy1,pcb_top-sy0
        if flip_y:
            ey0,ey1=-ey1,-ey0
        return box((ex0+ex1)/2,(ey0+ey1)/2,sz0+10.10,ex1-ex0,ey1-ey0,sz1-sz0)
    real_step_specs=[
        (-0.01,106.01,-0.01,73.01,-1.60,0.00),   # Main PCB (8.50..10.10)
        (3.48,19.28,6.79,24.39,0.80,3.10),       # ESP32-S3 shield (10.90..13.20)
        (0.02,7.55,30.95,40.53,-0.91,3.25),      # Type-C USB (9.19..13.35)
        (0.02,7.55,46.05,55.63,-0.91,3.25),      # Type-C UART1 (9.19..13.35)
        (0.59,5.59,58.91,68.91,-1.35,8.30),      # PH2.0 UART2 (8.75..18.40)
        (10.76,26.86,57.91,72.92,-0.60,1.85),    # MicroSD slot (9.50..11.95)
        (100.48,105.48,56.05,64.05,-1.35,8.30),  # PH2.0 Sensor AD (8.75..18.40)
        (100.52,105.52,49.88,55.88,-1.35,8.30),  # PH2.0 CAN (8.75..18.40)
        (100.52,105.52,39.71,49.71,-1.35,8.30),  # PH2.0 I2C (8.75..18.40)
        (100.50,105.50,33.59,39.59,-1.35,8.30),  # PH2.0 RS-485 (8.75..18.40)
        (95.70,103.71,23.05,32.55,0.00,5.70),    # Battery JST (10.10..15.80)
        (83.63,102.90,7.40,8.69,0.00,6.00),      # CAN/RS-485 pins + jumper caps (10.10..16.10)
        (45.05,74.34,-0.66,5.10,-3.45,3.60),     # BOOT / RESET / UART switch (6.65..13.70)
    ]
    pcb_local=pcb_board_local
    pcb_flip_local=box(pcb_x,-pcb_y,8.50,pcb['width_mm'],pcb['height_mm'],1.60)
    for spec_item in real_step_specs[1:]:
        pcb_local=pcb_local.union(step_box(*spec_item,flip_y=False))
        pcb_flip_local=pcb_flip_local.union(step_box(*spec_item,flip_y=True))
    # True vertical (+Z rear-entry) plugged-in HY2.0 female connectors + 5.3 mm 90-deg wire bend envelope
    # on ALL 4 left-side sockets (Sensor AD, CAN, I2C, RS-485: X in [-51.2,-44.8], Y in [-17.5,+13.6], Z=18.4..25.4 mm).
    led_ph20_plugs=box(-48.0,-1.95,18.40,6.4,31.1,7.0)
    # Plugged-in Type-C cable boots on BOTH USB (Y=11.11) & UART1 (Y=-3.99), Z=11.27 +/- 3.75 (7.5 mm thick boot!).
    usbc_plugs=(box(usb_side_sign(p)*85.0,11.11,11.27-3.75,60.0,12.0,7.5)
                .union(box(usb_side_sign(p)*85.0,-3.99,11.27-3.75,60.0,12.0,7.5)))
    # Direct exact BRep collision check against the imported official 833-solid Waveshare STEP file!
    step_clash_mm3=0.0;step_solid_count=0;step_zmax_mm=0.0
    if step_path.exists():
        ws_step=cq.importers.importStep(str(step_path))
        ws_reg=ws_step.rotate((0,0,0),(0,0,1),180).translate((pcb_right,pcb_top,10.10))
        ws_bb=ws_reg.val().BoundingBox()
        step_zmax_mm=round(ws_bb.zmax,3)
        shell_solid=local_shell.val()
        ws_solids=ws_reg.solids().vals()
        step_solid_count=len(ws_solids)
        assert step_solid_count, "No solids in reference STEP"
        # Check each solid once. The STEP covers the PCB only. Glass, posts,
        # cables and moving parts are still approximated by the proxies below.
        for solid in ws_solids:
            overlap=shell_solid.intersect(solid).Volume()
            if overlap>1e-6:
                step_clash_mm3+=overlap
        assert step_clash_mm3<.001,f'Real official Waveshare STEP collides with shell: {step_clash_mm3:.4f} mm3'
    else:
        print('SKIP: optional board STEP missing. Only proxy clearances will be checked.', flush=True)
    report['official_step_verification']={
        'step_file':step_path.name,
        'checked':step_solid_count>0,
        'solid_count':step_solid_count,
        'registered_pcb_xy_mm':[round(pcb_left,3),round(pcb_right,3),round(pcb_bot,3),round(pcb_top,3)],
        'registered_pcb_front_back_z_mm':[8.5,10.1],
        'tallest_step_socket_z_mm':step_zmax_mm if step_solid_count else None,
        'rear_inner_wall_z_mm':p['rear_inner_z'],
        'actual_socket_clearance_mm':round(p['rear_inner_z']-step_zmax_mm,3) if step_solid_count else None,
        'brass_standoff_face_z_mm':p['stud_seating_z_assumed'],
        'step_intersection_mm3':round(step_clash_mm3,6) if step_solid_count else None,
    }
    brass_all=None
    for bx,by in moved:
        post_b=core.cyl(bx,by,3.5,p['stud_seating_z_assumed']-4.5,4.5)
        brass_all=post_b if brass_all is None else brass_all.union(post_b)
    screen_full_local=glass_local.union(lcd_local).union(pcb_local).union(pcb_flip_local).union(brass_all).union(led_ph20_plugs)
    # 20-degree combined vertical + horizontal viewing frustum protecting active display.
    est_top=p['lens_height']/2-led['user_top_black_border_mm']
    est_half_w=p['lens_width']/2-led['user_side_black_border_mm']
    act_bot=(p['active_bottom_border']-p['active_top_border'])/2-p['active_height']/2
    tang=math.tan(math.radians(led['view_angle_deg']));vf=-20.0
    rw=cq.Workplane('XY').center(0,(est_top+act_bot)/2).rect(2*est_half_w,est_top-act_bot).val()
    fw=cq.Workplane('XY',origin=(0,0,vf)).center(0,((est_top-vf*tang)+(act_bot+vf*tang))/2).rect(
        2*(est_half_w-vf*tang),(est_top-vf*tang)-(act_bot+vf*tang)).val()
    view_frustum_local=cq.Workplane('XY').add(cq.Solid.makeLoft([rw,fw],ruled=True))
    glass_gap_local=core.rounded(p['lens_width'],p['lens_height'],p['lens_radius_assumed'],
                                 led['glass_standoff_mm'],-led['glass_standoff_mm'])
    proxies={
        'glass':pose(glass_local,p),
        'glass_front_air_gap':pose(glass_gap_local,p),
        'active_display_opening':pose(cq.Workplane('XY',origin=(0,(p['active_bottom_border']-p['active_top_border'])/2,-20)).box(
            p['active_width'],p['active_height'],21,centered=(True,True,False)),p),
        'combined_view_frustum_20deg':pose(view_frustum_local,p),
        'metal_backing':pose(core.rounded(p['backplate_width'],p['backplate_height'],2,2,2.5),p),
        'tp_lcd_5mm_official':pose(lcd_local,p),
        'controller_real_step_envelope':pose(pcb_local,p),
        'controller_flipped_y':pose(pcb_flip_local,p),
        'controller_headroom':pose(cq.Workplane('XY',origin=(pcb_x,pcb_y,p['controller_rear_z_assumed'])).box(pcb['width_mm'],pcb['height_mm'],p['component_clearance_requested_mm'],centered=(True,True,False)),p),
        'plugged_LED_HY20_vertical_plugs_and_bend':pose(led_ph20_plugs,p),
        'diffuser_no_case_clash':pose(diffuser,p),
        'base':core.rounded(p['base_width'],p['base_height'],8,p['base_depth'],-20).translate((0,p['base_top_y_assumed']-p['base_height']/2,0)),
        'shaft':core.cyl(0,p['wheel_axle_y_assumed'],p['shaft_clearance_radius_assumed'],120,-70),
        'qr2_collar':core.cyl(0,p['wheel_axle_y_assumed'],p['qr2_clearance_radius_assumed'],80,-130),
        'USB_side_window_dual_TypeC_access':pose(usbc_plugs,p),
    }
    # Sample complete bottom-slide screen+PCB+brass-post assembly from -140 mm up to seated (0 mm).
    for slide_dy in [0,-5,-15,-35,-65,-100,-140]:
        proxies[f'bottom_slide_insertion_{abs(slide_dy)}mm']=pose(screen_full_local.translate((0,slide_dy,0)),p)
    report['proxy_intersections']={name:round(volume(model.intersect(proxy)),6) for name,proxy in proxies.items()}
    assert all(v<.01 for v in report['proxy_intersections'].values()),report['proxy_intersections']
    # Verify 1 mm diffuser sits 100% flush inside the rabbet, clears the 20-deg viewing frustum,
    # and has solid rabbet-shelf bearing beneath its perimeter (0.2 mm tape gap below diffuser).
    assert abs(diff_bb.zmin-led_info['lamp_front_z_mm'])<1e-6,'Diffuser must sit flush with lamp front face'
    assert volume(diffuser.intersect(view_frustum_local))<.001,'Diffuser blocks 20-deg viewing frustum'
    shelf_probe_z=led_info['rabbet_floor_z_mm']+.2
    for sx,sy in [(0,led_info['channel_top_y_mm']+.5),(led_info['channel_outer_x_mm']+.5,0),
                  (-led_info['channel_outer_x_mm']-.5,0),(led_info['channel_inner_x_mm']-.5,0),
                  (-led_info['channel_inner_x_mm']+.5,0)]:
        sp=core.cyl(sx,sy,.2,.2,shelf_probe_z)
        assert volume(sp.cut(local_shell))<.001,(sx,sy,'Missing diffuser rabbet shelf support')
    # Verify bottom front bezel bar exists solidly in front of glass while Z>=0 stays open for slide-in.
    if led.get('bottom_bezel_overlap_mm',0)>0:
        bot_t=led.get('bottom_bezel_thickness_mm',led['lamp_depth_mm'])
        chin_solid=box(0,-52.5,led_info['lamp_back_z_mm']-bot_t+.25,120.0,3.0,bot_t-.5)
        assert abs(volume(local_shell.intersect(chin_solid))-volume(chin_solid))<.001,'Bottom front bezel bar must be solid'
        chin_slide_brass=box(0,-52.5,0.0,140.0,3.0,p['stud_seating_z_assumed'])
        assert volume(local_shell.intersect(chin_slide_brass))<.001,'Bottom slide-in channel for glass/brass posts behind chin must remain open'
        chin_slide_pcb=box(0,-52.5,0.0,112.0,3.0,p['rear_inner_z']-.2)
        assert volume(local_shell.intersect(chin_slide_pcb))<.001,'Bottom slide-in channel for PCB/sockets between guide rails must remain open'
    # Verify solid 2.0 mm back wall over the HY2.0 plug corridor.
    if pod.get('hy20_plug_corridor',{}).get('enabled'):
        hy20=pod['hy20_plug_corridor']
        hc_wall=box(hy20['center_x_mm'],-5.0,hy20['inner_z_mm']+.2,hy20['inner_width_mm']-1.0,20.0,
                    hy20['outer_z_mm']-hy20['inner_z_mm']-.4)
        assert abs(volume(local_shell.intersect(hc_wall))-volume(hc_wall))<.001,'HY2.0 plug corridor back wall must remain solid'
    # Verify internal board-to-LED wire tunnel connects PCB cavity straight to LED trough with closed exterior roof and zero glass contact.
    connected_void=led_info['inner_pod'].union(led_info['wire_path']).union(led_info['continuous_cavity'])
    assert len(connected_void.solids().vals())==1,'Internal wire tunnel must connect PCB cavity directly into LED trough'
    assert volume(led_info['wire_path'].intersect(glass_local))<.001,'Wire tunnel must never touch glass'
    assert volume(led_info['wire_path'].intersect(lcd_local))<.001,'Wire tunnel must never touch LCD'
    wc=led['internal_wire_channel']
    roof_probe=box(wc['x_mm'],wc['bottom_y_mm']+wc['height_mm']+1.0,led_info['lamp_back_z_mm']-led['lamp_back_wall_mm'],
                   wc['width_mm'],1.8,7.0-(led_info['lamp_back_z_mm']-led['lamp_back_wall_mm']))
    assert abs(volume(local_shell.intersect(roof_probe))-volume(roof_probe))<.001,'Wire tunnel must remain completely enclosed inside top wall'
    report['internal_wire_checks']={'connected_pcb_to_led_trough':True,'zero_glass_or_lcd_contact':True,'closed_exterior_skin':True}

    report['usb_side_wall_checks']=[]
    usb=p['usb_side_opening'];sign=usb_side_sign(p)
    for offset_y in [-20,0,20]:
        for z in [9.5,12.0,14.5,17.5,19.0]:
            frac=(z-rim_outer)/(back-rim_outer)
            wall_x=(pod['outer_base_width_mm']/2)*(1-frac)+(pod['outer_top_width_mm']/2)*frac-1.2
            x=sign*wall_x;y=usb['center_y_mm']+offset_y
            probe=core.cyl(x,y,.25,.3,z)
            assert volume(pose(probe,p).intersect(model))<.001,(x,y,z,'New USB side must be open')
            opposite=core.cyl(-x,y,.25,.3,z)
            assert volume(pose(opposite,p).cut(model))<.001,(x,y,z,'Opposite pod side must be closed')
            report['usb_side_wall_checks'].append({'y_mm':y,'z_mm':z,'new_side_open':True,'previous_side_filled':True})
    # Confirm top, left, and right walls exist and bottom opening is clear for slide-in.
    report['protective_rim_checks']=[]
    for x,y in [(p['lens_width']/2+clearance+p['wall']/2,0),(-p['lens_width']/2-clearance-p['wall']/2,0),
                (0,p['lens_height']/2+clearance+p['wall']/2)]:
        sample=core.cyl(x,y,.2,.2,p['front_rim_z']+.1)
        missing=volume(pose(sample,p).cut(model))
        assert missing<.001,(x,y,missing)
        report['protective_rim_checks'].append({'x_mm':x,'y_mm':y,'rim_present':True})
    # Explicitly check the user-measured brass posts.
    report['brass_post_checks']=[]
    for x,y in lcd_points(p):
        brass=core.cyl(x,y,3.5,p['stud_seating_z_assumed']-4.5,4.5)
        interference=volume(model.intersect(pose(brass,p)))
        assert interference<.001,(x,y,interference)
        report['brass_post_checks'].append({'x_mm':x,'y_mm':y,'face_from_glass_mm':p['stud_seating_z_assumed'],
            'printed_overlap_mm3':round(interference,6)})
    report['lcd_hole_checks']=[]
    adjust=p.get('lcd_adjustment',{})
    span=adjust.get('slot_center_span_y_mm',0)
    slot_width=adjust.get('slot_width_mm',p['lcd_clearance'])
    report['lcd_adjustment']=adjust
    clamp_floor_mm=round(floor_z-p['stud_seating_z_assumed'],3)
    report['lcd_counterbore']={'type':'flat-bottom vertical capsule recess on 1 mm local rear boss',
        'mouth_diameter_mm':p['lcd_counterbore_diameter'],'through_bore_mm':slot_width,
        'slot_width_length_mm':[slot_width,slot_width+span],
        'recess_width_length_mm':[p['lcd_counterbore_diameter'],p['lcd_counterbore_diameter']+span],
        'depth_mm':p['lcd_counterbore_depth'],
        'reinforced_floor_mm':clamp_floor_mm,
        'support_post_continues_below_floor':True,
        'head_envelope_mm':[p['lcd_screw_head_diameter'],p['lcd_screw_head_height']],
        'head_top_recess_mm':round(p['lcd_counterbore_depth']-p['lcd_screw_head_height'],3)}
    report['usb_access']={**p['usb_side_opening'],'checked_plug_envelope_mm':[60,12,8],
        'clearance_check':'full passage from PCB edge past outer thin wing; physical PCB socket alignment is not verified'}
    offsets=[(a,b) for a in [-adjust.get('usable_travel_x_each_way_mm',0),0,adjust.get('usable_travel_x_each_way_mm',0)]
                  for b in [-adjust.get('usable_travel_y_each_way_mm',0),0,adjust.get('usable_travel_y_each_way_mm',0)]]
    for x,y in lcd_points(p):
        support=lcd_slot(p,x,y,p['lcd_counterbore_diameter'],clamp_floor_mm,p['stud_seating_z_assumed']).cut(
            lcd_slot(p,x,y,slot_width,clamp_floor_mm+2,p['stud_seating_z_assumed']-1))
        assert volume(pose(support,p).cut(model))<.001
        samples=[]
        for ox,oy in offsets:
            xx,yy=x+ox,y+oy
            bore=core.cyl(xx,yy,1.5,boss_top-p['stud_seating_z_assumed']+2,p['stud_seating_z_assumed']-1)
            head=core.cyl(xx,yy,p['lcd_screw_head_diameter']/2,p['lcd_screw_head_height'],floor_z)
            tool=core.cyl(xx,yy,2,60,boss_top-report['lcd_counterbore']['head_top_recess_mm']-.1)
            brass=core.cyl(xx,yy,3.5,p['stud_seating_z_assumed']-4.5,4.5)
            assert volume(model.intersect(pose(bore.union(head).union(tool).union(brass),p)))<.001,(x,y,ox,oy)
            bearing=[]
            for diameter,z in [(adjust.get('minimum_screw_head_diameter_mm',5.5),floor_z-.1),
                               (adjust.get('brass_contact_diameter_check_mm',5.5),p['stud_seating_z_assumed'])]:
                probe=core.cyl(xx,yy,diameter/2,.1,z)
                area=volume(model.intersect(pose(probe,p)))/.1
                assert area>4.0,(x,y,ox,oy,area)
                bearing.append(round(area,3))
            samples.append({'offset_xy_mm':[ox,oy],'head_bearing_mm2':bearing[0],'brass_bearing_mm2':bearing[1]})
        report['lcd_hole_checks'].append({'x':x,'y':y,'slot_width_length_mm':[slot_width,slot_width+span],
            'head_checked_mm':p['lcd_screw_head_diameter'],'head_bearing':'two elongated reinforced ledges; no washer',
            'tool_diameter_mm':4,'tool_path_clear':True,'head_below_rear_face':True,'adjustment_samples':samples})
    report['base_fastener_checks']=[]
    cb_depth=um.get('ddpro_counterbore_depth_mm',4.5)
    seat_z=p['neck_front_z_mm']+cb_depth
    for sign in [-1,1]:
        x=sign*p['front_hole_nominal_pitch']/2;y=p['mount_hole_y_mm']
        head=core.cyl(x,y,5.35,4.3,seat_z-4.3).union(core.cyl(x,y,3.3,4,seat_z-.2))
        assert volume(head.intersect(model))<.001,(sign,'DD Pro bolt head collides')
        tool=core.cyl(x,y,3.5,60,seat_z-64.3)
        assert volume(tool.intersect(model))<.001,(sign,'DD Pro bolt tool path blocked')
        report['base_fastener_checks'].append({'x':x,'y':y,'bore_mm':7,'head_recess_mm':[11,cb_depth],'tool_diameter_mm':7,'tool_path_clear':True})
    # Verify 4x M4x8 modular mount bolts, side-load DIN 934 M4 hex nut insertion, PCB wall safety, and rear driver paths.
    report['modular_mount_checks']=[]
    hub_world_y=p['screen_center_y_mm']+um['hub_center_y_mm']
    nut_world_z=p['screen_front_z_mm']+back+um['nut_pocket_bottom_z_from_pod_mm']
    bolt_seat_z=p['neck_front_z_mm']+um['adapter_clamp_floor_mm']
    for sx in [-1,1]:
        mx=sx*um['bolt_pitch_x_mm']/2
        for sy in [-1,1]:
            my=hub_world_y+sy*um['bolt_pitch_y_mm']/2
            # M4x8 shank starts under head at bolt_seat_z (-29.8 mm) and goes 8 mm forward to -37.8 mm (Z_local=18.3 mm, safe!).
            shank=core.cyl(mx,my,2.0,8.0,bolt_seat_z-8.0)
            head=core.cyl(mx,my,3.8,4.0,bolt_seat_z+.05)
            tool=core.cyl(mx,my,3.5,60,p['neck_rear_z_mm'])
            assert volume(shank.union(head).union(tool).intersect(shell))<.001,(sx,sy,'M4x8 bolt hits shell')
            assert volume(shank.union(head).union(tool).intersect(adapter))<.001,(sx,sy,'M4x8 bolt hits adapter')
            # Side-load DIN 934 M4 hex nut (7.0 AF x 3.2 thick) swept from outside the hub into its captive seat.
            nut_sweep=box(sx*26.5,my,nut_world_z+.1,17.0,7.0,3.2)
            assert volume(nut_sweep.intersect(shell))<.001,(sx,sy,'M4 nut side insertion blocked')
            report['modular_mount_checks'].append({'x_mm':mx,'y_mm':round(my,3),'M4x8_clear':True,'nut_side_entry_clear':True,'tool_path_clear':True})
    parts={
        '01_monolithic_DDU_shell':(shell,1,'PETG / ASA','main','side'),
        '02_base_mount_DDPro':(adapter,1,'PETG / ASA','main','flat'),
        'fit_screen_M3_126.2x65.65':(screen_gauge(p),1,'PLA, fit gauge only','gauge','flat'),
        'fit_DDPro_55.65':(base_plate(p,ref,True),1,'PLA, fit gauge only','gauge','flat'),
        'fit_glass_outline_193.96x111.76':(glass_fit_gauge(p),1,'PLA, fit gauge only','gauge','flat'),
    }
    if adjust:
        x,y=lcd_points(p)[1]
        coupon=local_shell.intersect(cq.Workplane('XY',origin=(x,y,p['stud_seating_z_assumed'])).box(17,21,boss_top-p['stud_seating_z_assumed']+1,centered=(True,True,False)))
        parts['fit_LCD_adjustable_slot']=(coupon,1,'PETG / ASA, screw and brass contact trial','gauge','flat')
    for name,(shape,qty,material,kind,orient) in parts.items():
        assert shape.val().isValid() and len(shape.solids().vals())==1,name
        printable=print_pose(shape) if orient=='side' else core.print_pose(shape,'flat')
        stl=out/(name+'.stl');cq.exporters.export(printable,str(stl),tolerance=.005,angularTolerance=.05)
        cq.exporters.export(shape,str(out/(name+'.step')))
        mesh=trimesh.load_mesh(stl)
        assert mesh.is_watertight and mesh.is_volume,name
        assert max(mesh.extents[:2])<=p['print_bed_xy_mm'],mesh.extents
        report['parts'][name]={'quantity':qty,'role':kind,'material':material,'print_orientation':orient,
            'print_dimensions_mm':[round(float(v),3) for v in mesh.extents],
            'solid_count':1,'watertight':True,'volume_cm3':round(volume(shape)/1000,3)}
        print(name,report['parts'][name],flush=True)
    # Export 1 mm optical U-diffuser cutting DXF and reference STEP.
    flat_diff=core.print_pose(diffuser,'flat')
    cq.exporters.export(flat_diff.faces('<Z').wires(),str(out/'03_U_diffuser_outline_1mm.dxf'))
    normalize_cut_dxf(out/'03_U_diffuser_outline_1mm.dxf')
    cq.exporters.export(diffuser,str(out/'03_U_diffuser_reference.step'))
    report['installed_extents_mm']=[round(getattr(model.val().BoundingBox(),axis+'len'),3) for axis in 'xyz']
    meshes=out/'assembly_meshes';meshes.mkdir(exist_ok=True)
    cq.exporters.export(shell,str(meshes/'onepiece_body.stl'),tolerance=.005,angularTolerance=.05)
    cq.exporters.export(adapter,str(meshes/'ddpro_mount_adapter.stl'),tolerance=.005,angularTolerance=.05)
    cq.exporters.export(pose(diffuser,p),str(meshes/'diffuser_proxy.stl'),tolerance=.005,angularTolerance=.05)
    report['assembly_components']=[
        {'name':'onepiece_body','key':'01_monolithic_DDU_shell'},
        {'name':'ddpro_mount_adapter','key':'02_base_mount_DDPro'},
    ]
    assembly=cq.Assembly(name='APEX_DDPro_MODULAR_DDU')
    assembly.add(shell,name='01_monolithic_DDU_shell',color=cq.Color(.08,.11,.13))
    assembly.add(adapter,name='02_base_mount_DDPro',color=cq.Color(.18,.24,.28))
    assembly.add(pose(diffuser,p),name='03_U_diffuser_1mm',color=cq.Color(.85,.9,.92,.5))
    assembly.save(str(out/'assembly.step'))
    (out/'build-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    with (out/'print-parts.csv').open('w',newline='') as f:
        writer=csv.writer(f);writer.writerow(['part','qty','role','material','dimensions_mm'])
        for name,item in report['parts'].items():writer.writerow([name,item['quantity'],item['role'],item['material'],item['print_dimensions_mm']])
    print(f'PASS: MODULAR 2-part system (01 shell + 02 replaceable DD Pro adapter), model checks passed, '
          f'4xM4 captive nut side-entry + alignment key, bottom-slide sweep, 20-deg frustum, {diff_dims} mm flush U-diffuser.',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,default=HERE/'exports')
    parser.add_argument('--board-step',type=Path,help='Optional Waveshare PCBA STEP in its original orientation')
    args=parser.parse_args()
    if args.board_step and not args.board_step.is_file():
        parser.error('Could not find the requested board STEP')
    build(json.loads((HERE/'parameters.json').read_text(encoding='utf-8')),args.out,args.board_step)
