#include "touch_input.h"
#include "board.h"
#include "race_ui.h"
#include "esp_lvgl_port.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/task.h"
#include <string.h>

#define SAMPLE_CAPACITY 48
#define MAX_SAMPLE_AGE_US 180000
#define GT911_STATUS 0x814e
typedef struct {int64_t us;lv_point_t point;bool pressed,cancelled;} sample_t;
static struct {
    esp_lcd_touch_handle_t touch;
    lv_indev_t *input;
    sample_t queue[SAMPLE_CAPACITY],delivered;
    unsigned head,count,peak;
    bool suppress,physical_down;
    int64_t last_ok_us;
    uint32_t polls,frames,errors,dropped,contacts;
    uint32_t max_gap_us,max_age_us;
} state;
static portMUX_TYPE lock=portMUX_INITIALIZER_UNLOCKED;
static const char *TAG="ddu_touch";

static void read_sample(lv_indev_t *input,lv_indev_data_t *data)
{
    int64_t now=esp_timer_get_time();
    bool cancel=false;
    portENTER_CRITICAL(&lock);
    if(state.last_ok_us&&now-state.last_ok_us>MAX_SAMPLE_AGE_US){
        state.dropped+=state.count;state.head=state.count=0;
        state.suppress=true;state.delivered.pressed=false;cancel=true;
    }
    if(state.count){
        sample_t next=state.queue[state.head];
        /* A long redraw can leave a prefix of outdated coordinates for a
         * contact already delivered to LVGL. Skip only its old movements;
         * never skip a release, cancellation, or the start of a new touch. */
        while(state.count>1 && now-next.us>MAX_SAMPLE_AGE_US &&
              state.delivered.pressed && next.pressed && !next.cancelled) {
            state.head=(state.head+1)%SAMPLE_CAPACITY;
            state.count--;
            state.dropped++;
            next=state.queue[state.head];
        }
        if(now-next.us>MAX_SAMPLE_AGE_US){
            /* Never replay old swipes after a long render/stall. Wait for an
             * actual release before accepting a new contact. */
            state.dropped+=state.count;state.head=state.count=0;
            /* If the physical release was among the discarded samples, the
             * next fresh press must still be accepted on its first attempt. */
            state.suppress=state.physical_down;state.delivered.pressed=false;cancel=true;
        }else{
            state.head=(state.head+1)%SAMPLE_CAPACITY;state.count--;
            state.delivered=next;
            cancel=next.cancelled;
            uint32_t age=(uint32_t)(now-next.us);
            if(age>state.max_age_us)state.max_age_us=age;
        }
    }
    data->point=state.delivered.point;
    data->state=state.delivered.pressed?LV_INDEV_STATE_PRESSED:LV_INDEV_STATE_RELEASED;
    data->continue_reading=state.count>0;
    portEXIT_CRITICAL(&lock);
    if(cancel){lv_indev_wait_release(input);race_ui_cancel_touch();}
}

static void enqueue(sample_t sample)
{
    portENTER_CRITICAL(&lock);
    if(state.suppress&&sample.pressed){portEXIT_CRITICAL(&lock);return;}
    if(state.count==SAMPLE_CAPACITY){
        state.dropped+=state.count;state.head=state.count=0;
        state.suppress=state.physical_down;sample.pressed=false;sample.cancelled=true;
    }
    state.queue[(state.head+state.count)%SAMPLE_CAPACITY]=sample;
    state.count++;
    if(state.count>state.peak)state.peak=state.count;
    portEXIT_CRITICAL(&lock);
    /* Wake the LVGL task; the sampling task never touches LVGL objects. */
    lvgl_port_task_wake(LVGL_PORT_EVENT_TOUCH,NULL);
}

