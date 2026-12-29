// Separate OpenQ5 identifier encoder. This is not a stock firmware entry.
// Only versions 1 and 2, level L, mask 0 are needed for a 20-byte status field.
#include "panel_identifier.h"

enum { NUMERIC, ALPHANUMERIC, BYTE, KANJI };
enum { DATA_MAX = 34, PARITY_MAX = 10, WORDS_MAX = DATA_MAX + PARITY_MAX };
_Static_assert(sizeof(OpenQ5Identifier) == 80, "Packed panel identifier");

// Reuse the group-zero decisions from display_qr_data.c. All counters and
// intermediate bytes belong to this call. No global memory is addressed.
// The optimizer uses byte counts even for two-byte characters. The writer
// divides the length by two only when it emits a Kanji segment.
typedef struct {
	uint8_t mode, length;
} Segment;

static int alphanumeric(uint8_t c) {
	if (c >= '0' && c <= '9')
		return c - '0';
	if (c >= 'A' && c <= 'Z')
		return c - 'A' + 10;
	switch (c) {
	case ' ': return 36;
	case '$': return 37;
	case '%': return 38;
	case '*': return 39;
	case '+': return 40;
	case '-': return 41;
	case '.': return 42;
	case '/': return 43;
	case ':': return 44;
	default: return -1;
	}
}

static int classify(const uint8_t *s, int length) {
	int a = s[0];
	if (length >= 2 && ((a >= 0x81 && a <= 0x9f) || (a >= 0xe0 && a <= 0xeb))) {
		int b = s[1];
		if (b >= 0x40 && (a != 0x9f || b < 0xfd) && (a != 0xeb || b < 0xc0))
			return KANJI;
	}
	int code = alphanumeric(a);
	return code < 0 ? BYTE : code < 10 ? NUMERIC : ALPHANUMERIC;
}

static int count_bits(int mode) {
	return mode == NUMERIC ? 10 : mode == ALPHANUMERIC ? 9 : 8;
}

static int bits(int mode, int length) {
	int header = 4 + count_bits(mode);
	switch (mode) {
	case NUMERIC: return header + length / 3 * 10 + (length % 3 ? 3 * (length % 3) + 1 : 0);
	case ALPHANUMERIC: return header + length / 2 * 11 + length % 2 * 6;
	case BYTE: return header + length * 8;
	default: return header + length * 13;
	}
}

static void join(Segment *segment, int *count, int index, int mode) {
	segment[index].mode = mode;
	segment[index].length += segment[index + 1].length;
	--*count;
	for (int i = index + 1; i < *count; ++i)
		segment[i] = segment[i + 1];
}

static void combine_text(Segment *s, int *count) {
	int i = 0;
	while (i + 1 < *count) {
		Segment a = s[i], b = s[i + 1];
		if (a.mode + b.mode != 1) {
			++i;
			continue;
		}
		int first = bits(a.mode, a.length);
		int second = bits(b.mode, b.length);
		int merged = bits(ALPHANUMERIC, a.length + b.length);
		if (merged >= first + second) {
			++i;
			continue;
		}

		// Prefer a neighboring byte segment if it costs no more than
		// combining these two runs. Keep the existing run on a tie.
		int left = 0, right = 0;
		if (i && s[i - 1].mode == BYTE) {
			int n = s[i - 1].length;
			int cost = bits(BYTE, n + a.length) + second;
			if (cost <= bits(BYTE, n) + merged)
				left = cost;
		}
		if (i + 2 < *count && s[i + 2].mode == BYTE) {
			int n = s[i + 2].length;
			int cost = first + bits(BYTE, b.length + n);
			if (cost <= merged + bits(BYTE, n))
				right = cost;
		}
		if (left && (!right || left < right)) {
			join(s, count, i - 1, BYTE);
		} else if (right) {
			join(s, count, i + 1, BYTE);
		} else {
			if (i + 2 < *count && s[i + 2].mode == ALPHANUMERIC)
				join(s, count, i + 1, ALPHANUMERIC);
			join(s, count, i, ALPHANUMERIC);
			if (i && s[i - 1].mode == ALPHANUMERIC)
				join(s, count, i - 1, ALPHANUMERIC);
		}
	}
}

