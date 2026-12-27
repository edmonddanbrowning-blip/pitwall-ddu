/* Pitwall's WPF preview uses the same packet decoder, LVGL scene and RGB565
 * buffers as the display. One instance per process, serialized by the host. */
#include "race_ui.h"
#include "race_labels.h"
#include "livery.h"
#include "race_packet.h"
#include <stdlib.h>

enum { WIDTH = 800, HEIGHT = 480 };
static _Alignas(16) uint16_t pixels[WIDTH * HEIGHT];
static lv_display_t *screen;
static uint32_t clock_ms;
static race_feed_t feed;

void *ddu_lvgl_pool_alloc(size_t size) { return malloc(size); }
static uint32_t tick(void) { return clock_ms; }
static void flush(lv_display_t *display, const lv_area_t *area, uint8_t *data)
{
    (void)area;
    (void)data;
    lv_display_flush_ready(display);
}

__declspec(dllexport) int pitwall_track(const char *packet, int size)
{
    if (!packet || size <= 0) {
        race_map_clear();
        return 0;
    }
    return race_map_accept(packet, (size_t)size) ? race_map_active_id() : -1;
}

__declspec(dllexport) const uint16_t *pitwall_render(const char *packet, int size,
                                                    int theme, int page, uint32_t now)
{
    if (page < 0 || page >= RACE_PAGE_COUNT || theme < 0 || (unsigned)theme >= pit_theme_count ||
        size <= 0 || !race_feed_accept(&feed, packet, (size_t)size, now)) return NULL;
    clock_ms = now;
    if (!screen) {
        lv_init();
        lv_tick_set_cb(tick);
        screen = lv_display_create(WIDTH, HEIGHT);
        lv_display_set_color_format(screen, LV_COLOR_FORMAT_RGB565);
        lv_display_set_buffers(screen, pixels, NULL, sizeof pixels, LV_DISPLAY_RENDER_MODE_DIRECT);
        lv_display_set_flush_cb(screen, flush);
        race_ui_set_theme(theme);
        race_ui_create(lv_screen_active());
    }
    race_frame_t frame;
    race_feed_read(&feed, now, 0, &frame);
    if (theme != pit_theme_index()) race_ui_set_theme(theme);
    if (page != race_ui_page()) race_ui_select_page(page);
    race_ui_update(&frame);
    lv_timer_handler();
    lv_refr_now(screen);
    return pixels;
}

__declspec(dllexport) int pitwall_labels(char *buffer, int capacity)
{
    if (!screen || !buffer || capacity <= 0) return 0;
    const char *labels = race_visible_labels();
    size_t length = strlen(labels);
    if (length > (size_t)capacity) return 0;
    memcpy(buffer, labels, length);
    return (int)length;
}
