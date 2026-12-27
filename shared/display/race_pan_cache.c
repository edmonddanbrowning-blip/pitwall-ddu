#include "race_pan_cache.h"

#if (defined(ESP_PLATFORM) || defined(RACE_PAN_CACHE_TEST)) && LV_USE_SNAPSHOT
#include "race_drag.h"
#include "team_boot.h"
#include "src/core/lv_obj_event_private.h"  /* LVGL 9.2 cover check for a tiled opaque parent. */
#include "src/display/lv_display_private.h"
#include "src/core/lv_refr_private.h"
#include <string.h>
#include <stdlib.h>
#ifdef ESP_PLATFORM
#include "esp_heap_caps.h"
#endif

enum { SLOTS = 3, WARM_AFTER_MS = 1400, WARM_INTERVAL_MS = 400,
       HOLD_MS = 120, HOLD_REFRESH_MS = 180 };
/* Each row indexes only long solid runs. All other pixels refer to the exact
 * RGB565 snapshot. Capacity exhaustion simply selects the raw row-copy path. */
enum { SPAN_WORDS = 8192, SOLID_FLAG = 0x8000, SOLID_MIN = 16 };
typedef struct {
    lv_draw_buf_t buf;
    void *allocation;
    int page;
    uint32_t stamp;
    bool external;
    uint16_t *index;
    bool indexed;
    uint32_t generation;
} tile_t;

/* Exact recipe last written to each back buffer; the source generation is
 * checked because prewarming can reuse a tile for another page or sample. */
typedef struct {
    const tile_t *left, *right;
    uint32_t left_generation, right_generation;
    int split;
    bool valid;
} recipe_t;
typedef struct {
    const recipe_t *recipe;
    const tile_t *tile;
    unsigned command;
    int row, side_end, translation, run_end, color;
} old_runs_t;

static struct {
    lv_obj_t **pages, *overlay;
    lv_display_t *display;
    const lv_draw_buf_t *presented;
    void (*render)(int);
    tile_t tiles[SLOTS];
    const tile_t *left, *right;
    int split;
    recipe_t previous[2];
    int slots, count, width, height, x0, top, presented_page;
    int anchor, neighbor, offset, preferred;
    uint32_t moved, refreshed, warmed;
    bool active, bypass;
} cache;

static void show(lv_obj_t *object, bool visible)
{
    if (visible == !lv_obj_has_flag(object, LV_OBJ_FLAG_HIDDEN)) return;
    if (visible) lv_obj_remove_flag(object, LV_OBJ_FLAG_HIDDEN);
    else lv_obj_add_flag(object, LV_OBJ_FLAG_HIDDEN);
}

static bool allocate(tile_t *slot, unsigned i)
{
    uint32_t stride = lv_draw_buf_width_to_stride(cache.width, LV_COLOR_FORMAT_RGB565);
    uint32_t bytes = stride*cache.height;
    size_t reserve = i == SLOTS-1 ? 384*1024 : 128*1024;
#ifdef ESP_PLATFORM
    const unsigned caps = MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT;
    if (heap_caps_get_largest_free_block(caps) >= bytes+reserve) {
        slot->allocation = heap_caps_aligned_alloc(32, bytes, caps);
        slot->external = slot->allocation != NULL;
    }
#endif
    if (!slot->allocation) {
        lv_mem_monitor_t m;
        lv_mem_monitor(&m);
        if (m.free_biggest_size < bytes+reserve) return false;
        slot->allocation = lv_malloc(bytes+LV_DRAW_BUF_ALIGN);
    }
    if (!slot->allocation) return false;
    void *aligned = lv_draw_buf_align(slot->allocation, LV_COLOR_FORMAT_RGB565);
    if (lv_draw_buf_init(&slot->buf, cache.width, cache.height, LV_COLOR_FORMAT_RGB565,
                         stride, aligned, bytes) != LV_RESULT_OK) return false;
    if (cache.width<SOLID_FLAG && cache.height+1<SPAN_WORDS) {
#ifdef ESP_PLATFORM
        slot->index=heap_caps_malloc(SPAN_WORDS*sizeof *slot->index, MALLOC_CAP_SPIRAM|MALLOC_CAP_8BIT);
#else
        slot->index=malloc(SPAN_WORDS*sizeof *slot->index);
#endif
    }
    slot->page = -1;
    return true;
}

