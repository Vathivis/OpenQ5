#ifndef OPENQ5_DISPLAY_GEOMETRY_H
#define OPENQ5_DISPLAY_GEOMETRY_H

#include "display_windows.h"

void q5_window_arrange(Q5Window *parent, int left, int top, int right, int bottom);
void q5_window_shift_siblings(int handle, int dx, int dy);
void q5_window_move(int handle, int dx, int dy);
void q5_window_resize(int handle, int dw, int dh);

#endif
