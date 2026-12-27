#include "numeric_decimal.h"
#include "numeric_arithmetic.h"
#include "numeric_digits.h"
#include "numeric_input.h"
#include "numeric_scale.h"
#include "numbers.h"

// 0x43160. Keep the binary exponent separate during the multiplication.
int q5_double_scaled_product(double *value, double factor) {
	int16_t power;
	q5_double_unpack(&power, value);
	*value = q5_double_multiply(*value, factor);
	return q5_double_scale(value, power);
}

// 0x431b2. The low eight bits select powers to combine in ascending order.
// Larger powers are applied in steps of 256 with a separate binary exponent.
double q5_double_decimal(double value, int exponent, int *error) {
	static const double powers[] = {1e1, 1e2, 1e4, 1e8, 1e16, 1e32, 1e64, 1e128};
	if (!exponent || q5_double_equal(0, value))
		return value;
	int divide = exponent < 0;
	unsigned left = divide ? 0u - (unsigned)exponent : (unsigned)exponent;
	double factor = 1;
	for (unsigned i = 0; i < 8 && left; ++i, left >>= 1) {
		if (left & 1)
			factor = q5_double_multiply(factor, powers[i]);
	}
	int status;
	if (divide) {
		int16_t power;
		q5_double_unpack(&power, &value);
		value = q5_double_divide(value, factor);
		status = q5_double_scale(&value, power);
	} else {
		status = q5_double_scaled_product(&value, factor);
	}
	while (left && status < 0) {
		status = q5_double_scaled_product(&value, divide ? 1e-256 : 1e256);
		--left;
	}
	if (status == Q5_ZERO || status == Q5_INFINITY) {
		*q5_error_location() = 34;
		if (error)
			*error |= 1;
	}
	return value;
}

double q5_parse_double_checked(const char *text, const char **end, int exponent, int *error) {
	const char *digits = text;
	int token = q5_double_prefix(&digits, end);
	int kind = token & ~Q5_NEGATIVE;
	if (error)
		*error = 0;
	double value = 0;
	if (kind == Q5_DECIMAL || kind == Q5_HEX) {
		int32_t parts[3];
		int groups = kind == Q5_HEX ? q5_hex_chunks(text, digits, end, parts, 2)
			: q5_decimal_chunks(text, digits, end, parts, 2);
		if (groups) {
			value = q5_int_to_double(parts[1]);
			if (groups == 2) {
				double first = q5_double_multiply(value, kind == Q5_HEX ? 0x1p28 : 1e9);
				value = q5_double_add(q5_int_to_double(parts[2]), first);
			}
		}
		if (kind == Q5_HEX)
			q5_double_scale(&value, parts[0]);
		else
			exponent = (int32_t)((uint32_t)exponent + (uint32_t)parts[0]);
		value = q5_double_decimal(value, exponent, error);
	} else if (kind == Q5_INF_TOKEN) {
		value = bits_double(Q5_D_INFINITY);
	} else if (kind == Q5_NAN_TOKEN) {
		value = bits_double(INT64_MAX);
	}
	return token & Q5_NEGATIVE ? bits_double(double_bits(value) ^ Q5_D_SIGN) : value;
}

double q5_parse_double(const char *text, const char **end, int exponent) {
	return q5_parse_double_checked(text, end, exponent, 0);
}
