#include "numeric_locale.h"
#include "registers.h"

// In this application the runtime address hook returns the input unchanged.
uintptr_t q5_runtime_address(uintptr_t address) {
	return address;
}

uintptr_t q5_locale_slot(unsigned index) {
	return Q5_U32(q5_runtime_address(0x20002670) + index * 4);
}

// These tokens identify the default locale fields. Only the decimal point
// is needed by the number parsers. Slots 7 and 8 retain their prior values.
void q5_locale_init(void) {
	volatile uintptr_t *fields = (volatile uintptr_t *)q5_runtime_address(Q5_LOCALE_FIELDS);
	const uintptr_t empty = 0x08007000 + 0x58c34;
	for (unsigned i = 0; i < 7; ++i)
		fields[i] = empty;
	fields[9] = Q5_DEFAULT_POINT;
	for (unsigned i = 10; i < 14; ++i)
		fields[i] = empty;
	fields[14] = 0x08007000 + 0x58c3c;
	fields[15] = 0x08007000 + 0x58c44;
	fields[16] = empty;
	fields[17] = empty;
}

volatile uintptr_t *q5_locale_fields(void) {
	volatile uintptr_t *fields = (volatile uintptr_t *)q5_runtime_address(Q5_LOCALE_FIELDS);
	if (!fields[0])
		q5_locale_init();
	return fields;
}

// Each wrapper reads the character category slot then uses its own ASCII tail.
int q5_is_letter(int ch) {
	q5_locale_slot(1);
	return (unsigned)ch - 'a' < 26 || (unsigned)ch - 'A' < 26;
}

int q5_is_space(int ch) {
	q5_locale_slot(1);
	return (unsigned)ch - 9 < 5 || ch == ' ';
}

int q5_to_lower(int ch) {
	q5_locale_slot(1);
	return (unsigned)ch - 'A' < 26 ? ch + ('a' - 'A') : ch;
}

// 0x42e10. Preserve the stock read widths and the lookahead on padded
// tables. A byte read at the end of the range cannot satisfy the search.
const uint8_t *q5_find_byte(const void *start, int ch, unsigned length) {
	uintptr_t address = (uintptr_t)start;
	uint8_t target = (uint8_t)ch;
	while (address & 3) {
		if (!length)
			return 0;
		if (Q5_U8(address) == target)
			return (const uint8_t *)address;
		++address;
		--length;
	}
	if (length >= 8) {
		uint32_t repeated = target * 0x01010101u;
		for (;;) {
			uint32_t x = Q5_U32(address) ^ repeated;
			if (length < 8 || ((x - 0x01010101u) & ~x & 0x80808080u))
				break;
			address += 4;
			length -= 4;
		}
	}
	for (;;) {
		uint8_t value = Q5_U8(address);
		if (!length)
			return 0;
		if (value == target)
			return (const uint8_t *)address;
		++address;
		--length;
	}
}
