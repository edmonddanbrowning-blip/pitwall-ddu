#include "theme_store.h"
#include "livery.h"
#include "nvs_flash.h"
#include "nvs.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include <stdatomic.h>
#include <string.h>

/* Only the last deliberate selection is stored. No map, telemetry, or
 * periodic theme queries are written to flash. Never erase an NVS partition
 * when init fails: in that case the board can still change theme in RAM. */
static atomic_int requested, committed;
static atomic_bool failed;
static bool available;

int theme_store_load(void)
{
    available = nvs_flash_init()==ESP_OK;
    int initial=0;
    nvs_handle_t handle;
    if (available && nvs_open("pitwall",NVS_READONLY,&handle)==ESP_OK) {
        char key[20]; size_t length=sizeof key;
        if (nvs_get_str(handle,"livery",key,&length)==ESP_OK && length>1) {
            int old=pit_theme_lookup(key,length-1);
            if (old>=0) initial=old;
        }
        nvs_close(handle);
    }
    atomic_store(&requested,initial);
    atomic_store(&committed,initial);
    atomic_store(&failed,!available);
    return initial;
}

void theme_store_request(int index)
{
    if (index<0 || (unsigned)index>=pit_theme_count) return;
    if (atomic_exchange(&requested,index)!=index && available)
        atomic_store(&failed,false);
}

const char *theme_store_status(void)
{
    if (atomic_load(&failed)) return "RAM";
    return atomic_load(&committed)==atomic_load(&requested) ? "SAVED" : "PENDING";
}

void theme_store_run(void)
{
    if (!available) return;
    int candidate=-1;
    unsigned stable=0;
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(200));
        int wanted=atomic_load(&requested);
        if (candidate!=wanted) { candidate=wanted; stable=0; continue; }
        if (candidate==atomic_load(&committed) || atomic_load(&failed)) continue;
        if (++stable<8) continue;
        nvs_handle_t handle;
        esp_err_t result=nvs_open("pitwall",NVS_READWRITE,&handle);
        if (result==ESP_OK) {
            result=nvs_set_str(handle,"livery",pit_themes[candidate].key);
            if (result==ESP_OK) result=nvs_commit(handle);
            nvs_close(handle);
        }
        if (result==ESP_OK) atomic_store(&committed,candidate);
        else if (atomic_load(&requested)==candidate) atomic_store(&failed,true);
    }
}
