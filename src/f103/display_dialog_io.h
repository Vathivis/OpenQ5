#ifndef OPENQ5_DISPLAY_DIALOG_IO_H
#define OPENQ5_DISPLAY_DIALOG_IO_H

#include <stdint.h>

void q5_menu_clear(void);
int q5_caption_create(int x, int y, int width, int height, int parent, unsigned flags, int align, int id, const uint8_t *text);
void q5_caption_background(int handle, uint32_t color);
void q5_caption_foreground(int handle, uint32_t color);
void q5_caption_align(int handle, int align);
void q5_caption_text(int handle, const uint8_t *text);
int q5_progress_create(int x, int y, int width, int height, int parent, unsigned flags, int extra, int id);
void q5_progress_color(int handle, unsigned state, uint32_t color);
void q5_progress_value(int handle, int value);
void q5_progress_text(int handle, const uint8_t *text);
void q5_caption_font(int handle, uintptr_t font);
void q5_button_align(int handle, int align);
int q5_format(uint8_t *output, const uint8_t *format, ...);

#endif
