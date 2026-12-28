#ifndef OPENQ5_DISPLAY_EFFECTS_H
#define OPENQ5_DISPLAY_EFFECTS_H

#include <stdint.h>

void q5_bevel_out_rect(const int16_t *rect);
void q5_bevel_in_rect(const int16_t *rect);
void q5_bevel_in(void);
void q5_bevel_bounds(int16_t *rect);
void q5_bevel_out(void);
void q5_border_out_rect(const int16_t *rect);
void q5_border_out(void);
void q5_border_in_rect(const int16_t *rect);
void q5_border_in(void);
void q5_border_bounds(int16_t *rect);
void q5_plain_in(void);
void q5_plain_out(void);
void q5_plain_in_rect(const int16_t *rect);
void q5_plain_out_rect(const int16_t *rect);
void q5_plain_bounds(int16_t *rect);

#endif
