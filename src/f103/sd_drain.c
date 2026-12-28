#include "sd_drain.h"
#include "command.h"
#include "sd_print_state.h"
#include "sd_receiver_io.h"
#include "thermal_periodic.h"

enum DrainStop { DRAINED, RECORD_COMMAND, END_RECORDING };

// The previous command causes one more receive pass after motion stops.
// These return codes identify the comparison boundary inside this file.
__attribute__((used)) static enum DrainStop drain_loop(Q5Command *previous) {
	while (Q5_U32(0x20000ce0) || previous) {
		q5_receive_commands();
		previous = q5_peek_command();
		if (previous) {
			if (Q5_U8((uintptr_t)Q5_PRINT_STATE + 0x46e)) {
				// Stop before 0x10990 (M29) or 0x10ac4 (other commands).
				return (previous->fields & 2) && previous->m == 29 ? END_RECORDING : RECORD_COMMAND;
			}
			q5_dispatch_command(previous);
			q5_finish_command(previous);
		}
		q5_periodic_service();
	}
	return DRAINED;
}

// 0x10964. No command is fetched if the motion count starts at zero.
void q5_drain_commands(void) {
	drain_loop(NULL);
}

// 0x10994. A fresh comparison frame supplies the pending command.
// Both paths echo it here before the ordinary completion echo.
__attribute__((used)) static enum DrainStop drain_after_record(Q5Command *command) {
	q5_echo_command(command);
	q5_finish_command(command);
	q5_periodic_service();
	return drain_loop(command);
}
