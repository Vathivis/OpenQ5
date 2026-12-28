#ifndef OPENQ5_DISPLAY_RGB565_H
#define OPENQ5_DISPLAY_RGB565_H

#include "display_menu.h"

unsigned q5_layer_format(unsigned layer);
int q5_layer_native(unsigned layer);
void q5_draw_rgb565(int x, int y, int width, int height, const uint8_t *pixels, uintptr_t palette, int scale_x, int scale_y);

#endif
