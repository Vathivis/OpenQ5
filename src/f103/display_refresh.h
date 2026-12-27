#ifndef OPENQ5_DISPLAY_REFRESH_H
#define OPENQ5_DISPLAY_REFRESH_H

#include <stdint.h>

void q5_refresh_screen(void);
void q5_print_activity(void);
void q5_text_at_clear(const uint8_t *text, int x, int y);
void q5_text_clear_tail(void);

#endif
