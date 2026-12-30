// Reuse the board startup and shutdown paths validated on the same Q5.
// Keep the original diagnostic translation unit and USB1 monitor unchanged.
#define diag_main diag02_main
#include "../../diagnostic/f103/board.c"
#undef diag_main
#include "firmware.h"
#ifdef OPENQ5_CONTROLLER
#include "controller.h"
#endif
#include "serial.h"
#ifdef OPENQ5_TIMED
#include "timing.h"
#endif

_Noreturn void diag_main(void);

static Q5State app;
static unsigned previous, fraction, touch_time, thermal_time;
static unsigned length, rejected, received;
static char line[160];

int usb_safe(void) {
	return inhibited();
}

void usb_send(const char *text) {
	send(text);
}

void q5_line(const char *text) {
	send(text);
	send("\r\n");
#if OPENQ5_REVISION >= 7
	q5_timing_io(&app);
#endif
}

int q5_equal(const char *a, const char *b) {
	return matches(a, b);
}

int q5_ready(Q5State *state) {
	if (state->stopped || !inhibited() || !diag_panel_present())
		return 0;
	q5_sense(state);
	return state->io.temperature[0] != INVALID_TEMP && state->io.temperature[1] != INVALID_TEMP;
}

void q5_stop(Q5State *state) {
#ifdef OPENQ5_CONTROLLER
	q5_sim_stop();
#endif
#ifdef OPENQ5_TIMED
	q5_timing_cancel();
#endif
	mask_irqs();
	if (!diag_inhibit())
		diag_fault();
	// diag_inhibit gates peripheral clocks. The locked application uses
	// only the diagnostic peripherals. Restore them before reporting.
	APB2 |= BIT(9);
	APB1 |= BIT(18) | BIT(14);
	AHB |= BIT(8);
	state->stopped = 1;
	unmask_irqs();
}

static void dispatch(void) {
	if (!inhibited())
		diag_fault();
	if (matches(line, "Q5?")) {
		usb_hello(app.slot);
	} else if (matches(line, "Q5ENTER")) {
#ifdef OPENQ5_CONTROLLER
		q5_sim_stop();
#endif
#ifdef OPENQ5_TIMED
		q5_timing_cancel();
#endif
		mask_irqs();
		if (!diag_inhibit())
			diag_fault();
		usb_jump(BOOT);
	} else if (*line == '!') {
#ifdef OPENQ5_TIMED
		if (q5_timing_busy()) {
			q5_line("ERR TIMING");
			return;
		}
#endif
		if (app.stopped) {
			q5_line("ERR STOP");
			return;
		}
		if (app.trial && !q5_ready(&app)) {
			q5_line("ERR NOT READY");
			return;
		}
		mask_irqs();
		usb_request(line, length, app.slot);
		unmask_irqs();
		app.trial = ((const Header *)app.slot)->state != CONFIRMED;
	} else {
		q5_request(&app, line);
	}
}

static void input(unsigned byte, unsigned now) {
	unsigned c = byte & 255;
	received = now;
	if (byte >> 8)
		rejected = 1;
	if (c == '\n' || c == '\r') {
		if (rejected) {
			q5_line("ERR LINE");
		} else if (length) {
			line[length] = 0;
			dispatch();
		}
		length = rejected = 0;
	} else if (c < 32 || c > 126 || length == sizeof(line)-1) {
		rejected = 1;
	} else if (!rejected) {
		line[length++] = c;
	}
}

static void service(unsigned now) {
#ifdef OPENQ5_TIMED
	if (q5_timing_busy())
		q5_timing_service(&app);
#endif
	unsigned elapsed = (previous-now) & 0xffffff;
	previous = now;
	fraction += elapsed;
	touch_time += elapsed;
	thermal_time += elapsed;
	if (fraction >= 1000000) {
		app.io.seconds += fraction/1000000;
		fraction %= 1000000;
		diag_time(&app.io);
		if (app.io.seconds >= 3 && !app.trial && !app.stopped && matches(app.io.card.status, "NOT SCANNED")) {
#if OPENQ5_REVISION >= 7
			if (!q5_timing_busy())
#endif
				q5_card(&app);
		}
	}
	if (thermal_time >= 250000) {
		thermal_time %= 250000;
#if OPENQ5_REVISION >= 7
		// TIM2 already has a faster sampling schedule. A second full
		// conversion here would delay the next scheduled measurement.
		if (!q5_timing_busy())
			q5_sense(&app);
#else
		q5_sense(&app);
#endif
		diag_history(&app.io);
	}
	if (touch_time >= 40000) {
		touch_time %= 40000;
		q5_switches(&app);
		if (diag_panel_present()) {
			diag_touch(&app.io);
			q5_ui_touch(&app);
			q5_ui_update(&app);
		}
	}
#ifdef OPENQ5_CONTROLLER
	q5_sim_service(&app);
#endif
}

_Noreturn void diag_main(void) {
	start_clock();
	app.slot = REG32(0xe000ed08)-PREFIX;
	if (app.slot != SLOT_A && app.slot != SLOT_B)
		diag_fault();
	const Header *image = (const Header *)app.slot;
	app.sequence = image->sequence;
	app.trial = image->state != CONFIRMED;
	diag_sensors_start();
	REG32(0xe000e014) = 0xffffff;
	REG32(0xe000e018) = 0;
	REG32(0xe000e010) = 1;
	app.io.card.status = "NOT SCANNED";
	app.profile = (Q5Profile){10, 0, "DEFAULT"};
	q5_adc_start();
	q5_sense(&app);
	diag_history(&app.io);
	q5_switches(&app);
	diag_time(&app.io);
	q5_ui_start(&app);
	if (diag_panel_present())
		diag_touch(&app.io);
	serial_start();
	q5_rx_start();
	if (!inhibited())
		diag_fault();
	previous = received = REG32(0xe000e018);
	q5_line(Q5_ID);
	q5_line(Q5_LOCKS);
	usb_hello(app.slot);
	for (;;) {
		int byte = q5_rx_take();
		unsigned now = REG32(0xe000e018);
		if (byte >= 0) {
			input(byte, now);
			continue;
		}
		if (!inhibited())
			diag_fault();
		// Defer display work inside a line. Timed runs must still read
		// their sensors while waiting for the next byte.
		if (length || rejected) {
			if (((received-now) & 0xffffff) < 30000) {
#if OPENQ5_REVISION >= 7
				q5_timing_io(&app);
#endif
				continue;
			}
			rejected = 1;
			length = 0;
		}
		service(now);
	}
}
