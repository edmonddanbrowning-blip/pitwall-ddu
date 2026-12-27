set(PITWALL_ART "${CMAKE_CURRENT_BINARY_DIR}/livery_art.c")
get_filename_component(SHARED "${CMAKE_CURRENT_LIST_DIR}/../../shared" ABSOLUTE)
set(PITWALL_ASSETS "${SHARED}/themes")
set(UI "${SHARED}/display")
set(MODEL "${SHARED}/telemetry")

idf_component_register(
    SRCS "main.c" "board.c" "touch_input.c" "drag_probe.c" "theme_store.c"
         "${MODEL}/race_model.c" "${MODEL}/race_packet.c" "${MODEL}/race_map.c"
         "${UI}/race_ui.c" "${UI}/race_drag.c" "${UI}/race_pan_cache.c"
         "${UI}/team_boot.c" "${PITWALL_ART}"
    INCLUDE_DIRS "." "${MODEL}" "${UI}"
    REQUIRES nvs_flash esp_lcd esp_driver_gpio esp_driver_i2c esp_driver_usb_serial_jtag esp_psram esp_timer esp_app_format vfs
             lvgl__lvgl espressif__esp_lvgl_port espressif__esp_lcd_touch_gt911)

# The IDF requirements pass stops at idf_component_register.
add_custom_command(
    OUTPUT "${PITWALL_ART}"
    COMMAND "${PYTHON}" "${PITWALL_ASSETS}/liveries.py" --out "${PITWALL_ART}"
    DEPENDS "${PITWALL_ASSETS}/liveries.py" "${PITWALL_ASSETS}/themes.json"
    VERBATIM
)

target_compile_options(${COMPONENT_LIB} PRIVATE -Wall -Wextra)