static void free_storage(void)
{
    for (int i=0; i<SLOTS; i++) {
        tile_t *s = &cache.tiles[i];
        if (!s->allocation) continue;
        free(s->index);
        s->index=NULL;
#ifdef ESP_PLATFORM
        if (s->external) heap_caps_free(s->allocation);
        else
#endif
            lv_free(s->allocation);
        s->allocation = NULL;
    }
    cache.slots = 0;
}

static void presented(lv_event_t *e)
{
    lv_display_t *d = lv_event_get_target(e);
    if (!lv_display_flush_is_last(d)) return;
    cache.presented = NULL;
    if (cache.active || cache.bypass || race_drag_active() || team_boot_active()) return;
    int p = race_drag_page();
    if (lv_obj_has_flag(cache.pages[p], LV_OBJ_FLAG_HIDDEN) || lv_obj_get_x(cache.pages[p]) != 0) return;
    const lv_draw_buf_t *buf = lv_display_get_buf_active(d);
    if (buf && buf->header.cf==LV_COLOR_FORMAT_RGB565 && (int)buf->header.w >= cache.x0+cache.width &&
        (int)buf->header.h >= cache.top+cache.height) {
        cache.presented = buf;
        cache.presented_page = p;
    }
}

static void covered(lv_event_t *event)
{
    /* Only the right-hand viewport is opaque: the cached rows are written just before flush. */
    lv_cover_check_info_t *check = lv_event_get_param(event);
    check->res = LV_COVER_RES_COVER;
}

static bool index_snapshot(tile_t *tile)
{
    if (!tile->index) return false;
    unsigned out=(unsigned)cache.height+1;
    for (int y=0; y<cache.height; y++) {
        tile->index[y]=(uint16_t)out;
        const uint16_t *row=(const uint16_t *)(tile->buf.data+(size_t)y*tile->buf.header.stride);
        int literal=0;
        for (int x=0; x<cache.width;) {
            int end=x+1;
            const uint16_t color=row[x];
            while (end<cache.width && row[end]==color) end++;
            if (end-x>=SOLID_MIN) {
                if (out+3>SPAN_WORDS) return false;
                if (literal<x) tile->index[out++]=(uint16_t)x;
                tile->index[out++]=(uint16_t)(end|SOLID_FLAG);
                tile->index[out++]=color;
                literal=end;
            }
            x=end;
        }
        if (literal<cache.width) {
            if (out==SPAN_WORDS) return false;
            tile->index[out++]=(uint16_t)cache.width;
        }
    }
    tile->index[cache.height]=(uint16_t)out;
    return true;
}

static void fill_pixels(uint16_t *dst, int count, uint16_t color)
{
    if (((uintptr_t)dst & 3) && count) { *dst++=color; count--; }
    const uint32_t word=color|(uint32_t)color<<16;
    /* Use aligned word stores, including colors whose bytes differ. */
    while (count>=8) {
        memcpy(dst,&word,4); memcpy(dst+2,&word,4);
        memcpy(dst+4,&word,4); memcpy(dst+6,&word,4);
        dst+=8; count-=8;
    }
    while (count>=2) { memcpy(dst,&word,4); dst+=2; count-=2; }
    if (count) *dst=color;
}

static void seek_old_run(old_runs_t *r, int x)
{
    if (x>=r->side_end) {
        bool left=x<r->recipe->split;
        r->tile=left ? r->recipe->left : r->recipe->right;
        r->side_end=left ? r->recipe->split : cache.width;
        r->translation=left ? r->recipe->split-cache.width : r->recipe->split;
        if (r->tile && r->tile->indexed) r->command=r->tile->index[r->row];
    }
    if (!r->tile || !r->tile->indexed) {
        r->run_end=r->side_end;
        r->color=-1;
        return;
    }
    do {
        unsigned code=r->tile->index[r->command++];
        r->color=code&SOLID_FLAG ? (int)r->tile->index[r->command++] : -1;
        r->run_end=LV_MIN(r->side_end, (int)(code & ~SOLID_FLAG)+r->translation);
    } while (r->run_end<=x);
}

