set(PITWALL_ART "${CMAKE_CURRENT_BINARY_DIR}/livery_art.c")
set(PITWALL_ASSETS "${CMAKE_CURRENT_LIST_DIR}/../assets")
idf_component_register(
    SRCS "main.c" "board.c" "touch_input.c" "drag_probe.c" "race_ui.c" "race_drag.c" "race_pan_cache.c"
         "race_model.c" "race_packet.c" "race_map.c"
         "team_boot.c" "${PITWALL_ART}" "theme_store.c"
    INCLUDE_DIRS "."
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
