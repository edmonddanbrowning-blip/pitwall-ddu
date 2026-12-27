#include "board.h"
#include "driver/gpio.h"
#include "driver/i2c_master.h"
#include "esp_check.h"
#include "esp_lcd_panel_rgb.h"
#include "esp_lcd_panel_io.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

/* Source: Waveshare official demo and schematic, ESP32-S3-Touch-LCD-7. See licenses/README.md.
 * RGB D0..D15 and the 4/8/8 timings match the vendor example exactly.
 * CH422G registers use different I2C slave addresses (0x24 configuration, 0x38 output).
 */
static const char *TAG="waveshare_7";
static i2c_master_bus_handle_t bus;
static i2c_master_dev_handle_t expander_config,expander_output;
enum { TP_RST=1<<1, LCD_BL=1<<2, LCD_RST=1<<3, SD_CS=1<<4 };
/* USB_SEL bit 5 remains 0, matching the vendor's final backlight-on value 0x1e.
 * SD_CS stays high; changing backlight must not reset touch or change USB routing. */
static uint8_t output_state=SD_CS|TP_RST;

static esp_err_t write_output(uint8_t value)
{
    ESP_RETURN_ON_ERROR(i2c_master_transmit(expander_output,&value,1,1000),TAG,"CH422G output");
    output_state=value;
    return ESP_OK;
}

esp_err_t board_backlight(bool on)
{
    return write_output(on?(output_state|LCD_BL):(output_state&~LCD_BL));
}

static esp_err_t init_i2c_and_resets(void)
{
    const i2c_master_bus_config_t cfg={
        .i2c_port=I2C_NUM_0,.sda_io_num=GPIO_NUM_8,.scl_io_num=GPIO_NUM_9,
        .clk_source=I2C_CLK_SRC_DEFAULT,.glitch_ignore_cnt=7,
        .flags.enable_internal_pullup=true,
    };
    ESP_RETURN_ON_ERROR(i2c_new_master_bus(&cfg,&bus),TAG,"I2C bus");
    i2c_device_config_t device={.dev_addr_length=I2C_ADDR_BIT_LEN_7,.scl_speed_hz=400000,.device_address=0x24};
    ESP_RETURN_ON_ERROR(i2c_master_bus_add_device(bus,&device,&expander_config),TAG,"CH422G config device");
    device.device_address=0x38;
    ESP_RETURN_ON_ERROR(i2c_master_bus_add_device(bus,&device,&expander_output),TAG,"CH422G output device");
    const uint8_t output_mode=0x01;
    ESP_RETURN_ON_ERROR(i2c_master_transmit(expander_config,&output_mode,1,1000),TAG,"CH422G output mode");
    ESP_RETURN_ON_ERROR(write_output(output_state),TAG,"LCD reset assert");
    vTaskDelay(pdMS_TO_TICKS(10));
    ESP_RETURN_ON_ERROR(write_output(output_state|LCD_RST),TAG,"LCD reset release");
    vTaskDelay(pdMS_TO_TICKS(100));

    /* Holding INT low across reset selects GT911 address 0x5d. Release it afterwards. */
    ESP_RETURN_ON_ERROR(gpio_set_direction(GPIO_NUM_4,GPIO_MODE_OUTPUT),TAG,"GT911 INT direction");
    ESP_RETURN_ON_ERROR(gpio_set_level(GPIO_NUM_4,0),TAG,"GT911 address select");
    vTaskDelay(pdMS_TO_TICKS(10));
    ESP_RETURN_ON_ERROR(write_output(output_state&~TP_RST),TAG,"Touch reset assert");
    vTaskDelay(pdMS_TO_TICKS(100));
    ESP_RETURN_ON_ERROR(write_output(output_state|TP_RST),TAG,"Touch reset release");
    vTaskDelay(pdMS_TO_TICKS(200));
    ESP_RETURN_ON_ERROR(gpio_reset_pin(GPIO_NUM_4),TAG,"Release GT911 INT");
    return ESP_OK;
}

esp_err_t board_init(esp_lcd_panel_handle_t *panel,esp_lcd_touch_handle_t *touch)
{
    ESP_RETURN_ON_ERROR(init_i2c_and_resets(),TAG,"Board reset");
    const esp_lcd_rgb_panel_config_t lcd={
        .clk_src=LCD_CLK_SRC_DEFAULT,
        .timings={
            .pclk_hz=BOARD_RGB_PCLK_HZ,.h_res=BOARD_WIDTH,.v_res=BOARD_HEIGHT,
            .hsync_pulse_width=4,.hsync_back_porch=8,.hsync_front_porch=8,
            .vsync_pulse_width=4,.vsync_back_porch=8,.vsync_front_porch=8,
            .flags.pclk_active_neg=true,
        },
        .data_width=16,.bits_per_pixel=16,.num_fbs=2,
        .bounce_buffer_size_px=BOARD_WIDTH*BOARD_RGB_BOUNCE_LINES,
        .sram_trans_align=4,.psram_trans_align=64,
        .hsync_gpio_num=46,.vsync_gpio_num=3,.de_gpio_num=5,.pclk_gpio_num=7,.disp_gpio_num=-1,
        .data_gpio_nums={14,38,18,17,10,39,0,45,48,47,21,1,2,42,41,40},
        .flags.fb_in_psram=true,
    };
    ESP_RETURN_ON_ERROR(esp_lcd_new_rgb_panel(&lcd,panel),TAG,"RGB panel");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_reset(*panel),TAG,"RGB reset");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_init(*panel),TAG,"RGB start");

    esp_lcd_panel_io_handle_t touch_io;
    esp_lcd_panel_io_i2c_config_t io=ESP_LCD_TOUCH_IO_I2C_GT911_CONFIG();
    io.scl_speed_hz=400000;
    ESP_RETURN_ON_ERROR(esp_lcd_new_panel_io_i2c(bus,&io,&touch_io),TAG,"GT911 IO");
    const esp_lcd_touch_config_t touch_cfg={
        .x_max=BOARD_WIDTH,.y_max=BOARD_HEIGHT,
        .rst_gpio_num=GPIO_NUM_NC,.int_gpio_num=GPIO_NUM_NC,
        .levels={.reset=0,.interrupt=0},
        .flags={.swap_xy=false,.mirror_x=false,.mirror_y=false},
    };
    /* Poll the controller through LVGL, like Waveshare's IDF demo. */
    ESP_RETURN_ON_ERROR(esp_lcd_touch_new_i2c_gt911(touch_io,&touch_cfg,touch),TAG,"GT911 controller");
    ESP_LOGI(TAG,"ST7262 RGB 800x480, GT911 0x5d, CH422G initialized; backlight off");
    return ESP_OK;
}
