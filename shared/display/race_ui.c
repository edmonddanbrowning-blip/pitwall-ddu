#include "race_ui.h"
#include "race_drag.h"
#include "race_pan_cache.h"
#include "livery.h"
#include "team_boot.h"
#include "wheel_digits.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

/* The only moving rectangle is x=544..799, y=106..340. The race limits
 * in the fixed header update independently of the selected panel. */
enum { W=800, H=480, HEADER_H=76, PANEL_X=544, PANEL_Y=106, PANEL_W=W-PANEL_X,
       PANEL_H=235, TYRE_Y=PANEL_Y+PANEL_H, TYRE_H=H-TYRE_Y, TREAD_W=96,
       RPM_SEGMENTS=16, TRACE_N=192, MAP_H=179, BADGE=20 };
enum { TEXT=0xF5F7FC, LEADER=0xFF647D, MINT=0x42E6A1, CORAL=0xFF6370, SKY=0x60CFFF,
       WARN_YELLOW=0xFCD700, WARN_RED=0xEA1D2D };
static int active_theme;
static const pit_livery_t *livery = &pit_themes[0];
const pit_livery_t *pit_theme(void) { return livery; }
int pit_theme_index(void) { return active_theme; }
int pit_theme_lookup(const char *name, size_t length)
{
    if (!name || length==0 || length>16) return -1;
    for (unsigned i=0; i<pit_theme_count; ++i)
        if (strlen(pit_themes[i].key)==length && !memcmp(name,pit_themes[i].key,length))
            return (int)i;
    return -1;
}
#define BG           ((int)livery->colors[PIT_BG])
#define PANEL        ((int)livery->colors[PIT_PANEL])
#define SELECTED_ROW ((int)livery->colors[PIT_SELECTED])
#define LINE         ((int)livery->colors[PIT_LINE])
#define GRID         ((int)livery->colors[PIT_GRID])
#define MUTED        ((int)livery->colors[PIT_MUTED])
#define ACCENT       ((int)livery->colors[PIT_ACCENT])
#define ROAD         ((int)livery->colors[PIT_ROAD])
static lv_obj_t *logo, *bands[2][3];
#define FONT(n) (&lv_font_montserrat_##n)
#define LEFT LV_TEXT_ALIGN_LEFT
#define CENTER LV_TEXT_ALIGN_CENTER
#define RIGHT LV_TEXT_ALIGN_RIGHT
static lv_obj_t *root, *pages[RACE_PAGE_COUNT];
static lv_obj_t *track_title, *track_layout, *position, *lap, *remaining_title, *remaining_value;
static uint32_t (*input_clock)(void);
static lv_indev_t *clock_input;
static race_frame_t current;
static char current_names[RACE_CARS][24], current_numbers[RACE_CARS][10];
static char shown_title[sizeof current.track_name], cache_track[sizeof current.track_name];
static struct {
    lv_obj_t *led[RPM_SEGMENTS], *rpm, *gear, *gear_box, *gear_label, *speed, *tc, *abs, *abs_label, *bias;
    int led_color[RPM_SEGMENTS], alert, abs_on;
} drive;
static struct {
    lv_obj_t *pressure[RACE_TIRES], *carcass[RACE_TIRES], *tread[RACE_TIRES], *fill[RACE_TIRES];
} tyres;
static struct {
    lv_obj_t *delta_label, *delta, *times[3];
    int delta_color;
} laps;
static struct {
    lv_obj_t *row[RACE_TABLE_ROWS], *stripe[RACE_TABLE_ROWS], *fields[RACE_TABLE_ROWS][4];
    lv_obj_t *empty, *single;
    int role[RACE_TABLE_ROWS];
    char number[RACE_TABLE_ROWS][10], driver[RACE_TABLE_ROWS][24];
} relative;
static lv_obj_t *spa_geometry, *progress_panel, *map_status, *map_pct, *map_fill;
static lv_obj_t *lanes[RACE_TABLE_ROWS], *lane_names[RACE_TABLE_ROWS], *lane_dots[RACE_TABLE_ROWS], *lane_pct[RACE_TABLE_ROWS];
static lv_obj_t *roads[2], *start_grid;
static lv_obj_t *markers[RACE_CARS], *marks[RACE_CARS], *leaders[RACE_CARS], *anchors[RACE_CARS];
static lv_point_precise_t trace[TRACE_N+1], ends[RACE_CARS][2];
static int previous_line[RACE_CARS][4];

static lv_obj_t *box(lv_obj_t *parent, int x, int y, int w, int h, int color)
{
    lv_obj_t *obj = lv_obj_create(parent);
    lv_obj_remove_style_all(obj);
    lv_obj_set_pos(obj, x, y);
    lv_obj_set_size(obj, w, h);
    lv_obj_remove_flag(obj, LV_OBJ_FLAG_SCROLLABLE | LV_OBJ_FLAG_CLICKABLE);
    if (color >= 0) {
        lv_obj_set_style_bg_color(obj, lv_color_hex((uint32_t)color), 0);
        lv_obj_set_style_bg_opa(obj, LV_OPA_COVER, 0);
    }
    return obj;
}

static void color_text(lv_obj_t *obj, int color)
{
    lv_obj_set_style_text_color(obj, lv_color_hex((uint32_t)color), 0);
}

