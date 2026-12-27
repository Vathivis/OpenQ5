#include "numeric_input.h"
#include "numeric_locale.h"
#include "numbers.h"

static unsigned sign_and_space(const char **cursor) {
	const char *p = *cursor;
	while (q5_is_space((uint8_t)*p))
		++p;
	unsigned negative = *p == '-';
	if (negative || *p == '+')
		++p;
	*cursor = p;
	return negative;
}

static void range_error(int *error) {
	*q5_error_location() = 34;
	if (error)
		*error = 1;
}

// 0x24ae8. A 0x prefix commits to hex even if no valid digit follows it.
uint32_t q5_parse_uint_checked(const char *text, const char **end, int base, int *error) {
	_Alignas(4) static const uint8_t digits[] = "0123456789abcdefghijklmnopqrstuvwxyz";
	if (error)
		*error = 0;
	const char *p = text;
	unsigned negative = sign_and_space(&p);
	if (base < 0 || base == 1 || base > 36) {
		if (end)
			*end = text;
		return 0;
	}
	if ((!base || base == 16) && *p == '0' && (p[1] | 32) == 'x') {
		base = 16;
		p += 2;
	} else if (!base) {
		base = *p == '0' ? 8 : 10;
	}
	const char *start = p;
	while (*p == '0')
		++p;

	// Continue through all valid digits after an overflow to preserve end.
	uint32_t value = 0;
	int overflow = 0;
	for (;;) {
		const uint8_t *match = q5_find_byte(digits, q5_to_lower((uint8_t)*p), base);
		if (!match)
			break;
		unsigned digit = match - digits;
		if (value > (UINT32_MAX - digit) / (unsigned)base)
			overflow = 1;
		value = value * (unsigned)base + digit;
		++p;
	}
	if (overflow) {
		range_error(error);
		value = UINT32_MAX;
	} else if (negative) {
		value = 0u - value;
	}
	if (end)
		*end = p == start ? text : p;
	return value;
}

uint32_t q5_parse_uint(const char *text, const char **end, int base) {
	return q5_parse_uint_checked(text, end, base, 0);
}

// 0x4d520. Stock consumes a sign here, then lets the unsigned reader
// process its own leading whitespace and optional sign.
int32_t q5_parse_int(const char *text, const char **end, int base, int *error) {
	const char *p = text, *local_end;
	if (!end)
		end = &local_end;
	unsigned negative = sign_and_space(&p);
	uint32_t value = q5_parse_uint_checked(p, end, base, error);
	if (*end == p)
		*end = text;
	uint32_t limit = negative ? 0x80000000u : INT32_MAX;
	if (value > limit || (*end == text && value)) {
		range_error(error);
		return negative ? INT32_MIN : INT32_MAX;
	}
	return (int32_t)(negative ? 0u - value : value);
}
