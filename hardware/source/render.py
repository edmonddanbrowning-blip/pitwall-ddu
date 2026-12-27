"""Render real printable meshes with clearly labelled fit-reference proxies."""
from pathlib import Path
import bpy
import json
import math
from mathutils import Vector

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
report=json.loads((HERE/'exports/build-report.json').read_text(encoding='utf-8'))
p=report['parameters'];m=report['base_reference']
usb_sign=p['usb_side_opening'].get('side_sign',-1)
OUT=HERE/'renders';OUT.mkdir(exist_ok=True)
bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False)
scene=bpy.context.scene
# Exclude workstation and timing information from exported PNG metadata.
for prop in scene.render.bl_rna.properties:
    if prop.identifier.startswith('use_stamp_') and prop.type == 'BOOLEAN' and not prop.is_readonly:
        setattr(scene.render, prop.identifier, False)
scene.unit_settings.system='METRIC';scene.unit_settings.length_unit='MILLIMETERS'
scene.render.engine='CYCLES';scene.cycles.samples=32;scene.cycles.use_denoising=True
scene.render.resolution_x=1500;scene.render.resolution_y=1200;scene.render.resolution_percentage=100
scene.world.color=(.24,.24,.24);scene.view_settings.view_transform='AgX'

def material(name,color,metal=0,rough=.45):
    mat=bpy.data.materials.new(name);mat.diffuse_color=(*color,1);mat.use_nodes=True
    bs=mat.node_tree.nodes.get('Principled BSDF');bs.inputs['Base Color'].default_value=(*color,1)
    bs.inputs['Metallic'].default_value=metal;bs.inputs['Roughness'].default_value=rough
    return mat

shell_mat=material('Printed rear shell / charcoal',(.055,.072,.080),.05,.43)
support_mat=material('Printed removable mount',(.09,.12,.14),.15,.38)
metal=material('Fasteners / satin steel',(.5,.55,.60),.8,.25)
brass_mat=material('Measured M3 brass posts',(.56,.32,.07),.8,.3)
glass_mat=material('Cover glass / proxy',(.006,.009,.015),.2,.2)
base_mat=material('DD Pro / simplified proxy',(.028,.038,.048),.5,.4)
rubber=material('QR2 and wheel / proxy',(.025,.03,.035),0,.6)
pcb_mat=material('PCB / proxy',(.012,.1,.2),0,.6)
teal=material('Measurement accent',(.05,.65,.50),.1,.35)
diffuser_mat=material('Milky U-diffuser / 1 mm',(.86,.90,.92),0,.35)
diffuser_mat.node_tree.nodes.get('Principled BSDF').inputs['Alpha'].default_value=.45

def em_mat(name,color,strength=2.2):
    m=material(name,color,0,.35)
    bs=m.node_tree.nodes.get('Principled BSDF')
    bs.inputs['Emission Color'].default_value=(*color,1)
    bs.inputs['Emission Strength'].default_value=strength
    return m
led_mats=[em_mat(f'LED_{i}',c) for i,c in enumerate([(.03,.85,.15),(1,.5,.01),(1,.04,.01),(.02,.4,1),(1,.28,.02)])]

def loc(v):return (v[0]/1000,-v[2]/1000,v[1]/1000)

def posed(x,y,z):
    a=math.radians(p['fixed_tilt_deg'])
    local_z=z-p['case_front_z']
    return (x,y*math.cos(a)-local_z*math.sin(a)+p['screen_center_y_mm'],
            y*math.sin(a)+local_z*math.cos(a)+p['screen_front_z_mm'])

def box(name,center,size,mat,bevel=0,moving=False):
    actual=posed(*center) if moving else center
    bpy.ops.mesh.primitive_cube_add(size=1,location=loc(actual));obj=bpy.context.object;obj.name=name
    obj.dimensions=(size[0]/1000,size[2]/1000,size[1]/1000)
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    if moving:obj.rotation_euler.x=math.radians(p['fixed_tilt_deg'])
    obj.data.materials.append(mat)
    if bevel:
        mod=obj.modifiers.new('Proxy edge rounding','BEVEL');mod.width=bevel/1000;mod.segments=3
        obj.modifiers.new('Weighted normals','WEIGHTED_NORMAL')
    return obj

def cylinder(name,center,r,depth,mat,axis='Z',moving=False):
    actual=posed(*center) if moving else center
    bpy.ops.mesh.primitive_cylinder_add(vertices=48,radius=r/1000,depth=depth/1000,location=loc(actual))
    obj=bpy.context.object;obj.name=name
    obj.rotation_euler=(math.pi/2+(math.radians(p['fixed_tilt_deg']) if moving else 0),0,0) if axis=='Z' else (0,math.pi/2,0)
    obj.data.materials.append(mat);return obj

