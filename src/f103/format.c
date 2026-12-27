#include "format.h"
#include "format_float.h"
#include "numeric_locale.h"
#include "report.h"
#include <stdarg.h>

// Cortex-M3 variadic arguments occupy words. Eight-byte values begin at
// the next eight-byte boundary, even when a width argument precedes them.
static uint32_t next_word(const uint8_t **args) {
	uint32_t word;
	__builtin_memcpy(&word, *args, sizeof(word));
	*args += sizeof(word);
	return word;
}

static uint64_t next_pair(const uint8_t **args) {
	uint64_t word;
	const uint8_t *p = (const uint8_t *)(((uintptr_t)*args + 7) & ~(uintptr_t)7);
	__builtin_memcpy(&word, p, sizeof(word));
	*args = p + sizeof(word);
	return word;
}

static int read_number(const uint8_t **format) {
	uint32_t value = 0;
	while ((unsigned)**format - '0' < 10) {
		if (value != INT32_MAX)
			value = value * 10 + (**format - '0');
		++*format;
	}
	return (int32_t)value;
}

static const uint8_t *options(Q5Format *field, const uint8_t *p, const uint8_t **args) {
	unsigned flags = 0;
	for (;;) {
		if (*p == ' ')
			flags |= Q5_FMT_SPACE;
		else if (*p == '+')
			flags |= Q5_FMT_PLUS;
		else if (*p == '-')
			flags |= Q5_FMT_LEFT;
		else if (*p == '#')
			flags |= Q5_FMT_ALT;
		else if (*p == '0')
			flags |= Q5_FMT_ZERO;
		else
			break;
		++p;
	}
	if (*p == '*') {
		++p;
		field->width = (int32_t)next_word(args);
		if (field->width < 0) {
			flags |= Q5_FMT_LEFT;
			field->width = (int32_t)(0u - (unsigned)field->width);
		}
	} else {
		field->width = read_number(&p);
	}
	field->precision = -1;
	if (*p == '.') {
		++p;
		if (*p == '*') {
			++p;
			field->precision = (int32_t)next_word(args);
		} else {
			field->precision = read_number(&p);
		}
	}
	field->flags = flags;
	field->length = q5_string_first((const uint8_t *)"hljztL", *p) ? *p++ : 0;
	if (field->length == 'h' && *p == 'h') {
		field->length = 'b';
		++p;
	} else if (field->length == 'l' && *p == 'l') {
		field->length = 'q';
		++p;
	}
	return p;
}

static void sign_prefix(Q5Format *field) {
	if (field->value >> 63)
		field->buffer[field->prefix_size++] = '-';
	else if (field->flags & Q5_FMT_PLUS)
		field->buffer[field->prefix_size++] = '+';
	else if (field->flags & Q5_FMT_SPACE)
		field->buffer[field->prefix_size++] = ' ';
}

static uint64_t integer(const uint8_t **args, unsigned length, int signed_input) {
	if (length == 'q' || length == 'j')
		return next_pair(args);
	uint32_t value = next_word(args);
	if (!signed_input || length == 'z') {
		if (length == 'b')
			return (uint8_t)value;
		if (length == 'h')
			return (uint16_t)value;
		return value;
	}
	if (length == 'b')
		return (int8_t)value;
	if (length == 'h')
		return (int16_t)value;
	return (int32_t)value;
}

static void store_count(Q5Format *field, uintptr_t address) {
	uint64_t value = (int32_t)field->written;
	switch (field->length) {
	case 'b': *(uint8_t *)address = value; break;
	case 'h': *(uint16_t *)address = value; break;
	case 'q': case 'j':
		__builtin_memcpy((void *)address, &value, sizeof(value));
		break;
	default: *(uint32_t *)address = value; break;
	}
}

