#include "step_pins.h"

// 0x38e14
void q5_disable_interrupts(void) {
	__asm__ volatile ("cpsid i" ::: "memory");
}

static unsigned first_axis(void) {
	return Q5_U8(Q5_CONFIG + 4) == 3 ? 0 : 2;
}

// 0x188d0. Apply one pending Z correction. A delta needs all three towers.
void q5_babystep(void) {
	int pending = (int16_t)Q5_U16(Q5_MOTION + 0x116);
	int forward = pending > 0;
	Q5_U16(Q5_MOTION + 0x116) = pending + (forward ? -1 : 1);
	for (unsigned i = first_axis(); i < 3; ++i)
		step_enable(i);
	Q5_MOTION_FLAGS &= 0xfe;

	int saved[3] = {0};
	for (unsigned i = first_axis(); i < 3; ++i) {
		int level = q5_pin_read(direction_pin(i)) != 0;
		saved[i] = level != (int8_t)Q5_U8(Q5_CONFIG + 0x76 + i);
	}
	for (unsigned i = first_axis(); i < 3; ++i)
		step_direction(i, forward);

	step_delay(10);
	for (unsigned i = first_axis(); i < 3; ++i)
		step_level(i, 1);
	step_delay(Q5_U32(Q5_CONFIG + 0xf4) + 2);
	// Even a single Z step clears all three step outputs.
	for (unsigned i = 0; i < 3; ++i)
		step_level(i, 0);
	step_delay(10);
	for (unsigned i = first_axis(); i < 3; ++i)
		step_direction(i, saved[i]);
}