static void fill_changed(uint16_t *dst,int x,int length,uint16_t color,old_runs_t *r)
{
    if (!r->recipe) { fill_pixels(dst,length,color); return; }
    int end=x+length;
    while (x<end) {
        if (r->run_end<=x) seek_old_run(r,x);
        int n=LV_MIN(end,r->run_end)-x;
        if (r->color!=color) fill_pixels(dst,n,color);
        dst+=n; x+=n;
    }
}

static recipe_t *target_recipe(lv_display_t *d)
{
    return &cache.previous[d->buf_act!=d->buf_1];
}

/* Direct mode may copy the previous dirty area into this buffer even on a
 * refresh that has no flush. A full-panel invalidation excludes those pixels
 * from LVGL's sync. In all other cases discard this buffer's old recipe. */
static void before_refresh(lv_event_t *event)
{
    lv_display_t *d=lv_event_get_target(event);
    if (!cache.active) return;
    for (unsigned i=0;i<d->inv_p;i++) {
        const lv_area_t *a=&d->inv_areas[i];
        if (a->x1<=cache.x0 && a->x2>=cache.x0+cache.width-1 && a->y1<=cache.top && a->y2>=cache.top+cache.height-1) return;
    }
    target_recipe(d)->valid=false;
}

static void copy_pixels(const tile_t *tile, int row, int x, int end, uint16_t *dst,
                        int output_x, old_runs_t *old)
{
    const uint16_t *src=(const uint16_t *)(tile->buf.data+(size_t)row*tile->buf.header.stride);
    if (!tile->indexed) { memcpy(dst,src+x,(size_t)(end-x)*2); return; }
    unsigned command=tile->index[row];
    while (x<end) {
        uint16_t node=tile->index[command++];
        int span_end=node & ~SOLID_FLAG;
        uint16_t color=0;
        if (node & SOLID_FLAG) color=tile->index[command++];
        if (span_end<=x) continue;
        int n=LV_MIN(end,span_end)-x;
        if (node & SOLID_FLAG) fill_changed(dst,output_x,n,color,old);
        else memcpy(dst,src+x,(size_t)n*2);
        x+=n; dst+=n; output_x+=n;
    }
}

/* Direct mode supplies the whole back buffer for each dirty rectangle. All
 * LVGL drawing and buffer synchronization have completed at FLUSH_START;
 * the RGB driver still owns the subsequent submission, swap and VSYNC wait.
 * A row consists of the end of the left tile and the beginning of the right
 * tile. Translate the physical dirty rectangle into panel coordinates.
 * The gear, LEDs and tyres stay live even on a full-screen invalidation. */
static void blit(lv_event_t *event)
{
    if (!cache.active || team_boot_active() || !cache.left) return;
    const lv_area_t *clip=lv_event_get_param(event);
    const lv_draw_buf_t *target=lv_display_get_buf_active(cache.display);
    int x1=LV_MAX(0, clip->x1-cache.x0), x2=LV_MIN(cache.width, clip->x2+1-cache.x0);
    int y1=LV_MAX(cache.top, clip->y1), y2=LV_MIN(cache.top+cache.height, clip->y2+1);
    if (x1>=x2 || y1>=y2) return;
    recipe_t *old=target_recipe(cache.display);
    bool panel_only=clip->x1==cache.x0 && clip->x2==cache.x0+cache.width-1 &&
                   clip->y1==cache.top && clip->y2==cache.top+cache.height-1;
    /* With a larger dirty rectangle the root may have been drawn behind our
     * overlay. Skip only for an exact covered rectangle and an intact recipe. */
    bool compare=panel_only && old->valid && old->left && old->left_generation==old->left->generation &&
                 (!old->right || old->right_generation==old->right->generation);
    old->valid=false;
    const int cut=LV_CLAMP(x1, cache.split, x2);
    for (int y=y1;y<y2;y++) {
        int row=y-cache.top;
        uint16_t *dest=(uint16_t *)(target->data+(size_t)y*target->header.stride)+cache.x0;
        old_runs_t prior={.recipe=compare ? old : NULL,.row=row};
        if (cut>x1) {
            int srcx=cache.width-cache.split+x1;
            copy_pixels(cache.left,row,srcx,srcx+cut-x1,dest+x1,x1,&prior);
        }
        if (x2>cut) {
            int srcx=cut-cache.split;
            copy_pixels(cache.right,row,srcx,srcx+x2-cut,dest+cut,cut,&prior);
        }
    }
    if (x1==0 && x2==cache.width && y1==cache.top && y2==cache.top+cache.height) {
        *old=(recipe_t){.left=cache.left,.right=cache.right,.split=cache.split,
                        .left_generation=cache.left->generation,
                        .right_generation=cache.right?cache.right->generation:0,.valid=true};
    }
}

