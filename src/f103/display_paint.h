#ifndef OPENQ5_DISPLAY_PAINT_H
#define OPENQ5_DISPLAY_PAINT_H

#include "display_windows.h"

typedef struct {
	int16_t handle;
	Q5Window *window;
	int16_t *area;
} Q5Paint;

uint8_t q5_paint_defaults(void);
void q5_draw_save(void *state);
void q5_draw_restore(const void *state);
uint8_t q5_gui_draw_mode(uint8_t mode);
int q5_text_mode(int mode);
uint8_t q5_pen_size(uint8_t size);
int q5_text_align(int alignment);
void q5_paint_children(Q5Window *parent);
void q5_paint_window(const Q5Paint *paint);
void q5_paint_pending(void);
void q5_desktop_event(Q5Message *message);

#endif
