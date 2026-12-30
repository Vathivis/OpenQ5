// Compile the reviewed board routines in both images. Keep the sealed
// DIAG-02 translation unit unchanged, with its old main removed by the linker.
#define diag_main diag02_main
#include "../board.c"
#undef diag_main
#include "slots.h"

_Noreturn void diag_main(void);

int usb_safe(void) {
	return inhibited();
}

void usb_send(const char *text) {
	send(text);
}

static void dispatch(char *line, unsigned n, uint32_t slot) {
	if (!inhibited())
		diag_fault();
	if (matches(line, "Q5?")) {
		usb_hello(slot);
	} else if (line[0] == '!') {
		usb_request(line, n, slot);
#ifdef Q5_MONITOR
	} else if (matches(line, "Q5RUN") && slot) {
		usb_jump(slot+PREFIX);
	} else {
		send("ERR Q5\r\n");
#else
	} else if (matches(line, "Q5ENTER")) {
		usb_jump(BOOT);
	} else {
		report(line);
#endif
	}
}

static void receive_usb(unsigned sr, uint32_t slot) {
	static char input[544];
	static unsigned used, bad;
	unsigned ch = DR & 0xff;
	if (sr & 15)
		bad = 1;
	if (ch == '\n' || ch == '\r') {
		if (bad)
			send("ERR LINE\r\n");
		else if (used) {
			input[used] = 0;
			dispatch(input, used, slot);
		}
		used = bad = 0;
	} else if (ch < 32 || ch > 126 || used == sizeof(input)-1) {
		bad = 1;
	} else if (!bad) {
		input[used++] = ch;
	}
}

_Noreturn void diag_main(void) {
	start_clock();
#ifdef Q5_MONITOR
	// An SD install may have left these selects active. Do not start SPI.
	BSRR(GPIOB) = BIT(12);
	BSRR(GPIOA) = BIT(7);
	pin_mode(GPIOB, 12, 2);
	pin_mode(GPIOA, 7, 2);
	uint32_t slot = usb_active();
#else
	uint32_t slot = REG32(0xe000ed08)-PREFIX;
	if (slot != SLOT_A && slot != SLOT_B)
		diag_fault();
	diag_sensors_start();
#endif
	REG32(0xe000e014) = 0xffffff;
	REG32(0xe000e018) = 0;
	REG32(0xe000e010) = 1;
#ifndef Q5_MONITOR
	readings.card.status = "SD NOT CHECKED";
	const char *panel = diag_panel_start();
	diag_identify(&readings, panel);
	diag_inputs(&readings);
	diag_time(&readings);
	diag_temperatures(&readings);
	diag_history(&readings);
	if (diag_panel_present()) {
		diag_touch(&readings);
		diag_panel_update(&readings);
	}
#endif
	serial_start();
	if (!inhibited())
		diag_fault();
#ifndef Q5_MONITOR
	send(identity);
	send(status);
#endif
	usb_hello(slot);
#ifdef Q5_MONITOR
	unsigned last = REG32(0xe000e018), limit = 1800000;
#endif
	for (;;) {
		unsigned sr = SR;
		if (sr & (BIT(5) | 15u)) {
			receive_usb(sr, slot);
#ifdef Q5_MONITOR
			last = REG32(0xe000e018);
			limit = 12000000;
#endif
			continue;
		}
		if (!inhibited())
			diag_fault();
#ifdef Q5_MONITOR
		if (slot && ((last-REG32(0xe000e018)) & 0xffffff) >= limit)
			usb_jump(slot+PREFIX);
#else
		poll();
#endif
	}
}
