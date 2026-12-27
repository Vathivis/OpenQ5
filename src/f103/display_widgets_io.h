#ifndef OPENQ5_DISPLAY_WIDGETS_IO_H
#define OPENQ5_DISPLAY_WIDGETS_IO_H

#include <stdint.h>

int q5_window_new(int x, int y, int width, int height, int parent, unsigned flags, uintptr_t callback, int extra);

#endif
