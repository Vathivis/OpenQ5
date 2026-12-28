/* Relative step moves used by homing, probing and retraction. */
#include "thermal_targets_io.h"
#include "cartesian_queue.h"
#include "delta_producer.h"
#include "position.h"

static int suppress_extrusion(void) {
	if ((int8_t)Q5_U8(Q5_CONFIG + 0x74) < 1)
		return 0;
	if (Q5_DEBUG & 8)
		return 1;
	float minimum = Q5_F32(Q5_CONFIG + 0x60);
	return minimum >= 0x1.e00002p+4f && Q5_F32(Q5_U32(0x20001748) + 0x38) < minimum &&
		!(Q5_U8(Q5_MOTION + 0x10d) & 128);
}

// 0x1ac90. The original inlines the delta producer without the top clamp.
// The travel feed is restored even if the move failed partway through.
void q5_probe_move(int32_t x, int32_t y, int32_t z, int32_t e, float feed, int wait, int check, int optimize) {
	uintptr_t sp = (uintptr_t)__builtin_frame_address(0) + 2*sizeof(uint32_t);
	float saved = STEP_FAN_OVERRIDE ? Q5_F32(sp - 136) : 0.0f;
	if (suppress_extrusion())
		e = 0;
	float old = QUEUE_FEED;
	Q5_DESTINATION(0) = (uint32_t)Q5_PLANNED(0) + (uint32_t)x;
	Q5_DESTINATION(1) = (uint32_t)Q5_PLANNED(1) + (uint32_t)y;
	Q5_DESTINATION(2) = (uint32_t)Q5_PLANNED(2) + (uint32_t)z;
	Q5_DESTINATION(3) = (uint32_t)Q5_PLANNED(3) + (uint32_t)e;
	QUEUE_FEED = feed;
	if (!QUEUE_DELTA) {
		q5_survey_move(check, optimize);
	} else if (!delta_produce(check, optimize, 0, saved, 0)) {
		q5_warning_line("moveRelativeDistanceInSteps / queueDeltaMove returns error");
	}
	QUEUE_FEED = old;
	q5_update_current_position(0);
	if (wait)
		q5_wait_motion();
	Q5_U32(0x20000cc4) = q5_millis();
}
