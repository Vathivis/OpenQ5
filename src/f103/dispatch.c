#include "command.h"
#include "command_io.h"
#include "interrupts.h"
#include "report.h"
#include "state.h"
#include "thermal_periodic.h"
#include "travel.h"

// 0x14a30. The communication test mode ignores G and M commands except
// M111, which changes the debug flags. An ignored command still counts as activity.
void q5_dispatch_command(Q5Command *command) {
	uint8_t debug = Q5_DEBUG;
	uint16_t fields = command->fields;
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
