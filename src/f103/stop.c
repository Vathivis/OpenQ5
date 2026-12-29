#include "stop.h"
#ifdef OPENQ5_STOP_GUARD
#include "simulated_stop.h"
#endif
#include "boundaries.h"
#include "command_queue.h"
#include "gpio.h"
#include "numbers.h"
#include "report.h"
#include "sd_print_state.h"
#include "single.h"
#include "state.h"
#include "thermal_channels.h"
#include "thermal_extruders.h"
#include "thermal_periodic.h"
#include "thermal_report.h"
#include "thermal_targets.h"
#include "travel.h"

// 0x159a8. The motor latch buffers repeated motor-only requests. A separate
// bit prevents any further stop until the full shutdown state is cleared.
void q5_stop_machine(int motors_only) {
	if (((Q5_MOTION_FLAGS & 1) && motors_only) || (Q5_U8(Q5_MOTION + 0x10d) & 8))
		return;
	Q5_MOTION_FLAGS |= 1;
	static const uint8_t pins[] = {49, 13, 34};
	for (unsigned i = 0; i < 3; ++i) {
		q5_pin_write(pins[i], !Q5_U8(Q5_CONFIG + 0xf9 + i));
		(void)Q5_U8(Q5_CONFIG + 0x121 + i);
	}
	q5_disable_extruders();
	if (!motors_only) {
		for (int i = 0; i < (int8_t)Q5_U8(Q5_CONFIG + 0x74); ++i)
			q5_set_hotend_target(0, i, 0, 0);
		q5_set_bed_target(0, 0);
		Q5_U8(Q5_MOTION + 0x10d) |= 8;
	}
	q5_report_temperature(0);
}

// 0x29b28. The active SD print path calls an unavailable service after
// recording the message. Keep the known boundary explicit.
void q5_fatal_stop(const char *message) {
#ifdef OPENQ5_STOP_GUARD
	// Do not queue a lift after an error. Shut down before file I/O.
	openq5_request_stop();
	openq5_finish_stop();
	q5_error_line(message);
	return;
#endif
	Q5_COMMAND_QUEUE->fatal = message;
	if (Q5_PRINT_STATE->active && !openq5_resume(OPENQ5_FATAL_PRINT, Q5_PRINT_STATE))
		return;
	float ceiling = q5_float_add(Q5_F32(Q5_MOTION + 0x1a4), Q5_F32(Q5_MOTION + 0x1a8));
	if (Q5_CURRENT(2) < q5_float_add(ceiling, -15)) {
		int32_t steps = q5_float_to_int(q5_float_multiply(10, Q5_STEPS_PER_MM(2)));
		q5_relative_move(0, 0, steps, 0, Q5_F32(Q5_MOTION + 0xc4), 1, 1);
	}
	q5_wait_motion();
	q5_stop_machine(1);
	q5_print_text("fatal:");
	q5_print_text(Q5_COMMAND_QUEUE->fatal);
	q5_output(" Printer stopped and heaters disabled due to this error. Fix error and restart with M999.");
}

// 0x29ba8. M999 clears the error latches and the pending input message.
void q5_fatal_report(void) {
	q5_clear_heater_errors();
	Q5_COMMAND_QUEUE->fatal = 0;
	q5_output("info:Continue from fatal state");
}
