#ifndef OPENQ5_DISPLAY_ASSETS_H
#define OPENQ5_DISPLAY_ASSETS_H

#include <stdint.h>

int q5_compare_asset_name(const uint8_t *a, const uint8_t *b);
void q5_load_image(const uint8_t *name, void *dest);
void q5_screen_read(uintptr_t source, void *dest, unsigned count);
void q5_screen_image(void);
const uint16_t *q5_image_palette(uintptr_t palette);
void q5_gui_image(uintptr_t image, int x, int y);

#endif
