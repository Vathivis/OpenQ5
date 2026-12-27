#include "format_output.h"
#include "numeric_convert.h"
#include <stddef.h>

_Static_assert(offsetof(Q5Format, written) == 0x2c, "format output count");
_Static_assert(offsetof(Q5Format, flags) == 0x38, "format flags");

uint8_t *q5_string_first(const uint8_t *text, int ch) {
	while (*text && *text != (uint8_t)ch)
		++text;
	return *text == (uint8_t)ch ? (uint8_t *)text : 0;
}

// 0x2256e. The writer context is the address of the current output pointer.
void *q5_format_put(void *context, unsigned byte) {
	uint8_t **cursor = context;
	uint8_t *dest = *cursor;
	*cursor = dest + 1;
	*dest = (uint8_t)byte;
	return context;
}

// A writer can replace its context or return null to signal a failure.
int q5_format_send(Q5FormatWriter writer, Q5Format *field, const uint8_t *text, unsigned count) {
	while (count--) {
		field->context = writer(field->context, *text++);
		if (!field->context)
			return -1;
		++field->written;
	}
	return 0;
}

// 0x43c6c. Digits grow backwards from the end of the scratch buffer.
// The prefix was prepared separately and sets the lower bound.
void q5_format_integer(Q5Format *field, int conversion) {
	unsigned base = conversion == 'o' ? 8 : (conversion | 32) == 'x' ? 16 : 10;
	uint64_t number = field->value;
	if ((conversion == 'd' || conversion == 'i') && (number >> 63))
		number = 0u - number;
	uint8_t *limit = field->buffer + Q5_FMT_SIZE;
	uint8_t *p = limit;
	if (number || field->precision) {
		do {
			uint64_t digit;
			number = q5_uint64_divmod(number, base, &digit);
			*--p = digit < 10 ? '0' + digit : conversion - 'x' + 'a' + digit - 10;
		} while (number && field->body < p);
	}
	if (base == 8 && (field->flags & Q5_FMT_ALT) && (p == limit || *p != '0'))
		*--p = '0';
	field->body_size = limit - p;
	field->body = p;
	if (field->precision > field->body_size) {
		field->leading_zeros = field->precision - field->body_size;
		field->flags &= ~Q5_FMT_ZERO;
	} else if (field->precision < 0 && (field->flags & (Q5_FMT_ZERO | Q5_FMT_LEFT)) == Q5_FMT_ZERO) {
		int fill = (int32_t)((uint32_t)field->width - field->prefix_size - field->leading_zeros - field->body_size);
		if (fill > 0)
			field->leading_zeros = fill;
	}
}