parts=[]
for entry in report['assembly_components']:
    bpy.ops.wm.stl_import(filepath=str(HERE/'exports/assembly_meshes'/(entry['name']+'.stl')))
    obj=bpy.context.object;obj.name=entry['name'];obj.scale=(.001,.001,.001);obj.rotation_euler=(math.pi/2,0,0)
    obj.data.materials.clear()
    obj.data.materials.append(shell_mat if entry['name']=='onepiece_body' else support_mat)
    parts.append(obj)

cz=p['case_front_z'];cy=report['lcd_hole_center_y'];hx=report.get('lcd_hole_center_x',0)
screen_proxies=[]
# Use the same XY corner radius as the fit geometry. A cube bevel is capped by
# the 1.8 mm glass thickness and would falsely protrude through the new rim.
outline=[];radius=p['lens_radius_assumed'];width=p['lens_width'];height=p['lens_height']
for cx,cy_corner,angle0 in [(width/2-radius,height/2-radius,0),(-width/2+radius,height/2-radius,90),
                          (-width/2+radius,-height/2+radius,180),(width/2-radius,-height/2+radius,270)]:
    for j in range(17):
        angle=math.radians(angle0+j*90/16);outline.append((cx+radius*math.cos(angle),cy_corner+radius*math.sin(angle)))
vertices=[loc(posed(x,y,z)) for z in [cz,cz+1.8] for x,y in outline];count=len(outline)
faces=[tuple(range(count-1,-1,-1)),tuple(range(count,2*count))]+[(i,(i+1)%count,(i+1)%count+count,i+count) for i in range(count)]
glass_mesh=bpy.data.meshes.new('Cover glass XY outline');glass_mesh.from_pydata(vertices,[],faces)
glass=bpy.data.objects.new('Waveshare glass / nominal outline and rounded corners',glass_mesh)
scene.collection.objects.link(glass);glass.data.materials.append(glass_mat);screen_proxies.append(glass)
screen_proxies.append(box('LCD metal backing / thickness assumed',(0,0,cz+3.5),(165.72,97.6,2),metal,1,moving=True))
pcb=report.get('controller_reference',{'center_x_mm':2.04,'center_y_mm':10.35,'width_mm':106.01,'height_mm':73.0})
pcb_right=pcb['center_x_mm']+pcb['width_mm']/2;pcb_top=pcb['center_y_mm']+pcb['height_mm']/2
white_sock=material('PH2.0 white sockets / official STEP',(.86,.86,.84),0,.4)
screen_proxies.append(box('ESP32-S3 controller / official PDF+STEP Z=8.5..10.1 mm',
    (pcb['center_x_mm'],pcb['center_y_mm'],cz+9.3),(pcb['width_mm'],pcb['height_mm'],1.6),pcb_mat,.4,moving=True))
for sname,sx0,sx1,sy0,sy1,sz0,sz1,smat in [
    ('PH2.0_SensorAD',100.48,105.48,56.05,64.05,0.0,8.30,white_sock),
    ('PH2.0_CAN',100.52,105.52,49.88,55.88,0.0,8.30,white_sock),
    ('PH2.0_I2C',100.52,105.52,39.71,49.71,0.0,8.30,white_sock),
    ('PH2.0_RS485',100.50,105.50,33.59,39.59,0.0,8.30,white_sock),
    ('PH2.0_UART2',0.59,5.59,58.91,68.91,0.0,8.30,white_sock),
    ('Battery_JST',95.70,103.71,23.05,32.55,0.0,5.70,white_sock),
    ('TypeC_USB',0.02,7.55,30.95,40.53,-0.91,3.25,metal),
    ('TypeC_UART1',0.02,7.55,46.05,55.63,-0.91,3.25,metal),
]:
    ex=(pcb_right-sx1+pcb_right-sx0)/2;ey=(pcb_top-sy1+pcb_top-sy0)/2;ez=cz+10.10+(sz0+sz1)/2
    screen_proxies.append(box(sname,(ex,ey,ez),(sx1-sx0,sy1-sy0,sz1-sz0),smat,.2,moving=True))
for x in [hx-p['lcd_pitch_x']/2,hx+p['lcd_pitch_x']/2]:
    for y in [cy-p['lcd_pitch_y']/2,cy+p['lcd_pitch_y']/2]:
        brass_base=8.5;brass_face=p['stud_seating_z_assumed']
        screen_proxies.append(cylinder(f'LCD M3 brass post / official PDF face {brass_face:g} mm from glass',
            (x,y,cz+(brass_base+brass_face)/2),3.5,brass_face-brass_base,brass_mat,moving=True))
        # Flat-bottom round/pan or DIN 912 head seated in the deep boss counterbore.
        boss_top=p['rear_inner_z']+p['back_thickness']+p.get('stepped_pod',{}).get('boss_outer_protrusion_mm',0)
        head_z=cz+boss_top-p['lcd_counterbore_depth']+p['lcd_screw_head_height']/2
        screen_proxies.append(cylinder('LCD M3 head / recessed, no washer',(x,y,head_z),p['lcd_screw_head_diameter']/2,p['lcd_screw_head_height'],metal,moving=True))

