#include "display_qr.h"
#include "report.h"
#include "runtime.h"

typedef struct {
	int version, total, blocks, parity, capacity;
} Layout;

// The 400-byte input buffer reaches version 13 at level L. Derive the
// total word count from the area left after the function patterns.
static Layout layout(int version) {
	static const uint8_t parity[] = {0, 7, 10, 15, 20, 26, 18, 20, 24, 30, 18, 20, 24, 26};
	int modules = (16 * version + 128) * version + 64;
	if (version >= 2) {
		int centers = version / 7 + 2;
		modules -= (25 * centers - 10) * centers - 55;
		if (version >= 7)
			modules -= 36;
	}
	int blocks = version <= 5 ? 1 : version <= 9 ? 2 : 4;
	int total = modules / 8;
	return (Layout){version, total, blocks, parity[version], total - blocks * parity[version]};
}

static int choose(const uint8_t *text, int length, Layout *selected) {
	for (int group = 0; group < 3; ++group) {
		if (!q5_qr_payload(text, length, group))
			continue;
		int bytes = (Q5_I32(Q5_QR_BITS) + 7) / 8;
		// A successful payload of at most 400 bytes fits before group 2.
		if (group == 2)
			return 0;
		int last = group == 0 ? 9 : 13;
		for (int version = group == 0 ? 1 : 10; version <= last; ++version) {
			Layout candidate = layout(version);
			if (bytes <= candidate.capacity) {
				*selected = candidate;
				return 1;
			}
		}
	}
	return 0;
}

static void pad(int capacity) {
	int bits = Q5_I32(Q5_QR_BITS);
	int remaining = capacity * 8 - bits;
	if (remaining > 0) {
		bits += remaining > 4 ? 4 : remaining;
		if (bits > 3200)
			bits = -1;
		Q5_I32(Q5_QR_BITS) = bits;
	}
	uint8_t fill = 0xec;
	for (int i = (bits + 7) / 8; i < capacity; ++i) {
		Q5_U8(Q5_QR_DATA + i) = fill;
		fill ^= 0xec ^ 0x11;
	}
}

// The panel keeps generator coefficients as powers of two in SRAM.
// Compute the field factors instead of linking its flash tables.
static void error_words(uint8_t *work, int length, int parity) {
	uintptr_t generator = Q5_U32(Q5_QR + 0x1bc + parity * 4);
	uint8_t powers[256], logs[256];
	unsigned value = 1;
	for (int i = 0; i < 255; ++i) {
		powers[i] = value;
		logs[value] = i;
		value = (value << 1) ^ (value & 128 ? 0x11d : 0);
	}
	for (int i = 0; i < length; ++i) {
		unsigned first = work[0];
		for (int k = 0; k < length + parity - 1; ++k) {
			uint8_t next = work[k + 1];
			if (first && k < parity)
				next ^= powers[(logs[first] + Q5_U8(generator + k)) % 255];
			work[k] = next;
		}
	}
}

static void interleave(Layout qr) {
	int short_size = qr.capacity / qr.blocks;
	int short_count = qr.blocks - qr.capacity % qr.blocks;
	Q5_I32(Q5_QR_COUNT) = qr.total;
	q5_clear_bytes((void *)Q5_QR_BYTES, qr.total);
	// The panel reloads the version after clearing the output. If the
	// clear also reset the version, the selected row has no blocks.
	if (!Q5_I32(Q5_QR_VERSION))
		return;
	int source = 0;
	for (int block = 0; block < qr.blocks; ++block) {
		for (int k = 0; k < short_size; ++k)
			Q5_U8(Q5_QR_BYTES + k * qr.blocks + block) = Q5_U8(Q5_QR_DATA + source++);
		if (block >= short_count)
			Q5_U8(Q5_QR_BYTES + short_size * qr.blocks + block - short_count) = Q5_U8(Q5_QR_DATA + source++);
	}
	source = 0;
	for (int block = 0; block < qr.blocks; ++block) {
		int length = short_size + (block >= short_count);
		uint8_t work[153];
		q5_clear_bytes(work, sizeof(work));
		q5_move_bytes(work, (const void *)(Q5_QR_DATA + source), length);
		error_words(work, length, qr.parity);
		for (int k = 0; k < qr.parity; ++k)
			Q5_U8(Q5_QR_BYTES + qr.capacity + k * qr.blocks + block) = work[k];
		source += length;
	}
}

static void finish(void) {
	if (Q5_I32(Q5_QR_MASK) == -1) {
		int best = 0;
		for (int mask = 0; mask < 8; ++mask) {
			if (!mask)
				Q5_I32(Q5_QR_MASK) = 0;
			q5_qr_mask(mask);
			q5_qr_format(mask);
			int score = q5_qr_penalty();
			if (!mask || score < best) {
				best = score;
				Q5_I32(Q5_QR_MASK) = mask;
			}
		}
	}
	q5_qr_mask(Q5_U32(Q5_QR_MASK));
	q5_qr_format(Q5_U32(Q5_QR_MASK));
	int size = Q5_I32(Q5_QR_SIZE);
	for (int x = 0; x < size; ++x)
		for (int y = 0; y < size; ++y)
			Q5_QR_CELL(x, y) = (Q5_QR_CELL(x, y) & 0x11) != 0;
}

int q5_qr_encode(const uint8_t *text) {
	Q5_U32(Q5_QR_LEVEL) = 0;
	Q5_U32(Q5_QR_MASK) = 0;
	int length = q5_string_length((const char *)text);
	Layout qr;
	if (!length || !choose(text, length, &qr))
		return 0;
	Q5_I32(Q5_QR_VERSION) = qr.version;
	pad(qr.capacity);
	interleave(qr);
	Q5_I32(Q5_QR_SIZE) = 4 * Q5_I32(Q5_QR_VERSION) + 17;
	q5_clear_bytes((void *)Q5_QR, Q5_QR_STRIDE * Q5_QR_STRIDE);
	q5_qr_patterns();
	q5_qr_place();
	finish();
	return 1;
}
