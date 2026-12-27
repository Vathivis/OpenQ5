#ifndef OPENQ5_DISPLAY_TEXT_H
#define OPENQ5_DISPLAY_TEXT_H

#include <stdint.h>

int q5_text_position(int x, int y);
void q5_text_character(unsigned code);
int q5_text_baseline(void);
int q5_text_spacing(void);
int q5_character_width(unsigned code);
int q5_line_length(const uint8_t *text, int limit);
int q5_line_width(const uint8_t *text, int count);
void q5_draw_line_text(const uint8_t *text, int count, const int16_t *bounds);
unsigned q5_next_character(const uint8_t **cursor);
unsigned q5_text_bytes(const uint8_t *text, unsigned count);
int q5_rect_overlaps(const int16_t *a, const int16_t *b);
void q5_draw_text(const uint8_t *text);
void q5_text_background(unsigned rgb);
void q5_text_foreground(unsigned rgb);
void q5_draw_text_at(const uint8_t *text, int x, int y);

#endif
