#ifndef OPENQ5_SD_BROWSER_START_IO_H
#define OPENQ5_SD_BROWSER_START_IO_H

#include <stdint.h>

void q5_browser_page(void);
void q5_text_background(unsigned rgb);
void q5_display_clear(void);
void q5_text_foreground(unsigned rgb);
const uint8_t *q5_menu_title(void);
void q5_draw_text_at(const uint8_t *text, int x, int y);

#endif
