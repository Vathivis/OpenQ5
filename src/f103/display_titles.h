#ifndef OPENQ5_DISPLAY_TITLES_H
#define OPENQ5_DISPLAY_TITLES_H

#include <stdint.h>

void q5_language_labels(void);
void q5_display_file_name(const uint8_t *path, int width, int split, uint8_t *out);
const uint8_t *q5_menu_segment(int position);
const uint8_t *q5_menu_title(void);
void q5_menu_defaults(void);
void q5_button_default_font(uintptr_t font);
void q5_button_default_foreground(uint32_t color, unsigned state);
void q5_button_default_background(uint32_t color, unsigned state);
uintptr_t q5_widget_default_effect(uintptr_t effect);
void q5_widget_init(uintptr_t object, int id, unsigned flags);

#endif
