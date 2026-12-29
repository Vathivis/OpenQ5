#include "display_qr_data.h"
#include "runtime.h"

enum { NUMERIC, ALPHANUMERIC, BYTE, KANJI };
enum { CAPACITY = 400 };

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

static int count_bits(unsigned group, int mode) {
	if (mode == BYTE)
		return group ? 16 : 8;
	return (mode == NUMERIC ? 10 : mode == ALPHANUMERIC ? 9 : 8) + 2 * group;
}

static int bits(unsigned group, int mode, int length) {
	int header = 4 + count_bits(group, mode);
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
	Q5_I32(Q5_QR_SEGMENTS) = --*count;
	for (int i = index + 1; i < *count; ++i)
		segment[i] = segment[i + 1];
}

static void combine_text(Segment *s, int *count, unsigned group) {
	int i = 0;
	while (i + 1 < *count) {
		Segment a = s[i], b = s[i + 1];
		if (a.mode + b.mode != 1) {
			++i;
			continue;
		}
		int first = bits(group, a.mode, a.length);
		int second = bits(group, b.mode, b.length);
		int merged = bits(group, ALPHANUMERIC, a.length + b.length);
		if (merged >= first + second) {
			++i;
			continue;
		}

		// Prefer a neighboring byte segment if it costs no more than
		// combining these two runs. Keep the existing run on a tie.
		int left = 0, right = 0;
		if (i && s[i - 1].mode == BYTE) {
			int n = s[i - 1].length;
			int cost = bits(group, BYTE, n + a.length) + second;
			if (cost <= bits(group, BYTE, n) + merged)
				left = cost;
		}
		if (i + 2 < *count && s[i + 2].mode == BYTE) {
			int n = s[i + 2].length;
			int cost = first + bits(group, BYTE, b.length + n);
			if (cost <= merged + bits(group, BYTE, n))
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

static void combine_bytes(Segment *s, int *count, unsigned group) {
	int i = 0, header = bits(group, BYTE, 0);
	while (i + 1 < *count) {
		Segment a = s[i], b = s[i + 1];
		int previous = i && s[i - 1].mode == BYTE;
		int next = i + 2 < *count && s[i + 2].mode == BYTE;
		int separate = bits(group, a.mode, a.length) + bits(group, b.mode, b.length);
		int merged = bits(group, BYTE, a.length + b.length) - header * (previous + next);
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

static int append(int at, unsigned value, int width) {
	if (at < 0 || at + width > 8 * CAPACITY)
		return -1;
	for (int i = width - 1; i >= 0; --i, ++at)
		if (value & (1u << i))
			Q5_U8(Q5_QR_DATA + at / 8) |= 0x80u >> (at % 8);
	return at;
}

static int encode(int at, const uint8_t *s, Segment part, unsigned group) {
	int mode = part.mode, length = part.length;
	at = append(at, 1u << mode, 4);
	at = append(at, mode == KANJI ? length / 2 : length, count_bits(group, mode));
	Q5_I32(Q5_QR_BITS) = at;
	// After overflow, append leaves the data alone. The panel still writes
	// -1 for each item in this segment. The caller skips later segments.
	while (length) {
		if (mode == NUMERIC) {
			int n = length < 3 ? length : 3;
			int value = 0;
			for (int i = 0; i < n; ++i)
				value = value * 10 + s[i] - '0';
			at = append(at, value, 3 * n + 1);
			s += n;
			length -= n;
		} else if (mode == ALPHANUMERIC) {
			int value = alphanumeric(*s++);
			if (--length) {
				at = append(at, 45 * value + alphanumeric(*s++), 11);
				--length;
			} else {
				at = append(at, value, 6);
			}
		} else if (mode == KANJI) {
			unsigned code = s[0] * 256u + s[1];
			code = (uint16_t)(code - (code - 0x8140 < 0x1ebd ? 0x8140 : 0xc140));
			at = append(at, 192 * (code >> 8) + (code & 255), 13);
			s += 2;
			length -= 2;
		} else {
			at = append(at, *s++, 8);
			--length;
		}
		Q5_I32(Q5_QR_BITS) = at;
	}
	return at;
}

int q5_qr_payload(const uint8_t *text, int length, unsigned group) {
	Segment segments[CAPACITY];
	int count = 0;
	// Publish each split and merge, then the header and every encoded group.
	Q5_I32(Q5_QR_SEGMENTS) = 0;
	for (int i = 0; i < length;) {
		int mode = classify(text + i, length - i);
		if (!count || segments[count - 1].mode != mode) {
			if (count == CAPACITY)
				return 0;
			segments[count++] = (Segment){mode, 0};
			Q5_I32(Q5_QR_SEGMENTS) = count;
		}
		int width = mode == KANJI ? 2 : 1;
		segments[count - 1].length += width;
		i += width;
	}
	if (!count) {
		segments[count++] = (Segment){NUMERIC, 0};
		Q5_I32(Q5_QR_SEGMENTS) = count;
	}
	combine_text(segments, &count, group);
	combine_bytes(segments, &count, group);
	Q5_I32(Q5_QR_BITS) = 0;
	q5_clear_bytes((void *)Q5_QR_DATA, CAPACITY);
	int at = 0;
	for (int i = 0; i < count && at >= 0; ++i) {
		at = encode(at, text, segments[i], group);
		text += segments[i].length;
	}
	return at >= 0;
}
