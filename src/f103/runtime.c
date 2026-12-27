#include "runtime.h"

// 0x24ab4. The last halfword and byte each use the low bits of the fill word.
void q5_fill_pattern(void *dest, unsigned count, uint32_t pattern) {
	uint8_t *out = dest;
	while (count >= 4) {
		__builtin_memcpy(out, &pattern, 4);
		out += 4;
		count -= 4;
	}
	if (count & 2) {
		__builtin_memcpy(out, &pattern, 2);
		out += 2;
	}
	if (count & 1)
		*out = (uint8_t)pattern;
}

void q5_fill_bytes(void *dest, unsigned count, unsigned byte) {
	q5_fill_pattern(dest, count, (byte & 255) * 0x01010101u);
}

void q5_clear_bytes(void *dest, unsigned count) {
	q5_fill_pattern(dest, count, 0);
}

// 0x29ca4. Align the end first. Each block store writes low addresses first.
static volatile uint8_t *tail(volatile uint8_t *end, unsigned bytes, uint32_t value) {
	if (bytes & 1)
		*--end = (uint8_t)value;
	if (bytes & 2) {
		end -= 2;
		*(volatile uint16_t *)end = (uint16_t)value;
	}
	return end;
}

void q5_pattern_backward(void *dest, unsigned count, uint32_t pattern) {
	volatile uint8_t *end = (uint8_t *)dest + count;
	unsigned rest = (uintptr_t)end & 3;
	if (count < rest) {
		while (count--)
			*--end = (uint8_t)pattern;
		return;
	}
	end = tail(end, rest, pattern);
	count -= rest;
	while (count >= 4) {
		unsigned bytes = count >= 16 ? 16 : count >= 8 ? 8 : 4;
		end -= bytes;
		for (unsigned i = 0; i < bytes; i += 4)
			*(volatile uint32_t *)(end + i) = pattern;
		count -= bytes;
	}
	if (count & 2) {
		end -= 2;
		*(volatile uint16_t *)end = (uint16_t)pattern;
	}
	if (count & 1)
		*--end = (uint8_t)pattern;
}

void q5_fill_backward(void *dest, unsigned count, unsigned byte) {
	q5_pattern_backward(dest, count, (byte & 255) * 0x01010101u);
}

void q5_clear_backward(void *dest, unsigned count) {
	q5_pattern_backward(dest, count, 0);
}

// Copy in the order used by the forward copy routines. Source and destination
// must be disjoint. The aligned entry starts at the 16-byte loop at 0x24f18.
static void copy(uint8_t *out, const uint8_t *in, unsigned count, unsigned group) {
	while (count >= group) {
		// Avoid lowering the copy routine itself to an ARM runtime copy call.
		if (group == 16)
			__builtin_memcpy_inline(out, in, 16);
		else
			__builtin_memcpy(out, in, 8);
		in += group;
		out += group;
		count -= group;
	}
	if (count & 8) {
		__builtin_memcpy(out, in, 8);
		in += 8;
		out += 8;
	}
	if (count & 4) {
		__builtin_memcpy(out, in, 4);
		in += 4;
		out += 4;
	}
	if (count & 2) {
		__builtin_memcpy(out, in, 2);
		in += 2;
		out += 2;
	}
	if (count & 1)
		*out = *in;
}

void q5_copy_aligned(void *dest, const void *src, unsigned count) {
	copy(dest, src, count, 16);
}

void q5_copy_bytes(void *dest, const void *src, unsigned count) {
	uint8_t *out = dest;
	const uint8_t *in = src;
	while (count && ((uintptr_t)in & 3)) {
		*out++ = *in++;
		--count;
	}
	copy(out, in, count, ((uintptr_t)out & 3) ? 8 : 16);
}