static void sample_task(void *arg)
{
    (void)arg;
    TickType_t tick=xTaskGetTickCount();
    sample_t previous={0};
    int64_t last_poll=esp_timer_get_time();
    for(;;){
        int64_t now=esp_timer_get_time();
        uint8_t status=0,point[8];
        esp_err_t err=esp_lcd_panel_io_rx_param(state.touch->io,GT911_STATUS,&status,1);
        bool ready=err==ESP_OK&&(status&0x80);
        unsigned points=status&0x0f;
        if(ready&&points>0&&points<=5)
            err=esp_lcd_panel_io_rx_param(state.touch->io,GT911_STATUS+1,point,sizeof(point));
        if(ready&&err==ESP_OK){
            uint8_t clear=0;
            err=esp_lcd_panel_io_tx_param(state.touch->io,GT911_STATUS,&clear,1);
        }
        bool wake=false;
        sample_t sample=previous;
        portENTER_CRITICAL(&lock);
        state.polls++;
        uint32_t gap=(uint32_t)(now-last_poll);
        if(gap>state.max_gap_us)state.max_gap_us=gap;
        if(err!=ESP_OK)state.errors++;
        else state.last_ok_us=now;
        if(ready&&err==ESP_OK){
            state.frames++;
            sample.us=now;sample.pressed=points==1;sample.cancelled=false;
            state.physical_down=points>0;
            if(sample.pressed){
                sample.point.x=point[1]|((uint16_t)point[2]<<8);
                sample.point.y=point[3]|((uint16_t)point[4]<<8);
                if(sample.point.x>=BOARD_WIDTH||sample.point.y>=BOARD_HEIGHT){sample.pressed=false;sample.cancelled=true;state.suppress=true;}
            }
            /* Multiple fingers cancel this contact until all fingers leave. */
            if(points>1){state.suppress=true;sample.pressed=false;sample.cancelled=true;}
            else if(points==0)state.suppress=false;
            if(sample.pressed&&!previous.pressed)state.contacts++;
            wake=sample.pressed||previous.pressed;
        }
        portEXIT_CRITICAL(&lock);
        if(wake)enqueue(sample);
        previous=sample;last_poll=now;
        xTaskDelayUntil(&tick,pdMS_TO_TICKS(BOARD_TOUCH_POLL_MS));
    }
}

lv_indev_t *ddu_touch_input_create(lv_display_t *display,esp_lcd_touch_handle_t touch)
{
    /* Called with the LVGL lock. GT911 is initialized by board_init; no other
     * code reads/acknowledges its reports once this task is running. */
    memset(&state,0,sizeof(state));state.touch=touch;
    state.input=lv_indev_create();
    if(!state.input)return NULL;
    lv_indev_set_type(state.input,LV_INDEV_TYPE_POINTER);
    lv_indev_set_display(state.input,display);
    lv_indev_set_read_cb(state.input,read_sample);
    lv_timer_set_period(lv_indev_get_read_timer(state.input),BOARD_TOUCH_POLL_MS);
    if(xTaskCreatePinnedToCore(sample_task,"dduTouch",4096,NULL,5,NULL,0)!=pdPASS){
        lv_indev_delete(state.input);return NULL;
    }
    ESP_LOGI(TAG,"GT911 independent CPU0 sampling every %u ms; LVGL consumes on CPU1",BOARD_TOUCH_POLL_MS);
    return state.input;
}

void ddu_touch_input_report(void)
{
    portENTER_CRITICAL(&lock);
    uint32_t polls=state.polls,frames=state.frames,errors=state.errors,dropped=state.dropped,contacts=state.contacts;
    uint32_t gap=state.max_gap_us,age=state.max_age_us;unsigned peak=state.peak;
    state.polls=state.frames=state.errors=state.dropped=state.contacts=0;
    state.max_gap_us=state.max_age_us=0;state.peak=state.count;
    portEXIT_CRITICAL(&lock);
    ESP_LOGI(TAG,"polls=%u frames=%u contacts=%u | max poll gap=%.1f ms, sample age=%.1f ms, queue peak=%u | errors=%u dropped=%u",
        (unsigned)polls,(unsigned)frames,(unsigned)contacts,gap/1000.0,age/1000.0,peak,(unsigned)errors,(unsigned)dropped);
}
uint32_t ddu_touch_input_timestamp_ms(void)
{
    portENTER_CRITICAL(&lock);int64_t us=state.delivered.us;portEXIT_CRITICAL(&lock);
    return (uint32_t)(us/1000);
}