static void prepare(Q5Format *field, unsigned code, const uint8_t **args) {
	int signed_input = code == 'd' || code == 'i';
	switch (code) {
	case '%':
		field->buffer[field->prefix_size++] = '%';
		break;
	case 'c':
		field->buffer[field->prefix_size++] = (uint8_t)next_word(args);
		break;
	case 's':
		field->body = (uint8_t *)next_word(args);
		if (field->precision < 0) {
			field->body_size = q5_string_length((const char *)field->body);
		} else {
			const uint8_t *end = q5_find_byte(field->body, 0, field->precision);
			field->body_size = end ? end - field->body : field->precision;
		}
		break;
	case 'n':
		store_count(field, next_word(args));
		break;
	case 'A': case 'a': case 'F': case 'f': case 'E': case 'e': case 'G': case 'g':
		field->value = next_pair(args);
		sign_prefix(field);
		field->body = field->buffer + field->prefix_size;
		q5_format_float(field, code);
		break;
	case 'p':
		field->value = next_word(args);
		q5_format_integer(field, 'x');
		break;
	case 'd': case 'i': case 'u': case 'o': case 'x': case 'X':
		field->value = integer(args, field->length, signed_input);
		if (signed_input) {
			sign_prefix(field);
		} else if ((field->flags & Q5_FMT_ALT) && field->value && (code | 32) == 'x') {
			field->buffer[field->prefix_size++] = '0';
			field->buffer[field->prefix_size++] = code;
		}
		field->body = field->buffer + field->prefix_size;
		q5_format_integer(field, code);
		break;
	default:
		field->buffer[field->prefix_size++] = '%';
		if (code)
			field->buffer[field->prefix_size++] = code;
		break;
	}
}

static int repeat(Q5FormatWriter writer, Q5Format *field, uint8_t byte, int count) {
	for (int i = 0; i < count; ++i) {
		if (q5_format_send(writer, field, &byte, 1))
			return -1;
	}
	return 0;
}

static int emit(Q5FormatWriter writer, Q5Format *field) {
	int padding = (int32_t)((uint32_t)field->width - field->prefix_size - field->leading_zeros -
		field->body_size - field->middle_zeros - field->suffix_size - field->trailing_zeros);
	int left = field->flags & Q5_FMT_LEFT;
	if ((!left && repeat(writer, field, ' ', padding)) ||
			q5_format_send(writer, field, field->buffer, field->prefix_size) ||
			repeat(writer, field, '0', field->leading_zeros) ||
			q5_format_send(writer, field, field->body, field->body_size) ||
			repeat(writer, field, '0', field->middle_zeros) ||
			(field->suffix_size && q5_format_send(writer, field, field->body + field->body_size, field->suffix_size)) ||
			repeat(writer, field, '0', field->trailing_zeros) ||
			(left && repeat(writer, field, ' ', padding)))
		return -1;
	return 0;
}

int q5_format_fields(Q5FormatWriter writer, void *context, const uint8_t *format, const uint8_t **arguments) {
	Q5Format field;
	uint8_t buffer[Q5_FMT_SIZE];
	field.context = context;
	field.written = 0;
	while (*format) {
		if (*format != '%') {
			if (q5_format_send(writer, &field, format++, 1))
				return -1;
			continue;
		}
		field.prefix_size = field.body_size = field.suffix_size = 0;
		field.leading_zeros = field.middle_zeros = field.trailing_zeros = 0;
		format = options(&field, format + 1, arguments);
		field.buffer = field.body = buffer;
		prepare(&field, *format++, arguments);
		if (emit(writer, &field))
			return -1;
	}
	return (int)field.written;
}

int q5_format(uint8_t *output, const uint8_t *format, ...) {
	va_list args;
	va_start(args, format);
	_Static_assert(sizeof(args) == sizeof(void *), "ARM variadic argument cursor");
	const uint8_t *arguments;
	__builtin_memcpy(&arguments, &args, sizeof(arguments));
	uint8_t *cursor = output;
	int result = q5_format_fields(q5_format_put, &cursor, format, &arguments);
	va_end(args);
	*cursor = 0;
	return result < 0 ? result : (int)(cursor - output);
}
