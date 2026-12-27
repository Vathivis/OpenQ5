#include "format_float.h"
#include "format_digits.h"
#include "numeric_arithmetic.h"
#include "numeric_convert.h"
#include "numeric_scale.h"
#include "numbers.h"
#include "runtime.h"

// Discard trailing zeroes or propagate a carry through the last full digits.
// There is one reserved byte immediately before the first digit.
static int round_digits(uint8_t **start, int count, int keep, int *exponent, int hex) {
	uint8_t *digits = *start;
	if (keep > count)
		keep = count;
	if (keep < 0)
		return keep;
	int up = keep < count && digits[keep] >= (hex ? 8 : '5');
	int trim = hex ? (up ? 15 : 0) : (up ? '9' : '0');
	while (keep && digits[keep-1] == trim)
		--keep;
	if (up)
		++digits[keep-1];
	if (!keep) {
		--*start;
		*exponent += hex ? 4 : 1;
		keep = up;
	}
	return keep;
}

static int hex_digits(Q5Format *field, int conversion, double value, uint8_t **start, int *exponent) {
	int keep = field->precision < 0 ? 33 : (int16_t)((uint32_t)field->precision + 1);
	*exponent -= 4;
	uint8_t *digits = *start;
	digits[-1] = 0;
	int count = 0;
	while (count <= keep && !(q5_double_reverse_compare(value, 0) & Q5_FLAG_C)) {
		q5_double_scale(&value, 28);
		int32_t group = q5_double_to_int(value);
		if (count + 7 <= keep)
			value = q5_double_subtract(value, q5_int_to_double(group));
		for (int i = 6; i >= 0; --i) {
			digits[count+i] = group & 15;
			group >>= 4;
		}
		count += 7;
	}
	keep = round_digits(start, count, keep, exponent, 1);
	digits = *start;
	for (int i = 0; i < keep; ++i)
		digits[i] = digits[i] < 10 ? '0' + digits[i] : conversion + digits[i] - 10;
	if (field->precision < 0)
		field->precision = keep - 1;
	return keep;
}

// Apply powers in the original sequence. Rounding after each multiplication
// can change the last visible digit.
static double place_leading_group(double value, int power) {
	double factor = 10.0;
	double product = power > 0 ? value : 1.0;
	unsigned remaining = power > 0 ? power : -power;
	while (remaining) {
		if (remaining & 1)
			product = q5_double_multiply(product, factor);
		remaining >>= 1;
		factor = q5_double_multiply(factor, factor);
	}
	return power > 0 ? product : q5_double_divide(value, product);
}

static int decimal_digits(Q5Format *field, int kind, double value, uint8_t **start, int *exponent) {
	int power = *exponent * 30103 / 100000;
	value = place_leading_group(value, 7 - power);
	int needed = (int32_t)((uint32_t)field->precision + (kind == 'f' ? power + 10 : 6));
	if (needed > 19)
		needed = 19;
	uint8_t *digits = *start;
	digits[-1] = '0';
	int count = 0;
	while (count < needed) {
		uint32_t group = q5_double_to_uint(value);
		if (count + 8 < needed)
			value = q5_double_multiply(q5_double_subtract(value, q5_uint_to_double(group)), 1e8);
		for (int i = 7; i >= 0; --i) {
			digits[count+i] = '0' + group % 10;
			group /= 10;
		}
		count += 8;
	}
	while (count > 0 && *digits == '0') {
		++digits;
		--count;
		--power;
	}
	*start = digits;
	*exponent = power;
	int extra = kind == 'f' ? power + 1 : kind == 'e';
	int keep = (int16_t)((uint32_t)field->precision + extra);
	return round_digits(start, count, keep, exponent, 0);
}

// 0x43d74. The stock field retains the normalized fraction, including
// its sign. The calculation itself uses the magnitude.
void q5_format_float(Q5Format *field, int conversion) {
	int kind = conversion | 32;
	if (kind != 'a') {
		if (field->precision < 0)
			field->precision = 6;
		else if (!field->precision && kind == 'g')
			field->precision = 1;
	}
	double original = bits_double(field->value);
	double fraction = original;
	int16_t power;
	int status = q5_double_unpack(&power, &fraction);
	if (status > 0) {
		int lower = (unsigned)conversion - 'a' < 26;
		const char *token = status == Q5_NAN ? (lower ? "nan" : "NAN") : (lower ? "inf" : "INF");
		field->body_size = 3;
		q5_copy_bytes(field->body, token, 3);
		return;
	}
	field->value = double_bits(fraction);
	if (kind == 'a') {
		*field->body++ = '0';
		*field->body++ = conversion == 'a' ? 'x' : 'X';
		field->prefix_size += 2;
	}
	uint8_t buffer[36];
	uint8_t *digits = buffer + 1;
	int count = 0, exponent = power;
	if (status != Q5_ZERO) {
		double magnitude = kind == 'a' ? fraction : original;
		if (!(q5_double_compare(original, 0) & Q5_FLAG_C))
			magnitude = -magnitude;
		if (kind == 'a')
			count = hex_digits(field, conversion, magnitude, &digits, &exponent);
		else
			count = decimal_digits(field, kind, magnitude, &digits, &exponent);
	}
	q5_format_digits(field, conversion, digits, count, exponent);
}