static void combine_bytes(Segment *s, int *count) {
	int i = 0, header = bits(BYTE, 0);
	while (i + 1 < *count) {
		Segment a = s[i], b = s[i + 1];
		int previous = i && s[i - 1].mode == BYTE;
		int next = i + 2 < *count && s[i + 2].mode == BYTE;
		int separate = bits(a.mode, a.length) + bits(b.mode, b.length);
		int merged = bits(BYTE, a.length + b.length) - header * (previous + next);
		if (merged >= separate) {
			++i;
			continue;
		}
		if (previous)
			join(s, count, --i, BYTE);
		if (next)
			join(s, count, i + 1, BYTE);
		join(s, count, i, BYTE);
		if (i)
			--i;
	}
}

static int append(uint8_t *block, int at, unsigned value, int width) {
	if (at < 0 || at + width > 8 * DATA_MAX)
		return -1;
	for (int i = width - 1; i >= 0; --i, ++at)
		if (value & (1u << i))
			block[at / 8] |= 0x80u >> (at % 8);
	return at;
}

static int encode(uint8_t *block, int at, const uint8_t *s, Segment part) {
	int mode = part.mode, length = part.length;
	at = append(block, at, 1u << mode, 4);
	at = append(block, at, mode == KANJI ? length / 2 : length, count_bits(mode));
	while (length && at >= 0) {
		if (mode == NUMERIC) {
			int n = length < 3 ? length : 3;
			int value = 0;
			for (int i = 0; i < n; ++i)
				value = value * 10 + s[i] - '0';
			at = append(block, at, value, 3 * n + 1);
			s += n;
			length -= n;
		} else if (mode == ALPHANUMERIC) {
			int value = alphanumeric(*s++);
			if (--length) {
				at = append(block, at, 45 * value + alphanumeric(*s++), 11);
				--length;
			} else {
				at = append(block, at, value, 6);
			}
		} else if (mode == KANJI) {
			unsigned code = s[0] * 256u + s[1];
			code = (uint16_t)(code - (code - 0x8140 < 0x1ebd ? 0x8140 : 0xc140));
			at = append(block, at, 192 * (code >> 8) + (code & 255), 13);
			s += 2;
			length -= 2;
		} else {
			at = append(block, at, *s++, 8);
			--length;
		}
	}
	return at;
}

static int payload(uint8_t *block, const uint8_t *field, int length) {
	Segment parts[OPENQ5_IDENTIFIER_LENGTH];
	int count = 0;
	for (int i = 0; i < length;) {
		int mode = classify(field + i, length - i);
		if (!count || parts[count - 1].mode != mode)
			parts[count++] = (Segment){mode, 0};
		int width = mode == KANJI ? 2 : 1;
		parts[count - 1].length += width;
		i += width;
	}
	combine_text(parts, &count);
	combine_bytes(parts, &count);
	int at = 0;
	for (int i = 0; i < count && at >= 0; ++i) {
		at = encode(block, at, field, parts[i]);
		field += parts[i].length;
	}
	return at;
}

static uint8_t multiply(uint8_t a, uint8_t b) {
	uint8_t value = 0;
	while (b) {
		if (b & 1)
			value ^= a;
		b >>= 1;
		a = (a << 1) ^ (a & 0x80 ? 0x11d : 0);
	}
	return value;
}

// A single data block and its Reed-Solomon remainder fit in 44 bytes.
// Form the generator from the same successive powers of two as the
// checked parity calculation. Never fetch coefficients through RAM slots.
static void error_words(uint8_t *block, int length, int parity) {
	uint8_t generator[PARITY_MAX];
	for (int j = 0; j < parity; ++j)
		generator[j] = j == parity - 1;
	uint8_t root = 1;
	for (int i = 0; i < parity; ++i) {
		for (int j = 0; j < parity; ++j) {
			uint8_t next = j + 1 < parity ? generator[j + 1] : 0;
			generator[j] = next ^ multiply(generator[j], root);
		}
		root = multiply(root, 2);
	}
	uint8_t *remainder = block + length;
	for (int i = 0; i < length; ++i) {
		uint8_t first = block[i] ^ remainder[0];
		for (int j = 0; j < parity; ++j) {
			uint8_t next = j + 1 < parity ? remainder[j + 1] : 0;
			remainder[j] = next ^ multiply(first, generator[j]);
		}
	}
}

