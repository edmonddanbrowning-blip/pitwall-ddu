#include "race_ui.h"
#include "race_drag.h"
#include "race_pan_cache.h"
#include "team_boot.h"
#include "livery.h"
#include "race_packet.h"
#include <stdlib.h>
#include <string.h>

#define EXPORT(n) __attribute__((export_name(#n)))
enum { WIDTH = 800, HEIGHT = 480 };
static lv_display_t *screen;
static lv_indev_t *touch;
static lv_point_t point;
static bool pressed, dirty;
static uint32_t clock_ms;
static race_feed_t feed;
static race_frame_t frame;
static int demo_cars=8;
static _Alignas(16) uint16_t pixels[WIDTH*HEIGHT];
#ifdef RACE_PAN_CACHE_TEST
static _Alignas(16) uint16_t back[WIDTH*HEIGHT];
static void *presented = pixels;
EXPORT(cache_active) int cache_active(void) { return race_pan_cache_active(); }
#endif
static char packet[RACE_PACKET_MAX+1];

void *ddu_lvgl_pool_alloc(size_t size) { return malloc(size); }
static uint32_t tick(void) { return clock_ms; }
static void flush(lv_display_t *d, const lv_area_t *a, uint8_t *buffer)
{
    (void)a;
#ifdef RACE_PAN_CACHE_TEST
    if (lv_display_flush_is_last(d)) presented=buffer;
#else
    (void)buffer;
#endif
    dirty = true;
    lv_display_flush_ready(d);
}
static void sample(lv_indev_t *t, lv_indev_data_t *data)
{
    (void)t;
    data->point = point;
    data->state = pressed ? LV_INDEV_STATE_PRESSED : LV_INDEV_STATE_RELEASED;
}
EXPORT(boot) void boot(uint32_t now)
{
    clock_ms = now;
    lv_init();
    lv_tick_set_cb(tick);
    screen = lv_display_create(WIDTH, HEIGHT);
    lv_display_set_color_format(screen, LV_COLOR_FORMAT_RGB565);
#ifdef RACE_PAN_CACHE_TEST
    lv_display_set_buffers(screen, pixels, back, sizeof pixels, LV_DISPLAY_RENDER_MODE_DIRECT);
#else
    lv_display_set_buffers(screen, pixels, NULL, sizeof pixels, LV_DISPLAY_RENDER_MODE_DIRECT);
#endif
    lv_display_set_flush_cb(screen, flush);
    race_ui_create(lv_screen_active());
    team_boot_start(lv_screen_active());
    touch = lv_indev_create();
    lv_indev_set_type(touch, LV_INDEV_TYPE_POINTER);
    lv_indev_set_display(touch, screen);
    lv_indev_set_read_cb(touch, sample);
    lv_indev_set_mode(touch, LV_INDEV_MODE_EVENT);
}
EXPORT(theme_count) int theme_count(void) { return (int)pit_theme_count; }
EXPORT(theme_index) int theme_index(void) { return pit_theme_index(); }
EXPORT(set_theme) int set_theme(int index) { return race_ui_set_theme(index); }
EXPORT(theme_packet) int theme_packet(int length)
{
    if (length < 8 || length > 24 || memcmp(packet,"THEME1|",7)) return 0;
    return race_ui_set_theme(pit_theme_lookup(packet+7,(size_t)length-7));
}
EXPORT(splash_active) int splash_active(void) { return team_boot_active(); }
EXPORT(replay_boot) void replay_boot(void) { team_boot_start(lv_screen_active()); }
EXPORT(finish_boot) void finish_boot(void) { team_boot_finish(); }
EXPORT(framebuffer) void *framebuffer(void)
{
#ifdef RACE_PAN_CACHE_TEST
    return presented;
#else
    return pixels;
#endif
}
EXPORT(packet_buffer) char *packet_buffer(void) { return packet; }
EXPORT(receive) int receive(int len, uint32_t now) { return race_feed_accept(&feed, packet, len, now); }
/* File validation must not disturb a working live feed or an existing replay. */
EXPORT(validate) int validate(int len)
{
    race_feed_t scratch;
    return race_feed_accept(&scratch, packet, len, 0);
}
EXPORT(demo) void demo(void) { feed.active = false; demo_cars=8; }
EXPORT(grid_size) void grid_size(int count) { demo_cars=count==RACE_CARS?RACE_CARS:8; }
EXPORT(map_packet) int map_packet(int len) { return race_map_accept(packet, len); }
EXPORT(clear_map) void clear_map(void) { race_map_clear(); }
EXPORT(map_id) int map_id(void) { return race_map_active_id(); }
EXPORT(map_version) uint32_t map_version(void) { return race_map_generation(); }
EXPORT(page) int page(void) { return race_ui_page(); }
EXPORT(page_count) int page_count(void) { return RACE_PAGE_COUNT; }
EXPORT(drag_active) int drag_active(void) { return race_drag_active(); }
EXPORT(drag_offset) int drag_offset(void) { return race_drag_offset(); }
EXPORT(select_page) void select_page(int n) { race_ui_select_page(n); }
EXPORT(step) void step(int direction) { race_ui_step(direction); }
EXPORT(navigate_packet) int navigate_packet(int len)
{
    int direction = race_nav_direction(packet, (size_t)len);
    if (!direction) return 0;
    race_ui_step(direction);
    return 1;
}

/* Actual visible LVGL labels, in object-tree order, for canvas accessibility. */
static void append_labels(lv_obj_t *object, char *out, size_t capacity, size_t *used)
{
    if (lv_obj_has_flag(object, LV_OBJ_FLAG_HIDDEN)) return;
    if (lv_obj_check_type(object, &lv_label_class)) {
        const char *label = lv_label_get_text(object);
        size_t length = strlen(label);
        if (length && length + 1 < capacity - *used) {
            memcpy(out + *used, label, length);
            *used += length;
            out[(*used)++] = '\n';
        }
    }
    uint32_t children = lv_obj_get_child_count(object);
    for (uint32_t i = 0; i < children; i++)
        append_labels(lv_obj_get_child(object, (int32_t)i), out, capacity, used);
}

EXPORT(screen_text) const char *screen_text(void)
{
    if (team_boot_active()) return pit_theme()->name;
    static char out[4096];
    size_t used = 0;
    append_labels(lv_screen_active(), out, sizeof out, &used);
    out[used] = '\0';
    return out;
}
EXPORT(pump) int pump(uint32_t now, double demo_seconds)
{
    clock_ms = now;
    if (feed.active) race_feed_read(&feed, now, demo_seconds, &frame);
    else race_sample_grid(demo_seconds, demo_cars, &frame);
    race_ui_update(&frame);
    lv_timer_handler();
    lv_refr_now(screen);
    bool changed = dirty;
    dirty = false;
    return changed;
}
EXPORT(pointer_sample) void pointer_sample(int x, int y, int state, uint32_t now)
{
    if (now) clock_ms = now;
    if (state < 0) {
        race_ui_cancel_touch();
        lv_indev_wait_release(touch);
    }
    point.x = x; point.y = y;
    pressed = state > 0;
    lv_indev_read(touch);
}