# Actual LVGL screenshot on an undistorted active-area plane.
image_path=ROOT/'apps/simhub/assets/timing.png'
mat=bpy.data.materials.new('Native LVGL dashboard / illustration');mat.use_nodes=True
nodes=mat.node_tree.nodes;nodes.clear()
tex=nodes.new('ShaderNodeTexImage');tex.image=bpy.data.images.load(str(image_path));tex.image.pack()
tex.image.filepath='//../../../apps/simhub/assets/timing.png'
emission=nodes.new('ShaderNodeEmission');emission.inputs['Strength'].default_value=.65
output=nodes.new('ShaderNodeOutputMaterial');mat.node_tree.links.new(tex.outputs['Color'],emission.inputs['Color']);mat.node_tree.links.new(emission.outputs[0],output.inputs['Surface'])
w,h=p['active_width'],p['active_height'];yy=(p['active_bottom_border']-p['active_top_border'])/2
vertices=[loc(posed(x,y,cz-.02)) for x,y in [(w/2,yy-h/2),(-w/2,yy-h/2),(-w/2,yy+h/2),(w/2,yy+h/2)]]
mesh=bpy.data.meshes.new('Active area');mesh.from_pydata(vertices,[],[(0,1,2,3)]);mesh.uv_layers.new(name='UVMap')
for loop,uv in zip(mesh.uv_layers.active.data,[(0,0),(1,0),(1,1),(0,1)]):loop.uv=uv
display=bpy.data.objects.new('Pitwall LVGL simulator / screen outline per drawing',mesh);scene.collection.objects.link(display);display.data.materials.append(mat);screen_proxies.append(display)

