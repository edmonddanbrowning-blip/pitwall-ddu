#pragma once
#include "esp_lcd_panel_ops.h"
#include "esp_lcd_touch_gt911.h"

/* Waveshare ESP32-S3-Touch-LCD-7 (N16R8, ST7262 RGB, GT911), not the 7B. */
#define BOARD_WIDTH 800
#define BOARD_HEIGHT 480
#define BOARD_RGB_PCLK_HZ 16000000
#define BOARD_RGB_BOUNCE_LINES 10
#define BOARD_UI_UPDATE_MS 16
#define BOARD_LVGL_REFRESH_MS 16
#define BOARD_TOUCH_POLL_MS 8

esp_err_t board_init(esp_lcd_panel_handle_t *panel,esp_lcd_touch_handle_t *touch);
esp_err_t board_backlight(bool on);
