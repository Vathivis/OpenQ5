#ifndef OPENQ5_DISPLAY_DRAW_H
#define OPENQ5_DISPLAY_DRAW_H

#include <stdint.h>

enum {
	Q5_DRAW = 0x2000cb14, Q5_INK = Q5_DRAW + 2, Q5_CLIP = Q5_DRAW + 4,
	Q5_DRAW_MODE = Q5_DRAW + 12
};

void q5_display_put(int x, int y, unsigned color);
unsigned q5_display_get(int x, int y);
void q5_display_invert(int x, int y);
void q5_display_hline(int x, int y, int end);
void q5_display_vline(int x, int y, int end);
void q5_display_fill(int x, int y, int right, int bottom);
void q5_draw_pixel(int x, int y);
void q5_draw_hline(int x, int y, int end);
void q5_draw_vline(int x, int y, int end);
void q5_draw_fill(int x, int y, int right, int bottom);
void q5_display_bounds(int16_t *bounds);
void q5_draw_reset_clip(void);
uint8_t q5_draw_mode(uint8_t mode);
unsigned q5_color_pack(unsigned rgb);
unsigned q5_color_mask(void);
unsigned q5_color_expand(unsigned pixel);
unsigned q5_display_pack(unsigned rgb);
unsigned q5_display_expand(unsigned pixel);
unsigned q5_display_mask(void);
unsigned q5_draw_pack(unsigned rgb);
unsigned q5_draw_expand(unsigned pixel);
void q5_draw_background(unsigned rgb);
void q5_draw_foreground(unsigned rgb);

#endif
