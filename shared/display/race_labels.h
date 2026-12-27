#pragma once
#include "lvgl.h"
#include <string.h>

/* Collect the visible LVGL labels in object-tree order for screen readers. */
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

static const char *race_visible_labels(void)
{
    static char out[4096];
    size_t used = 0;
    append_labels(lv_screen_active(), out, sizeof out, &used);
    out[used] = '\0';
    return out;
}
