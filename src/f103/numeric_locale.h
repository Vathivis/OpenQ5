#ifndef OPENQ5_NUMERIC_LOCALE_H
#define OPENQ5_NUMERIC_LOCALE_H

#include <stdint.h>

enum { Q5_LOCALE_FIELDS = 0x200025e0, Q5_DEFAULT_POINT = 0x08007000 + 0x58c38 };

uintptr_t q5_runtime_address(uintptr_t address);
uintptr_t q5_locale_slot(unsigned index);
void q5_locale_init(void);
volatile uintptr_t *q5_locale_fields(void);
int q5_is_letter(int ch);
int q5_is_space(int ch);
int q5_to_lower(int ch);
const uint8_t *q5_find_byte(const void *start, int ch, unsigned length);

#endif