static void destroyed(lv_event_t *event)
{
    (void)event;
    lv_display_remove_event_cb_with_user_data(cache.display, presented, NULL);
    lv_display_remove_event_cb_with_user_data(cache.display, blit, NULL);
    lv_display_remove_event_cb_with_user_data(cache.display, before_refresh, NULL);
    free_storage();
    memset(&cache, 0, sizeof cache);
}

static tile_t *lookup(int page)
{
    for (int i=0; i<cache.slots; i++) if (cache.tiles[i].page==page) return &cache.tiles[i];
    return NULL;
}

/* Protect the other half of the current pair; replace the oldest inactive
 * tile if reversing across the origin or prewarming a different neighbor. */
static tile_t *obtain(int page, int protect)
{
    tile_t *p = lookup(page), *victim = NULL;
    if (p) return p;
    for (int i=0; i<cache.slots; i++) {
        p = &cache.tiles[i];
        if (p->page < 0) return p;
        if (p->page == protect) continue;
        if (!victim || lv_tick_elaps(p->stamp) > lv_tick_elaps(victim->stamp)) victim=p;
    }
    return victim;
}

static bool capture(tile_t *slot, int page, bool from_display)
{
    if (!slot) return false;
    if (from_display && cache.presented && cache.presented_page==page) {
        const lv_draw_buf_t *src=cache.presented;
        const uint8_t *first=src->data+(size_t)cache.top*src->header.stride+2*cache.x0;
        for (int y=0; y<cache.height; y++)
            memcpy(slot->buf.data+(size_t)y*slot->buf.header.stride,
                   first+(size_t)y*src->header.stride, (size_t)cache.width*2);
    } else {
        lv_obj_t *obj = cache.pages[page];
        cache.render(page);
        /* lv_snapshot_take_to_draw_buf calls lv_obj_redraw on the supplied
         * object directly: hidden descendants stay hidden, but the page root
         * itself can be snapped without exposing it on the main display. */
        lv_result_t result = lv_snapshot_take_to_draw_buf(obj, LV_COLOR_FORMAT_RGB565, &slot->buf);
        if (result != LV_RESULT_OK) { slot->page = -1; return false; }
    }
    slot->page = page;
    slot->indexed=index_snapshot(slot);
    slot->generation++;
    slot->stamp = lv_tick_get();
    return true;
}

static void set_tiles(tile_t *origin, tile_t *next, int x)
{
    cache.left = x>0 ? next : origin;
    cache.right = x>0 ? origin : next;
    cache.split = x>0 ? x : cache.width+x;
    /* LVGL 9.2 object invalidation expands the transformed bottom/right
     * bounds by one pixel. That crosses into the tyre strip, defeats cover
     * testing and repaints the entire panel behind the cached image.
     * These are the exact, unrotated screen coordinates checked at init. */
    const lv_area_t panel = {cache.x0, cache.top,
                             cache.x0+cache.width-1, cache.top+cache.height-1};
    lv_inv_area(cache.display, &panel);
}

