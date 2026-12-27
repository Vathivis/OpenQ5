#include "numeric_digits.h"
#include "numeric_locale.h"

static int match_lower(const char *p, const char *word) {
	while (*word) {
		if (((uint8_t)*p++ | 32) != *word++)
			return 0;
	}
	return 1;
}

// 0x42e74. Numbers defer the end pointer until the mantissa has been read.
int q5_double_prefix(const char **cursor, const char **end) {
	const char *p = *cursor;
	while (q5_is_space((uint8_t)*p))
		++p;
	int kind = *p == '-' ? Q5_NEGATIVE : 0;
	if (kind || *p == '+')
		++p;
	if ((*p | 32) == 'n') {
		if (!match_lower(p, "nan")) {
			kind = 0;
			p = *cursor;
		} else {
			kind = Q5_NAN_TOKEN; // A NaN consumes but discards the sign.
			p += 3;
			if (*p == '(') {
				const char *q = p + 1;
				while (q5_is_letter((uint8_t)*q) || (unsigned)*q - '0' < 10 || *q == '_')
					++q;
				if (*q == ')')
					p = q + 1;
			}
		}
	} else if ((*p | 32) == 'i') {
		if (!match_lower(p, "inf")) {
			kind = 0;
			p = *cursor;
		} else {
			kind |= Q5_INF_TOKEN;
			p += 3;
			if (match_lower(p, "inity"))
				p += 5;
		}
	} else {
		kind |= Q5_DECIMAL;
		if (p[0] == '0' && (p[1] | 32) == 'x') {
			unsigned ch = (uint8_t)p[2 + (p[2] == '.')];
			if ((ch | 32) - 'a' < 6 || ch - '0' < 10) {
				p += 2;
				kind = (kind & Q5_NEGATIVE) | Q5_HEX;
			}
		}
		*cursor = p;
		return kind;
	}
	if (end)
		*end = p;
	*cursor = p;
	return kind;
}

static int digit(unsigned ch, int hex) {
	if (!hex)
		return ch - '0' < 10 ? (int)ch - '0' : -1;
	_Alignas(4) static const uint8_t digits[] = "0123456789abcdefABCDEF";
	if (!q5_find_byte(digits, ch, 22))
		return -1;
	return ch <= '9' ? (int)ch - '0' : (int)(ch | 32) - 'a' + 10;
}

static const char *read_exponent(const char *p, int32_t *power) {
	const char *mark = p++;
	int negative = *p == '-';
	if (negative || *p == '+')
		++p;
	if ((unsigned)*p - '0' >= 10)
		return mark;
	unsigned value = 0;
	do {
		if (value < 100000000)
			value = value * 10 + (*p - '0');
		++p;
	} while ((unsigned)*p - '0' < 10);
	*power = (int32_t)((uint32_t)*power + (negative ? 0u - value : value));
	return p;
}

// One extra digit controls rounding. Pack from the left with a possibly
// short first group, then groups of nine decimal or seven hex digits.
static int chunks(const char *text, const char *p, const char **end, int32_t *parts, int capacity, int hex) {
	uint8_t digits[46];
	int width = hex ? 7 : 9;
	int limit = (capacity > 5 ? 5 : capacity) * width;
	int count = 0, any = 0;
	int32_t power = 0;
	parts[0] = parts[1] = 0;
	while (*p == '0') {
		any = 1;
		++p;
	}
	int value;
	while ((value = digit((uint8_t)*p, hex)) >= 0) {
		if (count <= limit)
			digits[count++] = value;
		else
			++power;
		++p;
		any = 1;
	}
	uintptr_t point = q5_locale_fields()[9];
	uint8_t separator = point == Q5_DEFAULT_POINT ? '.' : *(const uint8_t *)point;
	if ((uint8_t)*p == separator)
		++p;
	if (!count) {
		while (*p == '0') {
			--power;
			++p;
			any = 1;
		}
	}
	while ((value = digit((uint8_t)*p, hex)) >= 0) {
		if (count <= limit) {
			digits[count++] = value;
			--power;
		}
		++p;
		any = 1;
	}
	if (count > limit) {
		if (limit > 0 && digits[limit] >= (hex ? 8 : 5))
			++digits[limit-1];
		count = limit;
		++power;
	}
	while (count && !digits[count-1]) {
		++power;
		--count;
	}
	if (!count)
		digits[count++] = 0;
	parts[0] = hex ? power * 4 : power;
	int groups = 0;
	if (any) {
		int remaining = (count - 1) % width + 1;
		int32_t word = 0;
		for (int i = 0; i < count; ++i) {
			word = word * (hex ? 16 : 10) + digits[i];
			if (!--remaining) {
				parts[++groups] = word;
				word = 0;
				remaining = width;
			}
		}
		if ((*p | 32) == (hex ? 'p' : 'e'))
			p = read_exponent(p, parts);
	}
	if (end)
		*end = any ? p : text;
	return groups;
}

int q5_decimal_chunks(const char *text, const char *digits, const char **end, int32_t *parts, int capacity) {
	return chunks(text, digits, end, parts, capacity, 0);
}

int q5_hex_chunks(const char *text, const char *digits, const char **end, int32_t *parts, int capacity) {
	return chunks(text, digits, end, parts, capacity, 1);
}
