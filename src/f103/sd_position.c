#include "sd_resume.h"
#include "sd_print_state.h"
#include "numbers.h"

void q5_resume_position(void *print) {
	Q5PrintState *job = print;
	const volatile Q5ResumeRecord *record = Q5_RESUME_RECORD;
	uintptr_t first = Q5_U32(Q5_HEATERS);
	uintptr_t second = Q5_U32(Q5_HEATERS + 4);
	if (record->marker != Q5_RESUME_SCAN)
		for (unsigned i = 0; i < 3; ++i)
			Q5_U32(Q5_MOTION + 0xd8 + i*4) = record->position[i];
	for (unsigned i = 0; i < 4; ++i)
		Q5_RESUME_AXIS(i) = record->command[i];
	Q5_F32(0x200020fc) = q5_int_to_float(record->rate);
	if (Q5_U8(Q5_CONFIG + 0x75) == 1)
		Q5_F32(Q5_BED + 12) = q5_uint_to_float(record->bed);

	float target = q5_int_to_float(record->target[0]);
	Q5_F32(first + 12) = target;
	Q5_F32(0x2000a26c) = target;
	if (Q5_U8(Q5_CONFIG + 0x74) == 2) {
		Q5_F32(second + 12) = q5_int_to_float(record->target[1]);
		// Stock reads the first heater again for the second display value.
		Q5_U32(0x2000a270) = Q5_U32(first + 12);
	}
	uint8_t output = record->output;
	Q5_U8(0x2000202a) = output;
	Q5_U8(0x2000a29d) = output;
	job->position = record->file_offset;
}
