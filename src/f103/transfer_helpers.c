#include "transfer_helpers.h"
#include "format_output.h"
#include "numeric_convert.h"
#include "registers.h"
#include "runtime.h"

// 0x23a94. A failed match restarts one byte past the candidate.
uint8_t *q5_string_find(const uint8_t *text, const uint8_t *needle) {
	if (!*needle)
		return (uint8_t *)text;
	while ((text = q5_string_first(text, *needle))) {
		unsigned i = 1;
		while (needle[i] && text[i] == needle[i])
			++i;
		if (!needle[i])
			return (uint8_t *)text;
		++text;
	}
	return 0;
}

// 0x24dcc. Copy the leading bytes individually. The aligned loop can
// read up to the end of the word that contains the first terminator.
uint8_t *q5_string_copy_padded(uint8_t *dest, const uint8_t *src, unsigned count) {
	uint8_t *out = dest;
	while (count) {
		if (((uintptr_t)src & 3) || count < 4) {
			uint8_t byte = Q5_U8(src++);
			--count;
			*out++ = byte;
			if (!byte)
				break;
		} else {
			uint32_t word = Q5_U32(src);
			uint32_t zeros = (word - 0x01010101u) & ~word & 0x80808080u;
			if (zeros)
				word &= (zeros & -zeros) - 1;
			__builtin_memcpy(out, &word, 4);
			src += 4;
			out += 4;
			count -= 4;
			if (zeros)
				break;
		}
	}
	if (count)
		q5_pattern_backward(out, count, 0);
	return dest;
}

// 0x4da80. Compare unsigned bytes and return only the sign.
int q5_string_compare_n(const uint8_t *a, const uint8_t *b, unsigned count) {
	while (count--) {
		uint8_t left = *a++, right = *b++;
		if (left != right)
			return left < right ? -1 : 1;
		if (!left)
			break;
	}
	return 0;
}

// 0x389d4. The ARM entry returns the remainder in R2:R3. Unsigned
// magnitudes also handle INT64_MIN and the wrapped INT64_MIN / -1.
int64_t q5_int64_divmod(int64_t a, int64_t b, int64_t *remainder) {
	uint64_t x = (uint64_t)a, y = (uint64_t)b, r;
	uint64_t q = q5_uint64_divmod(a < 0 ? -x : x, b < 0 ? -y : y, &r);
	*remainder = (int64_t)(a < 0 ? -r : r);
	return (int64_t)((a < 0) != (b < 0) ? -q : q);
}
