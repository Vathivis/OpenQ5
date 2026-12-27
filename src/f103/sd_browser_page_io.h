#ifndef OPENQ5_SD_BROWSER_PAGE_IO_H
#define OPENQ5_SD_BROWSER_PAGE_IO_H

#include <stdint.h>

void q5_text_encoding_default(void);
void q5_text_encoding_file(void);
void q5_clear_area(int x0, int y0, int x1, int y1);
int q5_window_valid(int handle);
void q5_window_delete(int handle);
int q5_window_create(int x, int y, int width, int height, unsigned flags, uintptr_t callback, int extra);
int q5_button_create(int x, int y, int width, int height, int parent, unsigned flags, int extra, int id);
void q5_set_label(int handle, const uint8_t *text);
void q5_button_image(int handle, uintptr_t image, int option);
void q5_button_bitmap(int handle, unsigned state, uintptr_t bitmap, int x, int y);
void q5_button_font(int handle, uintptr_t font);
void q5_button_default_foreground(uint32_t color, unsigned state);
void q5_button_default_background(uint32_t color, unsigned state);
int q5_gui_pump(void);
void q5_ui_set_code(unsigned value);
void q5_menu_back(void);
uintptr_t q5_font_select(uintptr_t font);
void q5_display_file_name(const uint8_t *path, int width, int split, uint8_t *out);

#endif