static void live_pair(int a, int b, int x)
{
    cache.render(a);
    if (b>=0) cache.render(b);
    for (int i=0; i<cache.count; i++) show(cache.pages[i], i==a || i==b);
    lv_obj_set_x(cache.pages[a], x);
    if (b>=0) lv_obj_set_x(cache.pages[b], x+(x<0?cache.width:-cache.width));
    show(cache.overlay, false);
    cache.active=false;
    cache.bypass=true;
    cache.presented=NULL;
}

void race_pan_cache_init(lv_obj_t **pages, int count, int width, int height, void (*render_page)(int))
{
    if (cache.overlay || !pages || count<2 || width<=0 || height<=0 || !render_page) return;
    cache.display=lv_obj_get_display(pages[0]);
    if (lv_display_get_color_format(cache.display)!=LV_COLOR_FORMAT_RGB565 ||
        cache.display->render_mode!=LV_DISPLAY_RENDER_MODE_DIRECT ||
        lv_display_get_rotation(cache.display)!=LV_DISPLAY_ROTATION_0 ||
        lv_display_get_offset_x(cache.display) || lv_display_get_offset_y(cache.display)) return;
    cache.pages=pages; cache.count=count; cache.width=width; cache.height=height;
    cache.render=render_page; cache.preferred=1;
    lv_obj_update_layout(pages[0]);
    /* Pages are local to a clipped parent; flush buffers use screen coordinates. */
    lv_area_t a;
    lv_obj_get_coords(pages[0], &a);
    if (a.x1<0 || a.y1<0 || lv_area_get_width(&a)!=width || lv_area_get_height(&a)!=height ||
        a.x2>=lv_display_get_horizontal_resolution(cache.display) ||
        a.y2>=lv_display_get_vertical_resolution(cache.display)) return;
    cache.x0=a.x1;
    cache.top=a.y1;
    for (unsigned i=0; i<SLOTS && allocate(&cache.tiles[i], i); i++) cache.slots++;
    if (cache.slots<2) { free_storage(); return; }
    cache.overlay=lv_obj_create(lv_obj_get_parent(pages[0]));
    lv_obj_remove_style_all(cache.overlay);
    lv_obj_set_pos(cache.overlay, 0, 0);
    lv_obj_set_size(cache.overlay, width, height);
    lv_obj_remove_flag(cache.overlay, LV_OBJ_FLAG_CLICKABLE|LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_add_event_cb(cache.overlay, covered, LV_EVENT_COVER_CHECK, NULL);
    lv_obj_add_event_cb(cache.overlay, destroyed, LV_EVENT_DELETE, NULL);
    show(cache.overlay, false);
    lv_display_add_event_cb(cache.display, presented, LV_EVENT_FLUSH_FINISH, NULL);
    lv_display_add_event_cb(cache.display, blit, LV_EVENT_FLUSH_START, NULL);
    lv_display_add_event_cb(cache.display, before_refresh, LV_EVENT_REFR_START, NULL);
}

bool race_pan_cache_show(int a, int b, int x)
{
    if (!cache.overlay || cache.bypass || team_boot_active() || (!cache.active && !x)) return false;
    tile_t *origin=obtain(a,b);
    bool use_display=!cache.active && cache.presented && cache.presented_page==a;
    if (!origin || ((origin->page!=a || use_display) && !capture(origin,a,use_display))) {
        live_pair(a,b,x); return true;
    }
    tile_t *next=NULL;
    if (b>=0) {
        next=obtain(b,a);
        /* A prewarmed still of the current source is good for the moving
         * transition. Aging never forces a full scene redraw on a finger move. */
        if (!next || (next->page!=b && !capture(next,b,false))) {
            live_pair(a,b,x); return true;
        }
    }
    if (!cache.active) {
        cache.previous[0].valid=cache.previous[1].valid=false;
        /* The pages and their opaque replacement occupy precisely the
         * same viewport. set_tiles invalidates it once after the swap. */
        lv_display_enable_invalidation(cache.display, false);
        for (int i=0;i<cache.count;i++) show(cache.pages[i],false);
        show(cache.overlay,true);
        lv_display_enable_invalidation(cache.display, true);
        cache.active=true;
    }
    cache.anchor=a; cache.neighbor=b; cache.offset=x;
    cache.moved=lv_tick_get();
    if (x) cache.preferred=x<0?1:-1;
    set_tiles(origin,next,x);
    lv_timer_ready(lv_display_get_refr_timer(cache.display));
    return true;
}

void race_pan_cache_end(void)
{
    if (cache.active) { show(cache.overlay,false); cache.presented=NULL; }
    cache.bypass=cache.active=false;
    cache.neighbor=-1;
}

bool race_pan_cache_active(void) { return cache.active; }

static bool pointer_is_down(void)
{
    for (lv_indev_t *i=lv_indev_get_next(NULL); i; i=lv_indev_get_next(i))
        if (lv_indev_get_display(i)==cache.display && lv_indev_get_type(i)==LV_INDEV_TYPE_POINTER &&
            lv_indev_get_state(i)==LV_INDEV_STATE_PRESSED) return true;
    return false;
}

/* Prewarm missing pages first. Prefer adjacent pages with fewer than three
 * surfaces. Refresh the oldest resident in spare idle ticks, one at a time. */
static void prewarm(int selected)
{
    int n=cache.count<cache.slots?cache.count:cache.slots;
    int targets[SLOTS] = {(selected+cache.preferred+cache.count)%cache.count, selected,
                          (selected-cache.preferred+cache.count)%cache.count};
    int page=-1;
    tile_t *tile=NULL;
    for (int i=0; i<n; i++) {
        tile_t *found=lookup(targets[i]);
        if (!found) { page=targets[i]; tile=NULL; break; }
        if (!tile || lv_tick_elaps(found->stamp)>lv_tick_elaps(tile->stamp)) {
            tile=found; page=targets[i];
        }
    }
    if (tile) {
        if (lv_tick_elaps(tile->stamp)<WARM_AFTER_MS || lv_tick_elaps(cache.warmed)<WARM_INTERVAL_MS) return;
    } else {
        /* Preserve warm targets, even if the oldest is one of our neighbors. */
        for (int i=0; i<cache.slots; i++) {
            bool keep=false;
            for (int j=0; j<n; j++) if (cache.tiles[i].page==targets[j]) keep=true;
            if (!keep) {tile=&cache.tiles[i]; break;}
        }
    }
    if (tile && page>=0) {
        cache.warmed=lv_tick_get();
        capture(tile,page,page==selected);
    }
}

void race_pan_cache_update(int selected, bool source_changed)
{
    if (!cache.overlay) return;
    if (source_changed) {
        cache.presented=NULL;
        for (int i=0;i<cache.slots;i++) cache.tiles[i].page=-1;
    }
    if (cache.active) {
        if (!source_changed && (lv_tick_elaps(cache.moved)<HOLD_MS ||
                                lv_tick_elaps(cache.refreshed)<HOLD_REFRESH_MS)) return;
        /* Refresh both visible images on a source change and while held in
         * place. Continuous motion only moves the opaque images. */
        int a=cache.anchor, b=cache.neighbor, x=cache.offset;
        tile_t *origin = obtain(a,b);
        if (!capture(origin,a,false)) { live_pair(a,b,x); return; }
        tile_t *next = b<0?NULL:obtain(b,a);
        if (b>=0 && !capture(next,b,false)) { live_pair(a,b,x); return; }
        set_tiles(origin,next,x);
        cache.refreshed=lv_tick_get();
        return;
    }
    if (!cache.bypass && !team_boot_active() && !race_drag_active() && !pointer_is_down())
        prewarm(selected);
}
#else
void race_pan_cache_init(lv_obj_t **pages,int count,int width,int height,void (*render_page)(int))
{ (void)pages; (void)count; (void)width; (void)height; (void)render_page; }
bool race_pan_cache_show(int a,int b,int x) { (void)a; (void)b; (void)x; return false; }
void race_pan_cache_end(void) {}
bool race_pan_cache_active(void) { return false; }
void race_pan_cache_update(int page,bool changed) { (void)page; (void)changed; }
#endif
