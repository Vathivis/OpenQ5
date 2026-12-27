#ifndef OPENQ5_DISPLAY_MENU_IO_H
#define OPENQ5_DISPLAY_MENU_IO_H

#include <stdint.h>

void q5_display_clear(void);
const uint8_t *q5_menu_title(void);
int q5_window_create(int x, int y, int width, int height, unsigned flags, uintptr_t callback, int extra);
int q5_button_create(int x, int y, int width, int height, int parent, unsigned flags, int extra, int id);
void q5_set_label(int handle, const uint8_t *text);
void q5_button_background(int handle, unsigned state, uint32_t color);
void q5_button_foreground(int handle, unsigned state, uint32_t color);
void q5_button_image(int handle, uintptr_t image, int option);
void q5_button_bitmap(int handle, unsigned state, uintptr_t bitmap, int x, int y);
void q5_window_delete(int handle);
int q5_gui_pump(void);
void q5_menu_back(void);
void q5_dialog_screen(unsigned type);
void q5_menu_34(void);
void q5_menu_33(void);
void q5_queue_home(uintptr_t queue);

#endif
