#include "display_dispatch_io.h"
#include "sd_print_state.h"
#include "settings.h"
#include "single.h"

static void save_axis(unsigned offset, uintptr_t source, uint32_t previous) {
	float saved;
	__builtin_memcpy(&saved, &previous, sizeof(saved));
	float delta = q5_float_subtract(Q5_F32(source), saved);
	// The threshold is the next float above 0.01f. The original reverse
	// comparison skips smaller magnitudes and unordered operands.
	if (__builtin_fabsf(delta) >= 0x1.47ae16p-7f)
		q5_nv_float(offset, Q5_F32(source));
}

// 0x09a2c. A paused job saves the current XYZ and the commanded E.
// The three saved command coordinates before E remain unchanged.
void q5_save_resume_position(void) {
	if (Q5_U8(0x20009a24) != 2)
		return;
	const volatile Q5ResumeRecord *record = Q5_RESUME_RECORD;
	for (unsigned i = 0; i < 3; ++i)
		save_axis(0x44d + i*4, Q5_MOTION + 0xd8 + i*4, record->position[i]);
	save_axis(0x465, 0x200020f8, record->command[3]);
}
