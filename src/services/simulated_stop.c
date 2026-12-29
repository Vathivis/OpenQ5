// Separate emulator experiment. The register choices apply only to
// the simulated one-tool Q5 with its bed enabled. No board target.
#include "simulated_stop.h"
#include "card_job.h"
#ifdef OPENQ5_SIMULATED_BOARD
#include "display_home.h"
#include "display_menu.h"
#endif
#include "limits.h"
#include "report.h"
#include "step_queue.h"

void openq5_stop_init(void) {
	OPENQ5_STOP->stopped = 0;
	OPENQ5_STOP->handled = 0;
	OPENQ5_STOP->length = 0;
	OPENQ5_STOP->comment = 0;
	OPENQ5_STOP->samples_ready = 0;
	OPENQ5_STOP->samples_changed = 0;
	OPENQ5_STOP->sensor_fault = 0;
}

void openq5_drop_heater_outputs(void) {
	// TIM4 may start a new cycle between any two stores. Remove both
	// requests before clearing the latched values and the actual pins.
	Q5_U8(Q5_DUTY) = 0;
	Q5_U8(Q5_DUTY + 1) = 0;
	Q5_U8(0x2000cc50) = 0;
	Q5_U8(0x2000cc51) = 0;
	Q5_U32(0x40011014) = 8;
	Q5_U32(0x40010814) = 1;
	Q5_U32(Q5_EXTRUDERS + 0x30 + 12) = 0;
	Q5_U32(Q5_BED + 12) = 0;
}

void openq5_request_stop(void) {
	// This part may run inside USART3. No serial output, storage,
	// waiting for motion or use of the current command slot here.
	OPENQ5_STOP->stopped = 1;
	openq5_drop_heater_outputs();
}

static unsigned spaces(const uint8_t *s, unsigned i, unsigned n) {
	while (i < n && (s[i] == ' ' || s[i] == '\t'))
		++i;
	return i;
}

static int is_stop(const uint8_t *s, unsigned n) {
	unsigned i = spaces(s, 0, n);
	if (i < n && (s[i] == 'N' || s[i] == 'n')) {
		unsigned first = ++i;
		while (i < n && s[i] >= '0' && s[i] <= '9')
			++i;
		if (i == first)
			return 0;
		i = spaces(s, i, n);
	}
	if (i == n || (s[i] != 'M' && s[i] != 'm'))
		return 0;
	i = spaces(s, i+1, n);
	unsigned code = 0;
	while (i < n && s[i] >= '0' && s[i] <= '9') {
		code = 10*code+s[i++]-'0';
		if (code > 112)
			return 0;
	}
	return (code == 112 || code == 81) &&
		(i == n || s[i] == ' ' || s[i] == '\t' || s[i] == ';' || s[i] == '*');
}

void openq5_stop_input(uint8_t value) {
	// The command parser can be blocked inside M109, M190 or M303.
	// Observe a complete primary UART line even when its queue is full.
	unsigned n = OPENQ5_STOP->length;
	if (!value || value == '\r' || value == '\n' || (value == ':' && !OPENQ5_STOP->comment)) {
		if (is_stop(OPENQ5_STOP->line, n))
			openq5_request_stop();
		OPENQ5_STOP->length = 0;
		OPENQ5_STOP->comment = 0;
	} else if (value == ';') {
		OPENQ5_STOP->comment = 1;
	} else if (!OPENQ5_STOP->comment && n < sizeof(OPENQ5_STOP->line)) {
		OPENQ5_STOP->line[n] = value;
		OPENQ5_STOP->length = n+1;
	}
}

void openq5_finish_stop(void) {
	// The foreground owns the motion queue and open file. It cannot
	// resume an interrupted move. Require a reset to leave this state.
	openq5_drop_heater_outputs();
	if (OPENQ5_STOP->handled)
		return;
	OPENQ5_STOP->handled = 1;
	STEP_COUNT = 0;
	STEP_PENDING = 0;
	step_release();
	Q5_U8(Q5_MOTION + 0x110) &= 0xef;
	for (unsigned i = 0; i < 3; ++i)
		step_level(i, 0);
	q5_clear_extruder_step();
	q5_clear_heater_targets();
	static const uint8_t enables[] = {49, 13, 34};
	for (unsigned i = 0; i < 3; ++i)
		q5_pin_write(enables[i], !Q5_U8(Q5_CONFIG + 0xf9 + i));
	q5_disable_extruders();
	Q5_MOTION_FLAGS |= 1;
	Q5_DEBUG |= 8;
	if (!openq5_abort_print(Q5_PRINT_STATE))
		q5_error_line("Stop could not close file");
	Q5_PRINT_STATE->recording = 0;
	if (OPENQ5_STOP->sensor_fault)
		q5_error_line(OPENQ5_STOP->sensor_fault == 2 ?
			"PID Autotune sensor out of range" : "Heater sensor out of range");
	q5_error_line("Stopped. Reset required");
#ifdef OPENQ5_SIMULATED_BOARD
	if (Q5_U8(Q5_MENU_ID) == 1)
		q5_home_message();
#endif
}
