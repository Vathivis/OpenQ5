#include "display_qr_grid.h"
#include "runtime.h"

void q5_move_bytes(void *dest, const void *src, unsigned count) {
	uint8_t *out = dest;
	const uint8_t *in = src;
	if ((uintptr_t)out <= (uintptr_t)in || (uintptr_t)out >= (uintptr_t)in + count) {
		q5_copy_bytes(dest, src, count);
		return;
	}
	while (count) {
		--count;
		out[count] = in[count];
	}
}

static void stamp(int x, int y, int width, uintptr_t rows) {
	for (int j = 0; j < width; ++j)
		for (int i = 0; i < width; ++i)
			Q5_QR_CELL(x + i, y + j) = Q5_U8(rows + j) & (1u << (width - 1 - i)) ? 0x30 : 0x20;
}

static void align_pattern(int x, int y) {
	if (!(Q5_QR_CELL(x, y) & 0x20))
		stamp(x - 2, y - 2, 5, Q5_QR + 0x614);
}

static void mark_version(unsigned version, int size) {
	unsigned bits = version << 12;
	for (int i = 5; i >= 0; --i)
		if (bits & (1u << (12 + i)))
			bits ^= 0x1f25u << i;
	bits += version << 12;
	for (int i = 0; i < 18; ++i) {
		int x = size - 11 + i % 3, y = i / 3;
		uint8_t value = bits & (1u << i) ? 0x30 : 0x20;
		Q5_QR_CELL(y, x) = value;
		Q5_QR_CELL(x, y) = value;
	}
}

void q5_qr_patterns(void) {
	// A larger grid can share cells with the stored size. The panel
	// reads that field separately for each finder and for the borders.
	stamp(0, 0, 7, Q5_QR + 0x60c);
	stamp(Q5_I32(Q5_QR_SIZE) - 7, 0, 7, Q5_QR + 0x60c);
	stamp(0, Q5_I32(Q5_QR_SIZE) - 7, 7, Q5_QR + 0x60c);
	int size = Q5_I32(Q5_QR_SIZE);
	for (int i = 0; i < 8; ++i) {
		Q5_QR_CELL(7, i) = 0x20;
		if (i != 7)
			Q5_QR_CELL(i, 7) = 0x20;
		Q5_QR_CELL(size - 8 + i, 7) = 0x20;
		Q5_QR_CELL(size - 8, i) = 0x20;
		Q5_QR_CELL(7, size - 8 + i) = 0x20;
		Q5_QR_CELL(i, size - 8) = 0x20;
	}
	for (int i = 0; i < 9; ++i) {
		Q5_QR_CELL(8, i) = 0x20;
		Q5_QR_CELL(i, 8) = 0x20;
	}
	for (int i = size - 8; i < size; ++i) {
		Q5_QR_CELL(8, i) = 0x20;
		Q5_QR_CELL(i, 8) = 0x20;
	}

	int version = Q5_I32(Q5_QR_VERSION);
	if (version >= 7)
		mark_version(version, size);
	if (version >= 2) {
		// Generate the alignment centers, excluding the fixed coordinate 6.
		int count = version / 7 + 1;
		int pitch = version == 32 ? 26 : 2 * ((version * 4 + 2 * count + 3) / (2 * count));
		int first = 4 * version + 10 - (count - 1) * pitch;
		for (int i = 0; i < count; ++i) {
			int x = first + i * pitch;
			align_pattern(x, 6);
			align_pattern(6, x);
			for (int j = 0; j < count; ++j)
				align_pattern(x, first + j * pitch);
		}
	}
	size = Q5_I32(Q5_QR_SIZE);
	for (int i = 8; i <= size - 9; ++i) {
		uint8_t color = i & 1 ? 0x20 : 0x30;
		Q5_QR_CELL(i, 6) = color;
		Q5_QR_CELL(6, i) = color;
	}
}

// A cell stores reserved, fixed dark, payload and masked color in bits 5, 4, 1 and 0.
void q5_qr_place(void) {
	int size = Q5_I32(Q5_QR_SIZE), count = Q5_I32(Q5_QR_COUNT);
	int x = size, y = size - 1, dx = 1, dy = 1;
	for (int i = 0; i < count; ++i) {
		for (int bit = 7; bit >= 0; --bit) {
			do {
				x += dx;
				dx = -dx;
				if (dx < 0) {
					y += dy;
					if (y < 0 || y == size) {
						y = y < 0 ? 0 : size - 1;
						dy = -dy;
						x -= 2;
						if (x == 6)
							--x;
					}
				}
			} while (Q5_QR_CELL(x, y) & 0x20);
			Q5_QR_CELL(x, y) = (Q5_U8(Q5_QR_BYTES + i) >> bit & 1) << 1;
		}
	}
}