static lv_obj_t *text_at(lv_obj_t *parent, const char *value, int x, int y, int w,
                         const lv_font_t *font, int color, lv_text_align_t align)
{
    lv_obj_t *obj = lv_label_create(parent);
    lv_obj_remove_style_all(obj);
    lv_obj_remove_flag(obj, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_set_style_text_font(obj, font, 0);
    color_text(obj, color);
    lv_obj_set_style_text_align(obj, align, 0);
    lv_label_set_long_mode(obj, LV_LABEL_LONG_CLIP);
    lv_obj_set_pos(obj, x, y);
    lv_obj_set_width(obj, w);
    lv_label_set_text(obj, value);
    return obj;
}

static void change(lv_obj_t *obj, const char *value)
{
    if (strcmp(lv_label_get_text(obj), value)) lv_label_set_text(obj, value);
}

/* The simulator can include its service name in externally supplied labels. */
static void copy_display_name(char *dst, size_t size, const char *src, const char *fallback)
{
    size_t used = 0;
    while (*src && used < size - 1) {
        if (strncasecmp(src, "iracing", 7) != 0) {
            dst[used++] = *src++;
            continue;
        }
        src += 7;
        if (strncasecmp(src, ".com", 4) == 0) src += 4;
        src += strspn(src, used ? " " : " -/:");
        if (!*src) {
            while (used && strchr(" -/:", dst[used-1])) used--;
        } else if (used && dst[used-1] != ' ' && !strchr("-/:", *src)) {
            dst[used++] = ' ';
        }
    }
    dst[used] = '\0';
    if (!used) snprintf(dst, size, "%s", fallback);
}

static void show(lv_obj_t *obj, bool visible)
{
    if (visible == !lv_obj_has_flag(obj, LV_OBJ_FLAG_HIDDEN)) return;
    if (visible) lv_obj_remove_flag(obj, LV_OBJ_FLAG_HIDDEN);
    else lv_obj_add_flag(obj, LV_OBJ_FLAG_HIDDEN);
}

static void round_box(lv_obj_t *obj, int radius)
{
    lv_obj_set_style_radius(obj, radius, 0);
}

static void set_measure(lv_obj_t *label, double value, int precision, const char *unit)
{
    char s[32];
    /* C libraries disagree on .5 ties. Round before formatting the integer
       speed, RPM and temperatures so native and WebAssembly agree. */
    if (isfinite(value)) snprintf(s, sizeof s, "%.*f%s", precision,
                                  precision ? value : nearbyint(value), unit);
    else snprintf(s, sizeof s, "--");
    change(label, s);
}

static void lap_text(double seconds, char *s, size_t size)
{
    if (!(seconds > 0 && seconds < 86400)) { snprintf(s, size, "--"); return; }
    int ms = (int)lround(seconds*1000);
    snprintf(s, size, "%d:%02d.%03d", ms/60000, ms/1000%60, ms%1000);
}

/* Large figures use the largest font that fits the fixed cell. Never let a
 * long lap time or a five-digit RPM truncate its last digit. */
static void fitted(lv_obj_t *label, const char *value, int width, const lv_font_t *normal)
{
    if (!strcmp(lv_label_get_text(label),value)) return;
    static const lv_font_t *const steps[] = {
        FONT(40),FONT(36),FONT(32),FONT(28),FONT(24),FONT(20),FONT(18),FONT(16),FONT(14),FONT(12)
    };
    const lv_font_t *font=normal;
    for (size_t i=0; i<sizeof steps/sizeof steps[0]; i++) {
        if (steps[i]->line_height>=font->line_height) continue;
        if (lv_text_get_width(value,(uint32_t)strlen(value),font,0)<=width) break;
        font=steps[i];
    }
    if (lv_obj_get_style_text_font(label,0)!=font) lv_obj_set_style_text_font(label,font,0);
    change(label,value);
}

static void fill_bar(lv_obj_t *fill, int maximum, double fraction)
{
    int n=isfinite(fraction)?(int)lround(fmin(1.,fmax(0.,fraction))*maximum):0;
    show(fill,n>0);
    if (n>0 && lv_obj_get_width(fill)!=n) lv_obj_set_width(fill,n);
}

static const race_row_t *own_row(void)
{
    for (int i=0; i<current.count; i++)
        if (current.rows[i].id==current.player_id) return &current.rows[i];
    return NULL;
}

static void lap_readout(lv_obj_t *label, double seconds, bool running, int width, const lv_font_t *font)
{
    char s[32];
    if (running && seconds==0) strcpy(s,"0:00.000");
    else lap_text(seconds,s,sizeof s);
    fitted(label,s,width,font);
}

static void background(lv_obj_t *obj, int color)
{
    if (lv_color_to_u32(lv_obj_get_style_bg_color(obj,0))!=lv_color_to_u32(lv_color_hex(color)))
        lv_obj_set_style_bg_color(obj,lv_color_hex(color),0);
}

static void foreground(lv_obj_t *obj, int color)
{
    if (lv_color_to_u32(lv_obj_get_style_text_color(obj,0))!=lv_color_to_u32(lv_color_hex(color)))
        color_text(obj,color);
}

/* Laps and time are alternate limits. Never count down from the host clock:
 * pausing a session, a replay or a side-by-side demo freezes them all. */
static void render_remaining(bool waiting)
{
    const race_drive_t *d=&current.drive;
    bool finish=isfinite(d->flags) && ((uint32_t)d->flags & 1u);
    const char *title="REMAINING";
    char value[24]="--";
    if (!waiting && isfinite(d->laps_left)) {
        title="LAPS LEFT";
        int n=finish?0:(int)d->laps_left;
        snprintf(value,sizeof value,"%02d",n);
    } else if (!waiting && isfinite(d->time_left_s)) {
        /* A checkered flag can start a new timer for the cool-down period. */
        title="TIME LEFT";
        int t=finish?0:(int)ceil(d->time_left_s);
        if (t>=3600) snprintf(value,sizeof value,"%d:%02d:%02d",t/3600,t/60%60,t%60);
        else snprintf(value,sizeof value,"%02d:%02d",t/60,t%60);
    }
    change(remaining_title,title);
    fitted(remaining_value,value,130,FONT(32));
    const lv_font_t *font=lv_obj_get_style_text_font(remaining_value,0);
    int y=24+(FONT(32)->line_height-font->line_height)/2;
    if (lv_obj_get_style_y(remaining_value,0)!=y) lv_obj_set_y(remaining_value,y);
    foreground(remaining_value,value[0]=='-'?MUTED:MINT);
}

static void render_header(void)
{
    bool waiting_for_session=current.live && !current.count && current.player_id<0;
    const char *name=waiting_for_session?"Race telemetry":current.other_track?current.track_name:"Spa-Francorchamps";
    if(strcmp(shown_title,name)){
        snprintf(shown_title,sizeof shown_title,"%s",name);
        lv_label_set_text(track_title,shown_title);
    }
    char s[48];
    const char *layout=current.other_track?"CIRCUIT":"GRAND PRIX";
    const char *mode=!current.live?"DEMO":current.replay?"REPLAY":"LIVE";
    if (waiting_for_session) change(track_layout,"WAITING FOR SESSION");
    else {
        snprintf(s,sizeof s,"%s    /    %s",layout,mode);
        change(track_layout,s);
    }
    int pos=0, n=isfinite(current.drive.lap)?(int)current.drive.lap:-1;
    const race_row_t *me=own_row();
    if (me) {
        pos=me->position;
        if(n<0 && me->completed>=0) n=me->completed+1;
    }
    if(pos>0) snprintf(s,sizeof s,"P%02d",pos); else snprintf(s,sizeof s,"P --");
    change(position,s);
    if(n>=0) snprintf(s,sizeof s,"%02d",n); else snprintf(s,sizeof s,"--");
    fitted(lap,s,84,FONT(32));
    render_remaining(waiting_for_session);
}

static void drive_header(void)
{
    track_title=text_at(root,"",164,9,302,FONT(24),TEXT,LEFT);
    lv_label_set_long_mode(track_title,LV_LABEL_LONG_DOT);
    track_layout=text_at(root,"",165,45,301,FONT(14),MUTED,LEFT);
    box(root,473,13,1,48,LINE);
    text_at(root,"POS",474,8,96,FONT(14),MUTED,CENTER);
    position=text_at(root,"P --",474,24,96,FONT(32),ACCENT,CENTER);
    box(root,570,13,1,48,LINE);
    text_at(root,"LAP",571,8,88,FONT(14),MUTED,CENTER);
    lap=text_at(root,"--",571,24,88,FONT(32),TEXT,CENTER);
    box(root,659,13,1,48,LINE);
    remaining_title=text_at(root,"REMAINING",660,8,140,FONT(14),MUTED,CENTER);
    remaining_value=text_at(root,"--",660,24,140,FONT(32),MUTED,CENTER);
}
/* These two upright numeric fonts draw their digits inside their line
 * box. The label's generic italic margin would overlap the adjacent viewport
 * (and, for speed, the tyre strip) on every telemetry sample. */
static void digit_bounds(lv_event_t *event)
{
    int32_t *extra = lv_event_get_param(event);
    *extra = 0;
}

static void fixed_digits(lv_obj_t *label)
{
    lv_obj_set_height(label, lv_font_get_line_height(lv_obj_get_style_text_font(label,0)));
    lv_obj_add_event_cb(label, digit_bounds, LV_EVENT_REFR_EXT_DRAW_SIZE, NULL);
    lv_obj_refresh_ext_draw_size(label);
}

static void make_band(lv_obj_t *parent, int x, int y, int width, int row)
{
    for (int i=0; i<3; ++i) {
        int a=width*i/3, b=width*(i+1)/3;
        bands[row][i]=box(parent,x+a,y,b-a,2,(int)livery->stripe[i]);
    }
}

static void make_drive(void)
{
    lv_obj_t *page=box(root,0,HEADER_H,W,TYRE_Y-HEADER_H,BG);
    for(int i=0;i<RPM_SEGMENTS;i++) {
        drive.led[i]=box(page, 12+49*i, 7, 41, 16, GRID);
        drive.led_color[i]=GRID;
        round_box(drive.led[i],2);
    }

    /* The gear and speed never move, including during a warning or pit stop. */
    lv_obj_t *g=drive.gear_box=box(page,256,30,288,116,SELECTED_ROW);
    drive.gear_label=text_at(g,"GEAR",0,7,288,FONT(18),MUTED,CENTER);
    drive.gear=text_at(g,"--",20,29,248,&wheel_digit_font,ACCENT,CENTER);
    make_band(page,256,146,288,1);
    lv_obj_t *v=box(page,256,148,288,117,PANEL);
    text_at(v,"km/h",0,6,288,FONT(18),MUTED,CENTER);
    drive.speed=text_at(v,"--",20,29,248,&wheel_digit_font,TEXT,CENTER);

    lv_obj_t *sys=box(page,0,30,256,235,BG);
    text_at(sys,"RPM",16,3,218,FONT(16),MUTED,LEFT);
    drive.rpm=text_at(sys,"--",14,22,229,FONT(48),TEXT,LEFT);
    fixed_digits(drive.gear);
    fixed_digits(drive.speed);
    fixed_digits(drive.rpm);
    box(sys,16,85,222,1,LINE);
    text_at(sys,"TC",16,96,98,FONT(16),MUTED,LEFT);
    drive.abs_label=text_at(sys,"ABS",138,96,110,FONT(16),MUTED,LEFT);
    drive.tc=text_at(sys,"--",15,116,102,FONT(36),TEXT,LEFT);
    drive.abs=text_at(sys,"--",137,116,105,FONT(36),TEXT,LEFT);
    box(sys,115,98,1,56,LINE);
    box(sys,16,169,222,1,LINE);
    text_at(sys,"BRAKE BIAS",16,178,222,FONT(16),MUTED,LEFT);
    drive.bias=text_at(sys,"--",15,197,225,FONT(32),TEXT,LEFT);

}

static void make_tyres(void)
{
    static const char *const corner[RACE_TIRES]={"LF","RF","LR","RR"};
    lv_obj_t *strip=box(root,0,TYRE_Y,W,TYRE_H,PANEL);
    const int half=W/2, row_h=TYRE_H/2;
    /* Driver's view: front axle above rear axle, left and right fixed. */
    for (int i=0; i<RACE_TIRES; i++) {
        bool front=i<2;
        lv_obj_t *cell=box(strip,(i%2)*half,(i/2)*row_h,half,row_h,-1);
        box(cell,0,0,half,1,LINE);
        if (i%2) box(cell,0,0,1,row_h,LINE);
        box(cell,72,10,1,row_h-20,LINE);
        text_at(cell,corner[i],3,6,66,FONT(28),ACCENT,CENTER);
        text_at(cell,front?"FRONT":"REAR",3,41,66,FONT(12),MUTED,CENTER);
        tyres.pressure[i]=text_at(cell,"--",77,25,108,FONT(28),TEXT,CENTER);
        text_at(cell,"PRESSURE kPa",77,6,108,FONT(14),MUTED,CENTER);
        text_at(cell,"TEMP °C",188,6,87,FONT(14),MUTED,CENTER);
        text_at(cell,"TREAD %",281,6,108,FONT(14),MUTED,CENTER);
        tyres.carcass[i]=text_at(cell,"--",188,25,87,FONT(28),TEXT,CENTER);
        tyres.tread[i]=text_at(cell,"--",281,25,108,FONT(28),TEXT,CENTER);
        lv_obj_t *rail=box(cell,287,59,TREAD_W,4,LINE);
        tyres.fill[i]=box(rail,0,0,1,4,ACCENT);
        show(tyres.fill[i],false);
    }
}

static void render_tyres(void)
{
    for (int i=0; i<RACE_TIRES; i++) {
        const race_tire_t *t=&current.vehicle.tire[i];
        char s[24];
        if (isfinite(t->pressure_kpa)) snprintf(s,sizeof s,"%.1f",t->pressure_kpa);
        else strcpy(s,"--");
        fitted(tyres.pressure[i],s,108,FONT(28));
        set_measure(tyres.carcass[i],t->carcass_mid_c,0,"");
        set_measure(tyres.tread[i],t->min_tread_pct,1,"");
        fill_bar(tyres.fill[i],TREAD_W,t->min_tread_pct/100.);
    }
}

static bool pit_active(void)
{
    return current.vehicle.pit_state>=RACE_PIT_LANE || current.drive.limiter==1;
}

static bool speeding(void)
{
    return current.vehicle.pit_state==RACE_PIT_LANE && current.drive.pit_limit_kph>0 &&
           current.wheel.speed_kmh>current.drive.pit_limit_kph;
}

/* The dashboard stays live even if the small right panel is using a snapshot. */
static void render_drive(void)
{
    const race_wheel_t *w=&current.wheel;
    const race_drive_t *d=&current.drive;
    const race_vehicle_t *v=&current.vehicle;
    char buf[48];
    set_measure(drive.speed,w->speed_kmh,0,"");
    if (w->gear==RACE_GEAR_UNKNOWN) change(drive.gear,"--");
    else if(w->gear<0) change(drive.gear,"R");
    else if(!w->gear) change(drive.gear,"N");
    else {snprintf(buf,sizeof buf,"%d",w->gear); change(drive.gear,buf);}
    set_measure(drive.rpm,w->rpm,0,"");
    set_measure(drive.bias,d->bias_pct,1,"%");
    set_measure(drive.tc,w->tc_level,0,"");
    set_measure(drive.abs,w->abs_level,0,"");
    int active=d->abs_active==1;
    if(active!=drive.abs_on){
        drive.abs_on=active;
        color_text(drive.abs_label,active?WARN_YELLOW:MUTED);
        color_text(drive.abs,active?WARN_YELLOW:TEXT);
        change(drive.abs_label,active?"ABS ACT":"ABS");
    }
    double limit=w->shift_rpm>0?w->shift_rpm:w->blink_rpm;
    double first=d->first_rpm>0&&d->first_rpm<limit?d->first_rpm:0;
    int lit=0;
    if(limit>0&&w->rpm>=first) {
        double ratio=fmin(1,(w->rpm-first)/(limit-first));
        lit=first>0?1+(int)(ratio*(RPM_SEGMENTS-1)):(int)(ratio*RPM_SEGMENTS);
    }
    bool pit=pit_active(), over=speeding();
    bool shift=w->gear>0 && w->shift_rpm>0 && w->rpm>=w->shift_rpm;
    bool high=w->gear>0 && w->blink_rpm>0 && w->rpm>=w->blink_rpm;
    for(int i=0;i<RPM_SEGMENTS;i++){
        int color=i<lit?(i<6?MINT:i<12?WARN_YELLOW:WARN_RED):GRID;
        if(high) color=SKY;
        if(over) color=CORAL;
        if(drive.led_color[i]!=color) {
            lv_obj_set_style_bg_color(drive.led[i],lv_color_hex(color),0);
            drive.led_color[i]=color;
        }
    }
    int alert=over?3:pit?2:shift?1:0;
    if(alert!=drive.alert){
        drive.alert=alert;
        lv_obj_set_style_bg_color(drive.gear_box,lv_color_hex(
            alert==2?0x164965:alert?0xB61029:SELECTED_ROW),0);
        color_text(drive.gear,alert?TEXT:ACCENT);
        color_text(drive.gear_label,alert?TEXT:MUTED);
    }
    const char *cue=over?"PIT OVERSPEED":v->pit_state==RACE_PIT_SERVICE?"IN SERVICE":
        v->pit_state==RACE_PIT_BOX?"PIT BOX":v->pit_state==RACE_PIT_LANE?"PIT LANE":
        pit?"LIMITER ON":shift?"SHIFT":"GEAR";
    if (pit && d->pit_limit_kph>0 && v->pit_state<RACE_PIT_BOX) {
        snprintf(buf,sizeof buf,"%s  /  %.0f km/h",cue,d->pit_limit_kph);
        fitted(drive.gear_label,buf,278,FONT(18));
    } else fitted(drive.gear_label,cue,278,FONT(18));
}

static void make_laps(void)
{
    lv_obj_t *lapbox=pages[RACE_PAGE_WHEEL];
    laps.delta_label=text_at(lapbox,"DELTA TO BEST   /   s",16,3,230,FONT(16),MUTED,LEFT);
    laps.delta=text_at(lapbox,"--",14,22,234,FONT(48),TEXT,LEFT);
    box(lapbox,16,85,224,1,LINE);
    const char *names[3]={"LAP","LAST","BEST"};
    for(int i=0;i<3;i++){
        int y=88+49*i;
        text_at(lapbox,names[i],16,y+15,62,FONT(16),MUTED,LEFT);
        laps.times[i]=text_at(lapbox,"--",73,y+9,168,FONT(24),TEXT,RIGHT);
        if (i!=2) box(lapbox,16,y+47,224,1,GRID);
    }

}

static void render_laps(void)
{
    const race_wheel_t *w=&current.wheel;
    const race_drive_t *d=&current.drive;
    bool pit=pit_active(), over=speeding();
    char buf[48];
    int color=TEXT;
    const char *caption="DELTA TO BEST   /   s";
    if(pit){
        caption=d->limiter==1?"LIMITER ON   /   km/h":d->limiter==0?"LIMITER OFF   /   km/h":"PIT LIMIT   /   km/h";
        if(d->pit_limit_kph>0) snprintf(buf,sizeof buf,"%.0f",d->pit_limit_kph);
        else snprintf(buf,sizeof buf,"--");
        color=over?CORAL:SKY;
    }else if(isfinite(d->delta_s)){
        double x=d->delta_s;
        if (fabs(x)<100) snprintf(buf,sizeof buf,"%+.3f",x);
        else if (fabs(x)<1000) snprintf(buf,sizeof buf,"%+.1f",x);
        else snprintf(buf,sizeof buf,"%+.0f",x);
        color=x<0?MINT:x>0?CORAL:TEXT;
    }else snprintf(buf,sizeof buf,"--");
    change(laps.delta_label,caption);
    fitted(laps.delta,buf,234,FONT(48));
    if(color!=laps.delta_color){color_text(laps.delta,color);laps.delta_color=color;}
    const double times[]={w->current_lap_s,w->last_lap_s,w->best_lap_s};
    for (int i=0; i<3; i++) lap_readout(laps.times[i],times[i],i==0,168,FONT(24));
}

/* RACE rows carry the same race leader as their reference. Subtraction gives
 * a gap to the player, not a time difference between two personal best laps.
 * Use travelled distance for whole laps: two cars straddling the line can
 * have different completed-lap counts and still be only a second apart. */
static void relative_gap(const race_row_t *r, const race_row_t *me, char *s, size_t size)
{
    snprintf(s,size,"--");
    if (!me) return;
    if (r==me) { snprintf(s,size,"0.000"); return; }
    if (!me->position || !r->position) return;

    int laps=0;
    bool race=(me->laps_down>=0 && r->laps_down>=0) || (me->gap_s>=0 && r->gap_s>=0);
    if (race && me->completed>=0 && r->completed>=0 && me->progress>=0 && r->progress>=0) {
        double distance=(me->completed-r->completed)+(me->progress-r->progress);
        laps=(int)distance; /* truncate toward zero, including negative fractions */
    } else if (me->laps_down>=0 && r->laps_down>=0) {
        laps=r->laps_down-me->laps_down;
    }
    if (laps) {
        snprintf(s,size,"%+dL",laps);
        return;
    }
    if (!(r->gap_s>=0 && me->gap_s>=0)) return;
    double gap=r->gap_s-me->gap_s;
    if (fabs(gap)<0.0005) snprintf(s,size,"0.000");
    else if (fabs(gap)<100) snprintf(s,size,"%+.3f",gap);
    else if (fabs(gap)<10000) snprintf(s,size,"%+.1f",gap);
    else snprintf(s,size,"%+.0f",gap);
}

static void make_relative(void)
{
    lv_obj_t *p=pages[RACE_PAGE_TIMING];
    static const int x[]={6,36,77,173}, width[]={28,38,95,74};
    static const lv_text_align_t align[]={CENTER,CENTER,LEFT,RIGHT};
    static const char *const header[]={"POS","CAR","DRIVER","GAP / s"};
    box(p,0,0,PANEL_W,27,PANEL);
    for (int j=0; j<4; j++) text_at(p,header[j],x[j],6,width[j],FONT(12),MUTED,align[j]);
    for (int i=0; i<RACE_TABLE_ROWS; i++) {
        lv_obj_t *row=relative.row[i]=box(p,0,27+26*i,PANEL_W,26,i%2?PANEL:BG);
        relative.stripe[i]=box(row,0,0,4,26,ACCENT);
        for (int j=0; j<4; j++)
            relative.fields[i][j]=text_at(row,"",x[j],3,width[j],FONT(16),TEXT,align[j]);
        relative.role[i]=-1;
    }
    relative.empty=text_at(p,"Waiting for cars",4,105,248,FONT(18),MUTED,CENTER);
    lv_obj_t *single=relative.single=box(p,0,95,PANEL_W,140,-1);
    text_at(single,"No other cars",0,3,PANEL_W,FONT(18),MUTED,CENTER);
    box(single,18,53,220,1,LINE);
    text_at(single,"-   AHEAD",12,72,108,FONT(14),SKY,CENTER);
    text_at(single,"+   BEHIND",128,72,120,FONT(14),TEXT,CENTER);
}

static int text_width(const char *s, const lv_font_t *font)
{
    return lv_text_get_width(s,(uint32_t)strlen(s),font,0);
}

static void set_identity(int i, const race_row_t *r)
{
    if (!strcmp(relative.number[i],r->number) && !strcmp(relative.driver[i],r->driver)) return;
    snprintf(relative.number[i],sizeof relative.number[i],"%s",r->number);
    snprintf(relative.driver[i],sizeof relative.driver[i],"%s",r->driver);
    lv_obj_t *number=relative.fields[i][1], *name=relative.fields[i][2];
    int car_width=LV_MAX(38,text_width(r->number,FONT(12)));
    int width=95-(car_width-38);
    lv_obj_set_width(number,car_width);
    fitted(number,r->number,car_width,FONT(16));
    lv_obj_set_y(number,(26-lv_obj_get_style_text_font(number,0)->line_height)/2);
    lv_obj_set_width(name,width);
    char s[32];
    snprintf(s,sizeof s,"%s",r->driver);
    const char *surname=strrchr(r->driver,' ');
    if (surname && surname[1] && text_width(s,FONT(12))>width)
        snprintf(s,sizeof s,"%c. %s",r->driver[0],surname+1);
    const lv_font_t *font=text_width(s,FONT(16))<=width?FONT(16):
                          text_width(s,FONT(14))<=width?FONT(14):FONT(12);
    size_t n=strlen(s);
    if (text_width(s,font)>width) {
        /* The wire limits names to printable ASCII. */
        do {
            n--;
            strcpy(s+n,"..");
        } while (n && text_width(s,font)>width);
    }
    lv_obj_set_pos(name,39+car_width,(26-font->line_height)/2);
    lv_obj_set_style_text_font(name,font,0);
    change(name,s);
}

/* The map receives up to twenty cars. The 235 px table shows the
 * leader and a contiguous window around the player, always in race order. */
static int table_index(int slot, int own)
{
    if (current.count<=RACE_TABLE_ROWS || !slot || own<0) return slot;
    const int others=RACE_TABLE_ROWS-1;
    int first=LV_CLAMP(1,own-others/2,current.count-others);
    return first+slot-1;
}

static void render_relative(void)
{
    const race_row_t *me=own_row();
    char s[32];
    show(relative.empty,current.count==0);
    show(relative.single,current.count==1 && me!=NULL);
    for (int i=0; i<RACE_TABLE_ROWS; i++) {
        show(relative.row[i],i<current.count);
        if (i>=current.count) continue;
        const race_row_t *r=&current.rows[table_index(i,me?(int)(me-current.rows):-1)];
        int role=r==me?2:r->position==1?1:0;
        lv_obj_t **fields=relative.fields[i];
        if (role!=relative.role[i]) {
            relative.role[i]=role;
            background(relative.row[i],role==2?SELECTED_ROW:(i%2?PANEL:BG));
            show(relative.stripe[i],role==2);
            color_text(fields[0],role==2?ACCENT:role==1?LEADER:TEXT);
            color_text(fields[1],role==2?ACCENT:MUTED);
            color_text(fields[2],role==2?ACCENT:TEXT);
        }
        if (r->position) snprintf(s,sizeof s,"%02d",r->position); else strcpy(s,"--");
        change(fields[0],s);
        set_identity(i,r);
        relative_gap(r,me,s,sizeof s);
        foreground(fields[3],r==me?ACCENT:s[0]=='-' && s[1]!='-'?SKY:TEXT);
        fitted(fields[3],s,74,FONT(16));
    }
}

static bool has_dynamic_map(void)
{
    return current.live && current.other_track && race_map_has(current.track_id);
}

static void map_xy(double progress, int *px, int *py)
{
    int x,y;
    if (has_dynamic_map()) race_map_xy(current.track_id,progress,&x,&y);
    else race_track_xy(progress,&x,&y);
    *px=14+x*228/RACE_TRACK_WIDTH;
    *py=17+y*228/RACE_TRACK_WIDTH;
}

#if (defined(ESP_PLATFORM) || defined(RACE_PAN_CACHE_TEST)) && LV_USE_SNAPSHOT
static lv_obj_t *track_ink, *track_image;
static lv_draw_buf_t *track_bitmap;

static void drop_track_bitmap(lv_event_t *event)
{
    (void)event;
    if (track_bitmap) lv_draw_buf_destroy(track_bitmap);
    track_bitmap=NULL;
}

/* The two 192-segment polylines and start grid never move with the cars.
 * Rasterize them once per committed course revision, below all live badges. */
static void cache_track_ink(void)
{
    if (!track_bitmap) {
        lv_mem_monitor_t m;
        lv_mem_monitor(&m);
        if (m.free_biggest_size < 2*PANEL_W*MAP_H+128*1024) return;
        track_bitmap=lv_snapshot_create_draw_buf(track_ink,LV_COLOR_FORMAT_RGB565);
    }
    bool ready=track_bitmap && lv_snapshot_take_to_draw_buf(track_ink,
                                    LV_COLOR_FORMAT_RGB565,track_bitmap)==LV_RESULT_OK;
    if (ready) {
        lv_image_set_src(track_image,track_bitmap);
        lv_obj_invalidate(track_image);
    }
    show(track_ink,!ready);
    show(track_image,ready);
}
#endif

static void refresh_geometry(void)
{
    static int drawn_id=-1, drawn_theme=-1;
    static uint32_t drawn_revision;
    int id=has_dynamic_map()?current.track_id:0;
    uint32_t revision=id?race_map_generation():0;
    if (drawn_id==id && drawn_revision==revision && drawn_theme==active_theme) return;
    drawn_theme=active_theme;
    for (int i=0; i<=TRACE_N; i++) {
        int x,y;
        map_xy((double)i/TRACE_N,&x,&y);
        trace[i]=(lv_point_precise_t){x,y};
    }
    for (int i=0; i<2; i++) {
        lv_line_set_points(roads[i],trace,TRACE_N+1);
        lv_obj_invalidate(roads[i]);
    }
    lv_obj_set_pos(start_grid,trace[0].x-6,trace[0].y-3);
#if (defined(ESP_PLATFORM) || defined(RACE_PAN_CACHE_TEST)) && LV_USE_SNAPSHOT
    show(track_ink,true);
    cache_track_ink();
#endif
    drawn_id=id;
    drawn_revision=revision;
}

static lv_obj_t *add_trace(lv_obj_t *p, int weight, int color)
{
    lv_obj_t *obj = lv_line_create(p);
    lv_obj_remove_style_all(obj);
    lv_obj_remove_flag(obj, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_set_pos(obj, 0, 0);
    lv_obj_set_size(obj, PANEL_W, MAP_H);
    lv_obj_set_style_line_width(obj, weight, 0);
    lv_obj_set_style_line_color(obj, lv_color_hex(color), 0);
    lv_obj_set_style_line_rounded(obj, true, 0);
    return obj;
}

static void make_map(void)
{
    lv_obj_t *page=pages[RACE_PAGE_MAP];
    map_status=text_at(page,"--",13,3,142,FONT(16),ACCENT,LEFT);
    map_pct=text_at(page,"--",146,3,97,FONT(16),TEXT,RIGHT);
    lv_obj_t *p=spa_geometry=box(page,0,30,PANEL_W,MAP_H,BG);
#if (defined(ESP_PLATFORM) || defined(RACE_PAN_CACHE_TEST)) && LV_USE_SNAPSHOT
    track_ink=box(p,0,0,PANEL_W,MAP_H,BG);
    track_image=lv_image_create(p);
    lv_obj_remove_flag(track_image,LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_event_cb(track_image,drop_track_bitmap,LV_EVENT_DELETE,NULL);
    show(track_image,false);
    p=track_ink;
#endif
    for (int x=24; x<248; x+=42) box(p,x,0,1,MAP_H,GRID);
    for (int y=14; y<MAP_H; y+=38) box(p,8,y,240,1,GRID);
    roads[0]=add_trace(p,6,LINE);
    roads[1]=add_trace(p,3,ROAD);
    start_grid=box(p,0,0,12,6,BG);
    for (int row=0; row<2; row++)
        for (int col=0; col<4; col++)
            box(start_grid,3*col,3*row,3,3,(row+col)%2?BG:TEXT);
    refresh_geometry();
    p=spa_geometry;
    for (int i=0; i<RACE_CARS; i++) {
        leaders[i]=lv_line_create(p);
        lv_obj_remove_style_all(leaders[i]);
        lv_obj_remove_flag(leaders[i],LV_OBJ_FLAG_CLICKABLE);
        lv_obj_set_style_line_color(leaders[i],lv_color_hex(MUTED),0);
        lv_obj_set_style_line_width(leaders[i],1,0);
        anchors[i]=box(p,0,0,4,4,TEXT);
        round_box(anchors[i],LV_RADIUS_CIRCLE);
        show(leaders[i],false);
        show(anchors[i],false);
    }
    for (int i=0; i<RACE_CARS; i++) {
        markers[i]=box(p,0,0,BADGE,BADGE,TEXT);
        round_box(markers[i],LV_RADIUS_CIRCLE);
        lv_obj_set_style_border_width(markers[i],1,0);
        lv_obj_set_style_border_color(markers[i],lv_color_hex(BG),0);
        marks[i]=text_at(markers[i],"",0,0,BADGE,FONT(12),BG,CENTER);
        lv_obj_center(marks[i]);
    }
    progress_panel=box(page,0,30,PANEL_W,MAP_H,BG);
    for (int i=0; i<RACE_TABLE_ROWS; i++) {
        lv_obj_t *row=lanes[i]=box(progress_panel,8,22*i,240,22,i%2?PANEL:BG);
        lane_names[i]=text_at(row,"",4,2,80,FONT(14),TEXT,LEFT);
        box(row,88,10,80,3,LINE);
        lane_dots[i]=box(row,88,7,9,9,TEXT);
        round_box(lane_dots[i],LV_RADIUS_CIRCLE);
        lane_pct[i]=text_at(row,"",172,2,64,FONT(14),TEXT,RIGHT);
    }
    lv_obj_t *rail=box(page,14,219,228,6,GRID);
    map_fill=box(rail,0,0,1,6,ACCENT);
    show(map_fill,false);
}

/* The player keeps the true track coordinate. A nearby free place for
 * every other badge is chosen from expanding rings. A thin line connects
 * any offset number to the corresponding point on the course. */
static void position_marker(int i, int x, int y, int half, lv_area_t placed[], int *count)
{
    int bx=x, by=y;
    lv_area_t badge;
    int best=INT32_MAX;
    for (int ring=0; ring<=14; ring++) {
        for (int dy=-ring; dy<=ring; dy++) {
            int step=abs(dy)==ring?1:2*ring;
            for (int dx=-ring; dx<=ring; dx+=step) {
                int cx=LV_CLAMP(half,x+dx*LV_MAX(BADGE,half+BADGE/2),PANEL_W-half);
                int cy=LV_CLAMP(BADGE/2,y+dy*BADGE,MAP_H-BADGE/2);
                int score=(cx-x)*(cx-x)+(cy-y)*(cy-y);
                if (score>=best) continue;
                lv_area_t candidate={cx-half,cy-BADGE/2,cx+half-1,cy+BADGE/2-1};
                int k=0;
                for (; k<*count; k++) {
                    const lv_area_t *q=&placed[k];
                    if (candidate.x1<=q->x2 && q->x1<=candidate.x2 &&
                        candidate.y1<=q->y2 && q->y1<=candidate.y2) break;
                }
                if (k==*count) { best=score; bx=cx; by=cy; }
            }
        }
        if (best<INT32_MAX) break;
    }
    /* Widest identifiers may need a slot between lattice points. */
    if (best==INT32_MAX) {
        for (int cy=BADGE/2; cy<=MAP_H-BADGE/2; cy++) {
            for (int cx=half; cx<=PANEL_W-half; cx++) {
                int k=0;
                for (; k<*count; k++) {
                    const lv_area_t *q=&placed[k];
                    if (cx-half<=q->x2 && q->x1<cx+half && cy-BADGE/2<=q->y2 && q->y1<cy+BADGE/2) {
                        cx=q->x2+half;
                        break;
                    }
                }
                if (k==*count) { bx=cx; by=cy; best=0; break; }
            }
            if (!best) break;
        }
    }
    badge=(lv_area_t){bx-half,by-BADGE/2,bx+half-1,by+BADGE/2-1};
    placed[(*count)++]=badge;
    lv_obj_set_pos(markers[i],badge.x1,badge.y1);
    bool shifted = bx != x || by != y;
    if (shifted) {
        int coords[] = {x,y,bx,by};
        if (memcmp(coords, previous_line[i], sizeof coords)) {
            memcpy(previous_line[i], coords, sizeof coords);
            int left = x < bx ? x : bx, top = y < by ? y : by;
            ends[i][0] = (lv_point_precise_t){x-left,y-top};
            ends[i][1] = (lv_point_precise_t){bx-left,by-top};
            lv_obj_set_pos(leaders[i], left, top);
            lv_obj_set_size(leaders[i], abs(x-bx)+2, abs(y-by)+2);
            lv_line_set_points(leaders[i], ends[i], 2);
            lv_obj_invalidate(leaders[i]);
            lv_obj_set_pos(anchors[i], x-2, y-2);
        }
    }
    show(leaders[i], shifted);
    show(anchors[i], shifted);
}

static void format_progress(char *out, size_t size, double progress)
{
    /* Round only the text. Map markers still use the full progress value. */
    snprintf(out, size, "%.1f%%", nearbyint(progress * 1000.0) / 10.0);
}

static void render_map(void)
{
    const race_row_t *me=own_row();
    int own=me?(int)(me-current.rows):-1;
    bool has_progress=me && me->progress>=0 && me->progress<=1;
    char s[48];
    if (me) snprintf(s,sizeof s,"YOU  #%s",me->number);
    else strcpy(s,current.count?"FIELD":"NO DATA");
    fitted(map_status,s,135,FONT(16));
    if (has_progress) format_progress(s,sizeof s,me->progress);
    else strcpy(s,"--");
    change(map_pct,s);
    fill_bar(map_fill,228,has_progress?me->progress:0);
    bool geometry=!current.other_track || has_dynamic_map();
    show(spa_geometry,geometry && current.count>0);
    show(progress_panel,!geometry && current.count>0);
    if (!geometry) {
        for (int i=0; i<RACE_TABLE_ROWS; i++) {
            show(lanes[i],i<current.count);
            if (i>=current.count) continue;
            const race_row_t *r=&current.rows[table_index(i,own)];
            bool visible=r->progress>=0 && r->progress<=1;
            int color=r==me?WARN_YELLOW:r->position==1?LEADER:TEXT;
            snprintf(s,sizeof s,"#%s",r->number);
            fitted(lane_names[i],s,80,FONT(14));
            foreground(lane_names[i],color);
            show(lane_dots[i],visible);
            if (visible) {
                lv_obj_set_pos(lane_dots[i],88+(int)(71*r->progress),7);
                background(lane_dots[i],color);
                format_progress(s,sizeof s,r->progress);
            } else strcpy(s,"--");
            change(lane_pct[i],s);
        }
        return;
    }
    refresh_geometry();
    /* When many badges move together, each tiny damage rectangle would
     * traverse the entire map. Put the map in the invalidation list once
     * before LVGL lays out the markers. The header and tyres stay outside. */
    if (current.count>3) lv_obj_invalidate(spa_geometry);
    lv_area_t placed[RACE_CARS];
    int count=0;
    for (int j=0; j<RACE_CARS; j++) {
        int i=own<0 || j>own?j:j==0?own:j-1;
        const race_row_t *r=&current.rows[i];
        bool visible=i<current.count && r->progress>=0 && r->progress<=1;
        int color=i==own?WARN_YELLOW:i<current.count && r->position==1?LEADER:TEXT;
        show(markers[i],visible);
        if (!visible) { show(leaders[i],false); show(anchors[i],false); continue; }
        int x,y;
        map_xy(r->progress,&x,&y);
        background(markers[i],color);
        /* Keep leading zeroes and long numbers. Extend the badge instead of
         * squeezing the digits into a circle or changing their identity. */
        int half=LV_MAX(BADGE/2,(text_width(r->number,FONT(12))+7)/2);
        if (lv_obj_get_style_width(markers[i],0)!=2*half) {
            lv_obj_set_width(markers[i],2*half);
            lv_obj_set_width(marks[i],2*half-2);
        }
        change(marks[i],r->number);
        position_marker(i,x,y,half,placed,&count);
    }
    if (own>=0 &&
        lv_obj_get_index(markers[own])!=(int)lv_obj_get_child_count(spa_geometry)-1)
        lv_obj_move_to_index(markers[own],-1);
}

static void render_page(int page)
{
    switch (page) {
    case RACE_PAGE_WHEEL:  render_laps(); break;
    case RACE_PAGE_TIMING: render_relative(); break;
    case RACE_PAGE_MAP:    render_map(); break;
    }
}

void race_ui_select_page(int page)
{
    if (page < 0 || page >= RACE_PAGE_COUNT) return;
    race_drag_select(page);
}
int race_ui_page(void) { return race_drag_page(); }
void race_ui_step(int direction)
{
    if (direction != -1 && direction != 1) return;
    race_ui_select_page((race_drag_page() + direction + RACE_PAGE_COUNT) % RACE_PAGE_COUNT);
}
void race_ui_cancel_touch(void) { race_drag_cancel(); }

void race_ui_set_input_clock(lv_indev_t *device, uint32_t (*clock_ms)(void))
{
    clock_input = device;
    input_clock = clock_ms;
}

static void input(lv_event_t *event)
{
    lv_indev_t *indev = lv_indev_active();
    if (!indev) return;
    lv_event_code_t code = lv_event_get_code(event);
    lv_point_t point;
    lv_indev_get_point(indev, &point);
    uint32_t ms = indev == clock_input && input_clock ? input_clock() : lv_tick_get();
    switch (code) {
    case LV_EVENT_PRESSED:    race_drag_press(point.x, point.y, ms); break;
    case LV_EVENT_PRESSING:   race_drag_move(point.x, point.y, ms); break;
    case LV_EVENT_RELEASED:   race_drag_release(point.x, point.y, ms); break;
    case LV_EVENT_PRESS_LOST: race_drag_cancel(); break;
    default: break;
    }
}

/* Every dashboard widget has its defaults removed and uses local colours.
 * Change those properties in place. Never recreate the LVGL object tree,
 * the gesture detector, or the telemetry frame while switching liveries. */
static void recolor(lv_obj_t *obj, const pit_livery_t *old)
{
    static const lv_style_prop_t props[] = {
        LV_STYLE_BG_COLOR, LV_STYLE_TEXT_COLOR, LV_STYLE_LINE_COLOR, LV_STYLE_BORDER_COLOR
    };
    for (unsigned p=0; p<sizeof props/sizeof props[0]; p++) {
        lv_style_value_t v;
        if (lv_obj_get_local_style_prop(obj,props[p],&v,0)!=LV_STYLE_RES_FOUND) continue;
        uint32_t previous=lv_color_to_u32(v.color);
        for (int i=0; i<PIT_BOOT; ++i) {
            if (previous!=lv_color_to_u32(lv_color_hex(old->colors[i]))) continue;
            v.color=lv_color_hex(livery->colors[i]);
            lv_obj_set_local_style_prop(obj,props[p],v,0);
            break;
        }
    }
    for (int i=(int)lv_obj_get_child_count(obj)-1; i>=0; --i)
        recolor(lv_obj_get_child(obj,i),old);
}

bool race_ui_set_theme(int index)
{
    if (index<0 || (unsigned)index>=pit_theme_count) return false;
    if (index==active_theme) return true;
    const pit_livery_t *old=livery;
    livery=&pit_themes[index];
    active_theme=index;
    if (!root) return true; /* Restore the saved theme before creating the first frame. */
    team_boot_finish();
    lv_obj_invalidate(root);
    recolor(root,old);
    lv_image_set_src(logo,livery->header);
    for (int r=0;r<2;r++)
        for (int i=0;i<3;i++) background(bands[r][i],(int)livery->stripe[i]);
    /* Some palettes share the default yellow. Restore safety colours independently. */
    drive.alert=drive.abs_on=-1;
    for (int i=0;i<RPM_SEGMENTS;i++) drive.led_color[i]=-1;
    for (int i=0;i<RACE_TABLE_ROWS;i++) relative.role[i]=-1;
    render_drive();
    render_page(race_drag_page());
    int other=race_drag_other_page();
    if (other>=0) render_page(other);
    race_pan_cache_update(race_drag_page(),true);
    lv_obj_invalidate(root);
    return true;
}

void race_ui_create(lv_obj_t *screen)
{
    root = box(screen, 0, 0, W, H, BG);
    lv_obj_remove_flag(screen, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_add_flag(root, LV_OBJ_FLAG_CLICKABLE | LV_OBJ_FLAG_PRESS_LOCK);
    logo = lv_image_create(root);
    lv_image_set_src(logo,livery->header);
    lv_obj_set_pos(logo, 12, 8);
    lv_obj_remove_flag(logo, LV_OBJ_FLAG_CLICKABLE);
    box(root, 149, 11, 1, 54, LINE);
    shown_title[0] = '\0';
    drive_header();
    box(root, 0, 74, W, 2, LINE);
    make_band(root,0,74,149,0);
    make_drive();
    make_tyres();
    lv_obj_t *viewport=box(root,PANEL_X,PANEL_Y,PANEL_W,PANEL_H,BG);
    for (int i=0; i<RACE_PAGE_COUNT; i++) pages[i]=box(viewport,0,0,PANEL_W,PANEL_H,BG);
    make_laps();
    make_relative();
    make_map();
    lv_obj_add_event_cb(root, input, LV_EVENT_PRESSED, NULL);
    lv_obj_add_event_cb(root, input, LV_EVENT_PRESSING, NULL);
    lv_obj_add_event_cb(root, input, LV_EVENT_PRESS_LOST, NULL);
    lv_obj_add_event_cb(root, input, LV_EVENT_RELEASED, NULL);
    current.player_id = -1;
    current.vehicle = race_vehicle_unknown();
    current.wheel = race_wheel_unknown();
    current.drive = race_drive_unknown();
    render_header();
    render_drive();
    render_tyres();
    race_drag_init(pages,RACE_PAGE_COUNT,W,PANEL_W,render_page);
    race_pan_cache_init(pages,RACE_PAGE_COUNT,PANEL_W,PANEL_H,render_page);
}

void race_ui_update(const race_frame_t *frame)
{
    static uint32_t last_map_revision;
    uint32_t revision=race_map_generation();
    bool source_changed = revision!=last_map_revision || current.track_id!=frame->track_id ||
            current.live != frame->live || current.replay != frame->replay ||
            current.other_track != frame->other_track || current.player_id != frame->player_id ||
            (current.count == 0) != (frame->count == 0) || frame->elapsed_s < current.elapsed_s ||
            strcmp(frame->track_name, cache_track) != 0;
    last_map_revision=revision;
    if (source_changed) snprintf(cache_track, sizeof cache_track, "%s", frame->track_name);
    current = *frame;
    if (current.other_track)
        copy_display_name(current.track_name, sizeof current.track_name, frame->track_name, "Circuit");
    /* Keep the latest roster for immediate page switches between telemetry ticks. */
    for (int i = 0; i < current.count; i++) {
        copy_display_name(current_names[i], sizeof current_names[i], frame->rows[i].driver, "Driver");
        copy_display_name(current_numbers[i], sizeof current_numbers[i], frame->rows[i].number, "--");
        current.rows[i].driver = current_names[i];
        current.rows[i].number = current_numbers[i];
    }
    render_header();
    render_drive();
    render_tyres();
    /* The cache calls render_page itself whenever a visible image needs new
       data, and finishing a slide prepares the selected page immediately. */
    if (!race_pan_cache_active()) {
        render_page(race_drag_page());
        int other = race_drag_other_page();
        if (other >= 0) render_page(other);
    }
    race_pan_cache_update(race_drag_page(), source_changed);
}

/* Read the text actually assigned to LVGL. Keep the telemetry diagnostics
 * backward compatible, including the original eleven RACEDRIVE values. */
int race_ui_readout(char *reply, size_t size)
{
    return snprintf(reply, size, "RACEHUD|%d|%s|%s|%s|%s|%s|%s\n",
                    race_ui_page(), lv_label_get_text(lap),
                    lv_label_get_text(remaining_title), lv_label_get_text(remaining_value),
                    lv_label_get_text(drive.gear), lv_label_get_text(drive.speed),
                    lv_label_get_text(drive.rpm));
}
