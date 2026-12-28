#ifndef OPENQ5_DISPLAY_BITMAP_RECORD_H
#define OPENQ5_DISPLAY_BITMAP_RECORD_H

#include <stdint.h>

void q5_bitmap_paint(int handle, int x, int y);
void q5_bitmap_draw(uintptr_t object, int x, int y);
unsigned q5_bitmap_width(uintptr_t object);
unsigned q5_bitmap_height(uintptr_t object);

#endif
