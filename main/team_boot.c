#include "team_boot.h"
#include "livery.h"

enum {
    WIDTH = 800, HEIGHT = 480, STRIPE_W = 352, STRIPE_H = 136,
    HOLD_UNTIL = 1390, END_AT = 1820
};

static struct {
    lv_obj_t *overlay, *logo, *left, *right;
    lv_timer_t *timer;
    uint32_t started;
    bool skip;
} boot;

/* Each tapered stripe has its own small draw area; the opposite corner uses
 * the same livery turned 180 degrees. */
static const struct {
    unsigned role;
    lv_point_t tip[3];
} stripes[] = {
    { PIT_BOOT,   {{0, 78}, {351, 0}, {0, 135}} },
    { PIT_HIGHLIGHT,    {{0, 96}, {300, 26}, {0, 117}} },
    { PIT_ACCENT, {{0, 124}, {171, 81}, {0, 131}} }
};

static void draw_stripes(lv_event_t *event)
{
    lv_obj_t *obj = lv_event_get_target_obj(event);
    lv_area_t area;
    lv_obj_get_coords(obj, &area);
    lv_draw_triangle_dsc_t triangle;
    lv_draw_triangle_dsc_init(&triangle);
    for (unsigned i = 0; i < sizeof stripes / sizeof stripes[0]; ++i) {
        triangle.bg_color = lv_color_hex(pit_theme()->colors[stripes[i].role]);
        for (int p = 0; p < 3; ++p) {
            int x = stripes[i].tip[p].x, y = stripes[i].tip[p].y;
            triangle.p[p].x = area.x1 + (obj == boot.right ? STRIPE_W-1-x : x);
            triangle.p[p].y = area.y1 + (obj == boot.right ? STRIPE_H-1-y : y);
        }
        lv_draw_triangle(lv_event_get_layer(event), &triangle);
    }
}

static lv_obj_t *make_stripes(lv_obj_t *parent)
{
    lv_obj_t *obj = lv_obj_create(parent);
    lv_obj_remove_style_all(obj);
    lv_obj_remove_flag(obj, LV_OBJ_FLAG_CLICKABLE | LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_size(obj, STRIPE_W, STRIPE_H);
    lv_obj_add_event_cb(obj, draw_stripes, LV_EVENT_DRAW_MAIN, NULL);
    return obj;
}

/* Smoothstep, expressed as an 8-bit opacity or interpolation factor. */
static int phase(uint32_t t, unsigned begin, unsigned end)
{
    if (t <= begin) return 0;
    if (t >= end) return 255;
    int u = (int)((t-begin)*255/(end-begin));
    return (u*u*(765-2*u) + 32512) / 65025;
}

static void advance(uint32_t t)
{
    int withdrawal = phase(t, HOLD_UNTIL, 1690);
    int left_offset = STRIPE_W * (255-phase(t, 0, 430)+withdrawal) / 255;
    int right_offset = STRIPE_W * (255-phase(t, 80, 490)+withdrawal) / 255;
    lv_obj_set_x(boot.left, -left_offset);
    lv_obj_set_x(boot.right, WIDTH-STRIPE_W+right_offset);

    int arrival = phase(t, 80, 475);
    int opacity = arrival - phase(t, HOLD_UNTIL, 1680);
    lv_obj_set_y(boot.logo, (HEIGHT-(int)pit_theme()->splash->header.h)/2 + 10*(255-arrival)/255);
    if (lv_obj_get_style_image_opa(boot.logo, 0) != opacity)
        lv_obj_set_style_image_opa(boot.logo, (lv_opa_t)opacity, 0);

    /* Only the final crossfade repaints the full display. The hold is static. */
    int navy_opacity = 255-phase(t, 1590, END_AT);
    if (lv_obj_get_style_bg_opa(boot.overlay, 0) != navy_opacity)
        lv_obj_set_style_bg_opa(boot.overlay, (lv_opa_t)navy_opacity, 0);
}

static void delete_overlay(lv_event_t *event)
{
    (void)event;
    if (boot.timer) lv_timer_delete(boot.timer);
    boot.timer = NULL;
    boot.overlay = NULL;
}

void team_boot_finish(void)
{
    if (!boot.overlay) return;
    /* A finger held across the transition belongs to the splash. The next
     * dashboard interaction must begin with a fresh contact. */
    lv_display_t *display = lv_obj_get_display(boot.overlay);
    for (lv_indev_t *input = lv_indev_get_next(NULL); input; input = lv_indev_get_next(input)) {
        if (lv_indev_get_display(input) == display &&
            lv_indev_get_type(input) == LV_INDEV_TYPE_POINTER &&
            lv_indev_get_state(input) == LV_INDEV_STATE_PRESSED)
            lv_indev_wait_release(input);
    }
    lv_obj_delete(boot.overlay);
}

static void on_timer(lv_timer_t *timer)
{
    (void)timer;
    uint32_t t = lv_tick_elaps(boot.started);
    if (t >= END_AT || boot.skip) team_boot_finish();
    else advance(t);
}

static void skip_on_click(lv_event_t *event)
{
    (void)event;
    boot.skip = true;
    lv_timer_ready(boot.timer);
}

void team_boot_start(lv_obj_t *screen)
{
    if (!screen) return;
    team_boot_finish();
    boot.skip = false;
    boot.overlay = lv_obj_create(screen);
    lv_obj_remove_style_all(boot.overlay);
    lv_obj_remove_flag(boot.overlay, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_add_flag(boot.overlay, LV_OBJ_FLAG_CLICKABLE | LV_OBJ_FLAG_PRESS_LOCK);
    lv_obj_set_size(boot.overlay, WIDTH, HEIGHT);
    lv_obj_set_style_bg_color(boot.overlay, lv_color_hex(pit_theme()->colors[PIT_BG]), 0);
    lv_obj_add_event_cb(boot.overlay, delete_overlay, LV_EVENT_DELETE, NULL);

    boot.left = make_stripes(boot.overlay);
    lv_obj_set_y(boot.left, HEIGHT-STRIPE_H);
    boot.right = make_stripes(boot.overlay);
    boot.logo = lv_image_create(boot.overlay);
    lv_image_set_src(boot.logo, pit_theme()->splash);
    lv_obj_set_x(boot.logo, (WIDTH-(int)pit_theme()->splash->header.w)/2);
    boot.started = lv_tick_get();
    advance(0);
    boot.timer = lv_timer_create(on_timer, 25, NULL);
    if (!boot.timer) {
        team_boot_finish();
        return;
    }
    lv_obj_add_event_cb(boot.overlay, skip_on_click, LV_EVENT_CLICKED, NULL);
}

bool team_boot_active(void)
{
    return boot.overlay != NULL;
}
