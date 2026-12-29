#include "command.h"
#ifdef OPENQ5_STOP_GUARD
#include "simulated_stop.h"
#endif
#include "command_io.h"
#include "interrupts.h"
#include "report.h"
#include "state.h"
#include "thermal_periodic.h"
#include "travel.h"
#ifdef OPENQ5_INSPECT_JOB
#include "card_job.h"

static int inspection_command(const Q5Command *command) {
	// File input cannot start another job or override the operator.
	if (command->from_script)
		return 0;
	switch (command->m) {
	case 20: case 21: case 22: case 23: case 24:
	case 25: case 27: case 32:
		return 1;
	default:
		return 0;
	}
}
#endif

// 0x14a30. The communication test mode ignores G and M commands except
// M111, which changes the debug flags. An ignored command still counts as activity.
void q5_dispatch_command(Q5Command *command) {
	uint8_t debug = Q5_DEBUG;
	uint16_t fields = command->fields;
#ifdef OPENQ5_STOP_GUARD
	if ((fields & 2) && (command->m == 81 || command->m == 112)) {
		openq5_request_stop();
		openq5_finish_stop();
		return;
	}
	if (openq5_stopped()) {
		int report = (fields & (2 | 4 | 512)) == 2;
		// A move may have stopped before its planned endpoint.
		if (report && command->m == 114) {
			q5_error_line("Position unknown after stop");
			return;
		}
		if (!report || (command->m != 105 && command->m != 115)) {
			q5_error_line("Stopped. Reset required");
			return;
		}
	}
#endif
#ifdef OPENQ5_COLD_START
#ifdef OPENQ5_INSPECT_JOB
	if ((fields & 2) && (command->m == 81 || command->m == 112)) {
		openq5_finish_inspection(1);
		return;
	}
	if ((fields & (2 | 4 | 512)) == 2 && inspection_command(command)) {
		q5_dispatch_m(command);
		return;
	}
#endif
	// This executable is only for a cold, read-only status check.
	if ((fields & (2 | 4 | 512)) != 2 ||
			(command->m != 105 && command->m != 114 && command->m != 115)) {
		q5_error_line("Cold test only");
		return;
	}
#endif
	if (debug & 16) {
		if ((fields & 4) || ((fields & 2) && command->m != 111)) {
			Q5_U32(0x20000cc4) = q5_millis();
			return;
		}
	} else if (fields & 4) {
		q5_dispatch_g(command);
		return;
	}
	if (fields & 2) {
		q5_dispatch_m(command);
	} else if (fields & 512) {
		// The original contains the same wait loop here and at 0x10860.
		q5_wait_motion();
		q5_select_extruder(command->tool);
	} else if (debug & 4) {
		q5_print_text("Unknown command:");
		q5_print_command(command);
	}
}
