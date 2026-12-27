#include "format_digits.h"
#include "numeric_convert.h"
#include "numeric_locale.h"
#include "runtime.h"

static void fixed_digits(Q5Format *field, const uint8_t *digits, int count, int places, int precision, uint8_t point) {
	uint8_t *body = field->body;
	int show_point = precision > 0 || (field->flags & Q5_FMT_ALT);
	if (places < 1) {
		body[field->body_size++] = '0';
		if (show_point)
			body[field->body_size++] = point;
		if (precision + places < 0)
			places = (int16_t)-precision;
		field->middle_zeros = -places;
		precision += places;
		if (precision < count)
			count = precision;
		field->suffix_size = count;
		q5_copy_bytes(body + field->body_size, digits, count);
		field->trailing_zeros = precision - count;
	} else if (count < places) {
		q5_copy_bytes(body + field->body_size, digits, count);
		field->body_size += count;
		field->middle_zeros = places - count;
		if (show_point) {
			body[field->body_size] = point;
			++field->suffix_size;
		}
		field->trailing_zeros = precision;
	} else {
		q5_copy_bytes(body + field->body_size, digits, places);
		field->body_size += places;
		if (show_point)
			body[field->body_size++] = point;
		count -= places;
		if (precision < count)
			count = precision;
		q5_copy_bytes(body + field->body_size, digits + places, count);
		field->body_size += count;
		field->middle_zeros = precision - count;
	}
}

static void exponent_digits(Q5Format *field, int letter, int exponent) {
	uint8_t *suffix = field->body + field->body_size;
	uint8_t *p = suffix;
	*p++ = letter;
	*p++ = exponent < 0 ? '-' : '+';
	if (exponent < 0)
		exponent = -exponent;
	uint8_t reverse[5];
	int n = 0;
	while ((int16_t)exponent > 0) {
		int32_t result[2];
		q5_int_divmod(result, exponent, 10);
		reverse[n++] = result[1];
		exponent = result[0];
	}
	if (n < 2 && (letter | 32) == 'e')
		*p++ = '0';
	if (!n)
		*p++ = '0';
	while (n)
		*p++ = '0' + reverse[--n];
	field->suffix_size = p - suffix;
}

// 0x44160. The formatter can send runs of zeros without expanding them
// into the 60-byte digit buffer. The exponent is a signed halfword on stack.
void q5_format_digits(Q5Format *field, int conversion, const uint8_t *digits, int count, int exponent) {
	uintptr_t token = q5_locale_fields()[9];
	uint8_t point = token == Q5_DEFAULT_POINT ? '.' : *(const uint8_t *)token;
	int precision = field->precision;
	int alternate = field->flags & Q5_FMT_ALT;
	int kind = conversion | 32;
	exponent = (int16_t)exponent;
	if (count < 1) {
		count = 1;
		digits = (const uint8_t *)"0";
	}
	if (kind == 'f' || (kind == 'g' && exponent >= -4 && exponent < precision)) {
		int places = (int16_t)(exponent + 1);
		if (kind == 'g') {
			if (!alternate && count < precision)
				precision = count;
			precision -= places;
			if (precision < 0)
				precision = 0;
		}
		fixed_digits(field, digits, count, places, precision, point);
	} else {
		if (kind == 'g') {
			if (!alternate && count < precision)
				precision = count;
			precision = precision > 0 ? precision - 1 : 0;
			conversion = conversion == 'g' ? 'e' : 'E';
		} else if (kind == 'a') {
			conversion = conversion == 'a' ? 'p' : 'P';
		}
		field->body[field->body_size++] = *digits++;
		if (precision > 0 || alternate)
			field->body[field->body_size++] = point;
		if (precision > 0) {
			--count;
			if (count > precision)
				count = precision;
			q5_copy_bytes(field->body + field->body_size, digits, count);
			field->body_size += count;
			field->middle_zeros = precision - count;
		}
		exponent_digits(field, conversion, exponent);
	}
	if ((field->flags & (Q5_FMT_ZERO | Q5_FMT_LEFT)) == Q5_FMT_ZERO) {
		int total = field->prefix_size + field->body_size + field->middle_zeros +
			field->suffix_size + field->trailing_zeros;
		if (total < field->width)
			field->leading_zeros = field->width - total;
	}
}
