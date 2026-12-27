#ifndef OPENQ5_DISPLAY_PROPORTIONAL_H
#define OPENQ5_DISPLAY_PROPORTIONAL_H

#include <stdint.h>

void q5_proportional_glyph(unsigned code, void *invalid_buffer);
int q5_proportional_width(unsigned code);
void q5_proportional_info(uintptr_t font, uint16_t *info);
int q5_proportional_has(uintptr_t font, unsigned code);
void *q5_gui_memset(void *dest, int value, unsigned count);
unsigned q5_gui_background(void);
unsigned q5_gui_foreground(void);
unsigned q5_gui_background_pixel(void);
unsigned q5_gui_foreground_pixel(void);

#endif
