#ifndef OPENQ5_DISPLAY_CURSOR_H
#define OPENQ5_DISPLAY_CURSOR_H

#include <stdint.h>

unsigned q5_image_pixel(uintptr_t image, unsigned x, unsigned y);
void q5_cursor_move(int x, int y);

#endif
