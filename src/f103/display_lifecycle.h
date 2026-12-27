#ifndef OPENQ5_DISPLAY_LIFECYCLE_H
#define OPENQ5_DISPLAY_LIFECYCLE_H

#include "display_windows.h"

enum {
	Q5_GUI = 0x2000cbe4, Q5_WINDOWS = Q5_GUI + 28, Q5_PENDING = Q5_GUI + 30,
	Q5_WINDOW_HEAD = Q5_GUI + 32, Q5_DESKTOP = Q5_GUI + 34, Q5_DEFAULT_FLAGS = Q5_GUI + 36,
	Q5_CAPTURE = Q5_GUI + 38, Q5_FOCUS = Q5_GUI + 40, Q5_WATCHES = Q5_GUI + 48,
	Q5_TRANSPARENT = Q5_GUI + 60
};

void q5_window_mark(int handle, const int16_t *area);
void q5_window_mark_all(const int16_t *area);
int q5_window_previous_sibling(int handle);
void q5_window_to_back(int handle);
void q5_window_notify(int handle, unsigned action);
int q5_window_new(int x, int y, int width, int height, int parent, unsigned flags, uintptr_t callback, int extra);
int q5_window_create(int x, int y, int width, int height, unsigned flags, uintptr_t callback, int extra);
void q5_window_delete(int handle);
void q5_window_default(Q5Message *message);
void q5_window_link_child(int handle, int parent);
void q5_window_unlink_child(int handle);

#endif
