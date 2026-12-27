#include "race_model.h"
#include <math.h>
#include <string.h>

/* MAP1|track|total|offset|x,y;x,y;...  The plugin sends 64 points at a
 * time. Decode each whole chunk before changing the in-flight outline.
 * The visible line and the cars always use the same committed revision. */
typedef struct { int16_t x, y; } map_point_t;
typedef struct {
    int id, count;
    map_point_t points[RACE_MAP_MAX_POINTS];
} outline_t;
static outline_t pending, active;
static uint32_t generation;
static bool open_course;
static uint32_t seen[RACE_MAP_MAX_POINTS/32];
static int received;

static void restart(int id, int total)
{
    pending.id=id;
    pending.count=total;
    received=0;
    memset(seen,0,sizeof seen);
}

void race_map_clear(void)
{
    restart(0,0);
    if (active.id) {
        active.id=active.count=0;
        ++generation;
    }
}

bool race_map_has(int id) { return id>0 && active.id==id; }
int race_map_active_id(void) { return active.id; }
int race_map_active_count(void) { return active.count; }
uint32_t race_map_generation(void) { return generation; }

static bool component(const char **ptr,const char *end,int limit,int *out)
{
    const char *p=*ptr;
    if (p==end || *p<'0' || *p>'9') return false;
    int value=0;
    do {
        int digit=*p++-'0';
        if (value>(limit-digit)/10) return false;
        value=value*10+digit;
    } while (p<end && *p>='0' && *p<='9');
    *ptr=p;
    *out=value;
    return true;
}

bool race_map_accept(const char *line,size_t size)
{
    if (!line || size<11 || size>3072 || memcmp(line,"MAP1|",5)) return false;
    while (size && (line[size-1]=='\n' || line[size-1]=='\r')) size--;
    const char *p=line+5, *end=line+size;
    int id,total,offset;
    if (!component(&p,end,INT32_MAX,&id) || p==end || *p++!='|' ||
        !component(&p,end,RACE_MAP_MAX_POINTS,&total) || p==end || *p++!='|' ||
        !component(&p,end,RACE_MAP_MAX_POINTS,&offset) || p==end || *p++!='|') return false;
    if (!id && !total && !offset && p==end) { race_map_clear(); return true; }
    if (!id || total<32 || offset>=total || p==end) return false;

    map_point_t chunk[RACE_MAP_MAX_POINTS];
    int n=0;
    for (;;) {
        int x,y;
        if (offset+n>=total ||
            !component(&p,end,RACE_TRACK_WIDTH,&x) || p==end || *p++!=',' ||
            !component(&p,end,RACE_TRACK_HEIGHT,&y)) return false;
        chunk[n++]=(map_point_t){(int16_t)x,(int16_t)y};
        if (p==end) break;
        if (*p++!=';' || p==end) return false;
    }
    /* Serial and HTTP use ordered chunks. Offset zero starts a new upload
       even if the previous upload of the same track was interrupted. */
    if (!offset || id!=pending.id || total!=pending.count) restart(id,total);
    for (int j=0;j<n;j++) {
        int i=offset+j;
        uint32_t bit=1u<<(i&31);
        if (!(seen[i/32]&bit)) { seen[i/32]|=bit; ++received; }
        pending.points[i]=chunk[j];
    }
    if (received==total) {
        if (active.id!=id || active.count!=total ||
            memcmp(active.points,pending.points,sizeof(map_point_t)*total)) {
            active=pending;
            /* A point-to-point course (e.g. a hill climb) ends far from its start.
               The wire contains uniformly spaced points on a 1000 x 628 canvas. */
            map_point_t first=active.points[0], last=active.points[total-1];
            int dx=first.x-last.x, dy=first.y-last.y;
            open_course=total>=128 && dx*dx+dy*dy>200*200;
            ++generation;
        }
        restart(0,0);
    }
    return true;
}

void race_map_xy(int id,double progress,int *x,int *y)
{
    if (!race_map_has(id)) { race_track_xy(progress,x,y); return; }
    if (!isfinite(progress)) progress=0;
    if (open_course && progress>=1.0) {
        map_point_t last=active.points[active.count-1];
        *x=last.x; *y=last.y; return;
    }
    double index=open_course ? fmax(0.0,progress)*(active.count-1) :
                               (progress-floor(progress))*active.count;
    if (index>=active.count) index=0;
    int i=(int)index;
    map_point_t a=active.points[i], b=active.points[(i+1)%active.count];
    *x=(int)lround(a.x+(index-i)*(b.x-a.x));
    *y=(int)lround(a.y+(index-i)*(b.y-a.y));
}
