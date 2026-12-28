// Pure offline model for unsupported modes at 0x0f36c and 0x381e6.
// The caller supplies both bytes that the original wrappers leave behind.
// No GPIO addresses are dereferenced and this is not a driver fallback.
#include <stdint.h>

typedef struct {
	uint32_t control;
	uint32_t pull_offset;
} ModeTrace;

void openq5_retained_mode_trace(unsigned bit, uint32_t before, uint16_t residue, ModeTrace *out);

void openq5_retained_mode_trace(unsigned bit, uint32_t before, uint16_t residue, ModeTrace *out) {
	unsigned mode = residue >> 8;
	uint32_t field = mode & 15;
	if (mode & 0x10) {
		// 0x2a86a is LDRSB. The later OR does not limit speed to two
		// bits, so a stale negative value can affect higher fields.
		int8_t speed = (int8_t)(residue & 255);
		field |= (uint32_t)(int32_t)speed;
	}
	unsigned shift = 4*(bit & 7);
	out->control = (before & ~(15u << shift)) | (field << shift);
	out->pull_offset = mode == 0x28 ? 0x14 : mode == 0x48 ? 0x10 : 0;
}
