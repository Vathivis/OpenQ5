#include "delta_queue.h"
#include "delta_producer.h"

// 0x1eaa0. When the override skips extrusion scaling, the original
// reads a previous stack word as the E distance in the length test.
int q5_delta_queue(int check_endstops, int optimize, int soft_limit) {
	uintptr_t entry_sp = (uintptr_t)__builtin_frame_address(0) + 2*sizeof(uint32_t);
	float saved = STEP_FAN_OVERRIDE ? Q5_F32(entry_sp - 148) : 0.0f;
	int32_t interval = QUEUE_DELTA ? 0 : Q5_I32(entry_sp - 104);
	return delta_produce(check_endstops, optimize, soft_limit, saved, interval);
}
