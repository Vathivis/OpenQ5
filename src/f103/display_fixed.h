#ifndef OPENQ5_DISPLAY_FIXED_H
#define OPENQ5_DISPLAY_FIXED_H

#include <stdint.h>

void q5_fixed_glyph(unsigned code);
int q5_fixed_width(unsigned code);
void q5_fixed_info(uintptr_t font, uint16_t *info);
int q5_fixed_has(uintptr_t font, unsigned code);

#endif