static int invert(unsigned mask, int x, int y) {
	int product = x * y;
	switch (mask) {
	case 0: return (x + y) % 2 == 0;
	case 1: return y % 2 == 0;
	case 2: return x % 3 == 0;
	case 3: return (x + y) % 3 == 0;
	case 4: return (y / 2 + x / 3) % 2 == 0;
	case 5: return product % 2 + product % 3 == 0;
	case 6: return (product % 2 + product % 3) % 2 == 0;
	default: return (x + y + product % 3) % 2 == 0;
	}
}

void q5_qr_mask(unsigned mask) {
	int size = Q5_I32(Q5_QR_SIZE);
	for (int y = 0; y < size; ++y) {
		for (int x = 0; x < size; ++x) {
			int cell = Q5_QR_CELL(x, y);
			if (!(cell & 0x20))
				Q5_QR_CELL(x, y) = (cell & ~1) | (((cell >> 1) & 1) ^ invert(mask, x, y));
		}
	}
}

void q5_qr_format(unsigned mask) {
	unsigned level = Q5_U32(Q5_QR_LEVEL);
	unsigned info = (level == 0 ? 8 : level == 1 ? 0 : level == 2 ? 24 : 16) + mask;
	unsigned remainder = info << 10;
	for (int i = 4; i >= 0; --i)
		if (remainder & (1u << (10 + i)))
			remainder ^= 0x537u << i;
	unsigned bits = ((info << 10) + remainder) ^ 0x5412u;
	// Finish the fixed copy before either remote copy. The stock code
	// reloads the side length between the two runs along the far edges.
	uint8_t color[15];
	for (int i = 0; i < 15; ++i) {
		color[i] = bits & (1u << i) ? 0x30 : 0x20;
		if (i < 8)
			Q5_QR_CELL(8, i < 6 ? i : i + 1) = color[i];
		else
			Q5_QR_CELL(i == 8 ? 7 : 14 - i, 8) = color[i];
	}
	int size = Q5_I32(Q5_QR_SIZE);
	for (int i = 0; i < 8; ++i)
		Q5_QR_CELL(size - 1 - i, 8) = color[i];
	size = Q5_I32(Q5_QR_SIZE);
	Q5_QR_CELL(8, size - 8) = 0x30;
	for (int i = 8; i < 15; ++i)
		Q5_QR_CELL(8, size + i - 15) = color[i];
}

static int dark(uintptr_t cell) {
	return (Q5_U8(cell) & 0x11) != 0;
}

// A finder-like run must be isolated on both sides. One side must have
// four white cells or reach the edge of the symbol first.
static int white(uintptr_t cell, int step, int count) {
	for (int i = 0; i < count && i < 4; ++i)
		if (dark(cell + i * step))
			return 0;
	return 1;
}

static int line_score(uintptr_t start, int step, int size) {
	int score = 0, run = 0, previous = -1;
	unsigned pattern = 0;
	for (int i = 0; i < size; ++i) {
		uintptr_t cell = start + i * step;
		int color = dark(cell);
		run = previous == color ? run + 1 : 1;
		previous = color;
		if (run >= 5)
			score += run == 5 ? 3 : 1;
		pattern = ((pattern << 1) | color) & 0x7f;
		if (i < 6 || pattern != 0x5d)
			continue;
		uintptr_t before = cell - 7 * step, after = cell + step;
		if ((i == 6 || !dark(before)) && (i == size - 1 || !dark(after)) &&
			(white(before, -step, i - 6) || white(after, step, size - i - 1)))
			score += 40;
	}
	return score;
}

int q5_qr_penalty(void) {
	int size = Q5_I32(Q5_QR_SIZE);
	int score = 0, light = 0;
	for (int x = 0; x < size; ++x) {
		uintptr_t row = Q5_QR + x * Q5_QR_STRIDE;
		score += line_score(row, 1, size);
		score += line_score(Q5_QR + x, Q5_QR_STRIDE, size);
		for (int y = 0; y < size; ++y) {
			uintptr_t cell = row + y;
			int color = dark(cell);
			light += !color;
			if (x && y && color == dark(cell - 1) && color == dark(cell - Q5_QR_STRIDE) &&
				color == dark(cell - Q5_QR_STRIDE - 1))
				score += 3;
		}
	}
	int percent = size > 0 ? 100 * light / (size * size) : 0;
	int difference = percent < 50 ? 50 - percent : percent - 50;
	return score + 10 * (difference / 5);
}
