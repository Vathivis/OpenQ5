#ifndef OPENQ5_DISPLAY_WIDGETS_H
#define OPENQ5_DISPLAY_WIDGETS_H

#include <stdint.h>

int q5_button_create(int x, int y, int width, int height, int parent, unsigned flags, int extra, int id);
void q5_set_label(int handle, const uint8_t *text);
void q5_button_font(int handle, uintptr_t font);
void q5_button_background(int handle, unsigned state, uint32_t color);
void q5_button_foreground(int handle, unsigned state, uint32_t color);
void q5_button_image(int handle, uintptr_t image, int option);
void q5_button_bitmap(int handle, unsigned state, uintptr_t bitmap, int x, int y);
void q5_button_set_bitmap(int handle, unsigned state, int image);
void q5_button_align(int handle, int align);
int q5_caption_create(int x, int y, int width, int height, int parent, unsigned flags, int align, int id, const uint8_t *text);
void q5_caption_background(int handle, uint32_t color);
void q5_caption_foreground(int handle, uint32_t color);
void q5_caption_align(int handle, int align);
void q5_caption_text(int handle, const uint8_t *text);
void q5_caption_font(int handle, uintptr_t font);
int q5_progress_create(int x, int y, int width, int height, int parent, unsigned flags, int extra, int id);
void q5_progress_font(int handle, uintptr_t font);
void q5_progress_color(int handle, unsigned state, uint32_t color);
void q5_progress_text_color(int handle, unsigned state, uint32_t color);
void q5_widget_effect(int handle, uintptr_t effect);
unsigned q5_gui_digits(int value);
void q5_gui_decimal(int value, unsigned width, unsigned fraction, uint8_t **out);
void q5_gui_integer(int value, uint8_t **out);
int q5_gui_text_width(const uint8_t *text);
int q5_font_height(void);
int q5_gui_text_height(void);
void q5_progress_value(int handle, int value);
void q5_progress_text(int handle, const uint8_t *text);

#endif
