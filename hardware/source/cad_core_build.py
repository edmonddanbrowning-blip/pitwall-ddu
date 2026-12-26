"""v0.29 primitives and print orientation. All model distances in mm."""
import cadquery as cq


def rounded(w,h,r,depth,z=0):
    return cq.Workplane('XY').rect(w,h).extrude(depth).edges('|Z').fillet(r).translate((0,0,z))

def cyl(x,y,r,depth,z=0):
    return cq.Workplane('XY').center(x,y).circle(r).extrude(depth).translate((0,0,z))

def slot(x,y,length,width,depth,z=0,angle=90):
    return cq.Workplane('XY').center(x,y).slot2D(length,width,angle).extrude(depth).translate((0,0,z))

def print_pose(part,orientation):
    if orientation=='side':part=part.rotate((0,0,0),(0,1,0),-90)
    if orientation=='back':part=part.rotate((0,0,0),(1,0,0),180)
    bb=part.val().BoundingBox();return part.translate((-bb.xmin,-bb.ymin,-bb.zmin))
