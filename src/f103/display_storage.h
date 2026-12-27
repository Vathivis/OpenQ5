#ifndef OPENQ5_DISPLAY_STORAGE_H
#define OPENQ5_DISPLAY_STORAGE_H

#include <stdint.h>

int q5_gui_reserve(int count);
int q5_gui_allocate(int count);
int q5_gui_calloc(int count);
void q5_gui_free(int handle);
void q5_gui_release(int16_t *slot);
int q5_gui_text_changed(int handle, const uint8_t *text);
int q5_gui_text_length(const uint8_t *text);
int q5_copy_label(int16_t *slot, const uint8_t *text);
int q5_gui_bitmap(uintptr_t bitmap, int x, int y);

#endif