# Companion 1 mm milky U-diffuser + illustrative 15+8+8 RGB shift/flag LEDs inside monolithic trough.
diff_stl=HERE/'exports/assembly_meshes/diffuser_proxy.stl'
if diff_stl.exists() and 'integrated_led_summary' in report:
    bpy.ops.wm.stl_import(filepath=str(diff_stl))
    dobj=bpy.context.object;dobj.name='U_diffuser_1mm';dobj.scale=(.001,.001,.001);dobj.rotation_euler=(math.pi/2,0,0)
    dobj.data.materials.clear();dobj.data.materials.append(diffuser_mat);screen_proxies.append(dobj)
    ls=report['integrated_led_summary'];led_cfg=p['integrated_led']
    led_h=min(1.5,max(.8,ls['usable_depth_mm']-.5))
    led_z=cz+ls['lamp_back_z_mm']-led_cfg['lamp_back_wall_mm']-led_h/2-.15
    top_n=led_cfg['top_led_count_preview'];side_n=led_cfg['side_led_count_preview']
    for i in range(top_n):
        screen_proxies.append(box(f'Optional_LED_top_{i}',((i-(top_n-1)/2)*10,ls['lamp_y_mm'],led_z),(5,5,led_h),led_mats[min(2,i*3//top_n)],0,moving=True))
    side_y=(ls['channel_bottom_y_mm']+ls['channel_top_y_mm']-14)/2
    for s_idx,sign in enumerate([-1,1]):
        for i in range(side_n):
            screen_proxies.append(box(f'Optional_LED_side_{s_idx}_{i}',(sign*ls['side_slot_x_mm'],side_y+(i-(side_n-1)/2)*10,led_z),(5,5,led_h),led_mats[3+s_idx],0,moving=True))

base_objects=[]
base_top=m['base_top_y_assumed'];base_bottom=base_top-m['base_height']
base_objects.append(box('DD Pro body / approximate placement',(0,(base_top+base_bottom)/2,m['base_front_z_assumed']+85),(160,163.5,170),base_mat,7))
base_objects.append(cylinder('Motor cover / reference only',(0,m['wheel_axle_y_assumed'],-23),64,6,base_mat))
base_objects.append(cylinder('Shaft / position unmeasured',(0,m['wheel_axle_y_assumed'],-58),12,64,metal))
base_objects.append(box('QR2 collar / illustrative only',(0,m['wheel_axle_y_assumed'],-97),(62,62,40),rubber,7))
for x in [-78,78]:
    for j in range(8):base_objects.append(box('Base cooling fin / reference',(x,base_bottom+13+j*18,64),(4,6,151),base_mat,.8))
# A simplified Formula silhouette, not a full paddle swept-volume model.
outline=[(-135,-10),(-130,-40),(-115,-65),(-93,-65),(-79,-40),(-74,-10),(-50,-5),(-42,-35),(42,-35),(50,-5),(74,-10),(79,-40),(93,-65),(115,-65),(130,-40),(135,-10),(130,36),(117,62),(93,64),(65,35),(38,28),(-38,28),(-65,35),(-93,64),(-117,62),(-130,36)]
verts=[loc((x,y+m['wheel_axle_y_assumed'],z)) for z in [p['wheel_plane_z_assumed']-3,p['wheel_plane_z_assumed']+3] for x,y in outline];n=len(outline)
faces=[tuple(range(n-1,-1,-1)),tuple(range(n,2*n))]+[(i,(i+1)%n,(i+1)%n+n,i+n) for i in range(n)]
mesh=bpy.data.meshes.new('Formula silhouette');mesh.from_pydata(verts,[],faces)
wheel=bpy.data.objects.new('Formula V2.5X / silhouette only',mesh);scene.collection.objects.link(wheel);wheel.data.materials.append(rubber);base_objects.append(wheel)

floor=box('Floor',(0,base_bottom-7,20),(1400,6,1300),material('Background',(.28,.31,.34),0,.8))
def light(name,position,energy,size):
    data=bpy.data.lights.new(name,'AREA');data.energy=energy;data.shape='DISK';data.size=size
    obj=bpy.data.objects.new(name,data);scene.collection.objects.link(obj);obj.location=position
    obj.rotation_euler=(Vector((0,0,-.04))-obj.location).to_track_quat('-Z','Y').to_euler()
light('Key',(.25,.35,.5),18,.35);light('Rear fill',(-.35,-.35,.2),20,.4);light('Rim',(.25,-.3,.45),22,.3)
camera_data=bpy.data.cameras.new('Camera');camera=bpy.data.objects.new('Camera',camera_data);scene.collection.objects.link(camera);scene.camera=camera
camera_data.type='ORTHO'
def view(name,position,target,scale):
    camera.location=position;camera.rotation_euler=(Vector(target)-camera.location).to_track_quat('-Z','Y').to_euler()
    camera_data.ortho_scale=scale;scene.render.filepath=str(OUT/(name+'.png'));bpy.ops.render.render(write_still=True)

# Front three-quarter view of the DDU before attaching it to the wheelbase.
for obj in base_objects+[floor]:obj.hide_render=True
scene.render.resolution_x=1760;scene.render.resolution_y=1080
scene.render.film_transparent=True
view('09_pitwall',(-.17,.53,.165),(0,.032,-.058),.254)
scene.render.film_transparent=False
scene.render.resolution_x=1500;scene.render.resolution_y=1200
for obj in base_objects+[floor]:obj.hide_render=False
view('01_installed_front',(.35,.48,.21),(0,-.02,-.095),.55)
bpy.ops.wm.save_as_mainfile(filepath=str(HERE/'exports/Pitwall_QR2.blend'))
for obj in base_objects+[floor]:obj.hide_render=True
view('02_onepiece_rear',(.30,-.48,.19),(0,.038,-.065),.285)
view('03_side_profile',(.52,-.08,.06),(0,.04,-.065),.28)
# Interior of the actual rear-shell mesh, with the electronics hidden.
for obj in parts:
    obj.hide_render=obj.name!='onepiece_body'
for obj in screen_proxies:obj.hide_render=True
view('04_integrated_standoffs',(.24,.42,.20),(0,.047,-.056),.245)
# Close view of the recessed slotted base mount.
for obj in parts:obj.hide_render=False
view('05_base_screw_access',(.20,.40,-.01),(0,.034,-.113),.145)
for obj in screen_proxies:obj.hide_render=False
usb_y=p['usb_side_opening']['native_connector_y_assumed_mm']
usb_z=p['usb_side_opening']['native_connector_z_assumed_mm']
box('Type-C plug / verified STEP alignment',(usb_sign*84,usb_y,cz+usb_z),(34,12,7.5),rubber,1,moving=True)
cylinder('USB cable / verified STEP alignment',posed(usb_sign*115,usb_y,cz+usb_z),2.5,45,rubber,axis='X')
view('06_USB_TypeC_access',(usb_sign*.48,.22,.12),(0,.049,-.055),.275)
view('07_front_protective_rim',(0,.48,-.004),(0,.052,p['screen_center_y_mm']/1000),.245)
# Rear view showing the central key and removable four-bolt adapter.
adapter_obj=next((o for o in parts if o.name=='ddpro_mount_adapter'),None)
if adapter_obj is not None:
    for obj in screen_proxies:obj.hide_render=True
    for obj in base_objects+[floor]:obj.hide_render=True
    adapter_obj.location.y-=.038
    view('08_modular_mount_exploded',(.34,-.46,.16),(0,.025,-.072),.30)
    adapter_obj.location.y+=.038
print('Rendered modular DDU shell, replaceable DD Pro adapter, and flush recessed diffuser.')
