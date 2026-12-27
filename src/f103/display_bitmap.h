#ifndef OPENQ5_DISPLAY_BITMAP_H
#define OPENQ5_DISPLAY_BITMAP_H

#include <stdint.h>

void q5_display_bitmap(int x, int y, int width, int height, unsigned depth, int stride, const uint8_t *data, unsigned skip, const uint16_t *palette, int row_bias);
void q5_draw_bitmap(int x, int y, int width, int height, int scale_x, int scale_y, unsigned depth, int stride, const uint8_t *data, const uint16_t *palette);

#endif
