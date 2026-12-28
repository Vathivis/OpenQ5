#include "startup.h"
#include "boundaries.h"
#include "state.h"
#include "transfer_serial.h"

// 0x2a694. Only the timer number and peripheral pointer are initialized.
// Channel configuration, counters and padding survive the constructor.
void q5_init_timer_objects(void) {
	static const uintptr_t bases[] = {
		0x40012c00, 0x40000000, 0x40000400, 0x40000800,
		0x40000c00, 0x40001000, 0x40001400, 0x40013400
	};
	for (unsigned i = 0; i < 8; ++i) {
		uintptr_t timer = 0x2000ba8c + 0x24*i;
		Q5_U8(timer) = i + 1;
		Q5_U32(timer + 4) = bases[i];
	}
}

// 0x2260e. The four-byte array elements only have their low half initialized.
void q5_clear_halfword(void *element) {
	*(uint16_t *)element = 0;
}

// 0x38492. A missing constructor leaves the entire array unchanged.
void *q5_construct_array(void *first, Q5ElementInit init, unsigned stride, unsigned count) {
	uint8_t *element = first;
	if (init) {
		for (unsigned i = 0; i < count; ++i) {
			init(element);
			element += stride;
		}
	}
	return first;
}

// 0x14c14
void q5_init_motion_objects(void) {
	Q5_U32(Q5_MOTION + 0x12c) = Q5_U32(Q5_MIRROR + 0x400);
	q5_construct_array((void *)(Q5_MOTION + 0x1f4), q5_clear_halfword, 4, 8);
}

// 0x72fb0. The displacement is relative to each word, including its Thumb bit.
void q5_run_constructors(const uint32_t *begin, const uint32_t *end) {
	for (const uint32_t *p = begin; p != end; ++p) {
		uintptr_t target = (uintptr_t)p + *p;
		((void (*)(void))target)();
	}
}

// 0x72f90. The four table slots run in order. The wrapper saves the
// scatter cursor across all calls and returns it to the record walker.
const uint32_t *q5_startup_constructors(const uint32_t *next_record) {
	q5_init_timer_objects();
	q5_init_motion_objects();
	if (openq5_resume(OPENQ5_CONSTRUCTOR, 0))
		q5_serial_init();
	return next_record;
}