static void mark(OpenQ5Identifier *out, int x, int y) {
	unsigned i = y * out->side + x;
	out->modules[i >> 3] |= 1u << (i & 7);
}

static void target(OpenQ5Identifier *out, int x, int y, int width) {
	for (int j = 0; j < width; ++j)
		for (int i = 0; i < width; ++i)
			if (!i || !j || i == width - 1 || j == width - 1 ||
				(i >= 2 && j >= 2 && i < width - 2 && j < width - 2))
				mark(out, x + i, y + j);
}

static void patterns(OpenQ5Identifier *out) {
	int size = out->side;
	target(out, 0, 0, 7);
	target(out, size - 7, 0, 7);
	target(out, 0, size - 7, 7);
	if (size == 25)
		target(out, 16, 16, 5);
	for (int i = 8; i < size - 8; i += 2) {
		mark(out, i, 6);
		mark(out, 6, i);
	}
	// The two copies of the format word use level L and mask 0.
	unsigned info = 8u << 10;
	unsigned remainder = info;
	for (int i = 4; i >= 0; --i)
		if (remainder & (1u << (10 + i)))
			remainder ^= 0x537u << i;
	unsigned format = (info + remainder) ^ 0x5412u;
	for (int i = 0; i < 15; ++i) {
		if (!(format & (1u << i)))
			continue;
		if (i < 8) {
			mark(out, 8, i < 6 ? i : i + 1);
			mark(out, size - 1 - i, 8);
		} else {
			mark(out, i == 8 ? 7 : 14 - i, 8);
			mark(out, 8, size + i - 15);
		}
	}
	mark(out, 8, size - 8);
}

static int reserved(int size, int x, int y) {
	if (x == 6 || y == 6)
		return 1;
	if ((x < 9 && (y < 9 || y >= size - 8)) || (x >= size - 8 && y < 9))
		return 1;
	return size == 25 && x >= 16 && x <= 20 && y >= 16 && y <= 20;
}

static void place(OpenQ5Identifier *out, const uint8_t *block, int words) {
	int size = out->side;
	int bit = 0, up = 1;
	for (int right = size - 1; right > 0; right -= 2) {
		if (right == 6)
			--right;
		for (int row = 0; row < size; ++row) {
			int y = up ? size - row - 1 : row;
			for (int x = right; x >= right - 1; --x) {
				if (reserved(size, x, y))
					continue;
				// Version 2 has seven zero remainder bits under the mask.
				int dark = bit < 8 * words ? (block[bit / 8] >> (7 - bit % 8)) & 1 : 0;
				if (dark ^ ((x + y) % 2 == 0))
					mark(out, x, y);
				++bit;
			}
		}
		up = !up;
	}
}

unsigned openq5_identifier_encode(OpenQ5Identifier *out, const uint8_t field[OPENQ5_IDENTIFIER_LENGTH]) {
	out->side = 0;
	for (unsigned i = 0; i < sizeof(out->modules); ++i)
		out->modules[i] = 0;
	int length = 0;
	while (length < OPENQ5_IDENTIFIER_LENGTH && field[length])
		++length;
	if (!length)
		return 0;

	uint8_t block[WORDS_MAX];
	for (int i = 0; i < WORDS_MAX; ++i)
		block[i] = 0;
	int used = payload(block, field, length);
	if (used < 0)
		return 0;
	int capacity = used <= 152 ? 19 : DATA_MAX;
	int parity = capacity == 19 ? 7 : PARITY_MAX;
	// The terminator and partial byte are already zero.
	int end = used + 4 < capacity * 8 ? used + 4 : capacity * 8;
	uint8_t fill = 0xec;
	for (int i = (end + 7) / 8; i < capacity; ++i) {
		block[i] = fill;
		fill ^= 0xec ^ 0x11;
	}
	error_words(block, capacity, parity);
	out->side = capacity == 19 ? 21 : 25;
	patterns(out);
	place(out, block, capacity + parity);
	return out->side;
}
