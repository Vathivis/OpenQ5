#include "thermal_periodic.h"
#ifdef OPENQ5_STOP_GUARD
#include "simulated_stop.h"
#endif
#include "thermal_periodic_io.h"
#include "thermal_control.h"
#include "thermal_extruders.h"
#include "thermal_report.h"
#include "thermal_targets.h"
#include "display_dialog.h"
#include "display_navigation.h"
#include "display_pointer.h"
#include "display_start.h"
#include "display_titles.h"
#include "gpio.h"
#include "interrupts.h"
#include "report.h"
#include "sd_receiver_io.h"
#include "state.h"

#define MOVES Q5_U32(0x20000ce0)
#define LAST_ACTIVE Q5_U32(0x20000cc4)
#define IDLE_TIMEOUT Q5_U32(0x20000cc8)
#define IDLE_FLAGS Q5_U8(Q5_MOTION + 0x10d)
#define LAST_BUSY Q5_U32(0x20002890)
#define BUSY_INTERVAL Q5_U32(0x20002894)
#define TOUCH_COUNT Q5_U8(0x20001cd9)
#define REPORT_COUNT Q5_U8(0x200028b5)
#define AUTO_REPORT Q5_U8(0x2000ce85)
#define HEATER_DUE Q5_U8(0x2000ce86)
#define WAKE_DUE Q5_U8(0x2000ce88)
#define SLEEP_ENABLED Q5_U8(0x2000a41a)
#define SLEEP_DELAY Q5_U32(0x2000a41c)
#define SLEEP_ELAPSED Q5_U32(0x2000cbd4)
#define ASLEEP Q5_U8(0x2000cbad)
#define DISPLAY_PORT 0x40011400u
#define DISPLAY_MASK 0x2000u

// 0x18c68. Stock only clears this byte when it was set.
void q5_clear_service_flag(void) {
	if (Q5_U8(Q5_MOTION + 0x113))
		Q5_U8(Q5_MOTION + 0x113) = 0;
}

// 0x2283e
void q5_wake_display(void) {
	q5_gui_init();
	q5_text_encoding_default();
	q5_menu_defaults();
	q5_menu_clear();
	++Q5_U8(0x2000c1f2);
	q5_menu_back();
	q5_gpio_set(DISPLAY_PORT, DISPLAY_MASK);
}

// 0x26ed0. State 0 or a zero interval resets the timer without a report.
void q5_report_busy(int state) {
	uint32_t now = q5_millis();
	if (state && BUSY_INTERVAL) {
		if (now - LAST_BUSY < BUSY_INTERVAL)
			return;
		if (state == 2)
			q5_output("busy:paused for user interaction");
		else if (state == 3)
			q5_output("busy:heating");
		else
			q5_output("busy:processing");
	}
	LAST_BUSY = now;
}

static void display_power(void) {
	if (SLEEP_ENABLED != 1)
		return;
	uint32_t elapsed = SLEEP_ELAPSED;
	if (elapsed >= SLEEP_DELAY) {
		SLEEP_ELAPSED = elapsed - SLEEP_DELAY;
		ASLEEP = 1;
		q5_gpio_clear(DISPLAY_PORT, DISPLAY_MASK);
	}
	if (WAKE_DUE == 1) {
		ASLEEP = 0;
		WAKE_DUE = 0;
		q5_wake_display();
	}
}

// 0x107b0 and the inlined copy at 0x1088c.
void q5_periodic_service(void) {
	display_power();
	uint8_t count = TOUCH_COUNT + 1;
	TOUCH_COUNT = count;
	if (count >= 100) {
		TOUCH_COUNT = count - 100;
		q5_touch_map();
	}
	q5_clear_service_flag();
	if (!HEATER_DUE)
		return;
	HEATER_DUE = 0;
	q5_manage_heaters();
	if (--REPORT_COUNT == 0) {
		if (AUTO_REPORT)
			q5_periodic_temperature_report();
		REPORT_COUNT = 5;
		q5_refresh_screen();
	}
	q5_touch_map();
	q5_gui_pump();
	q5_transfer_poll();
}

// 0x10860. A pending movement keeps the receiver, UI and watchdog active.
void q5_wait_motion(void) {
	while (MOVES) {
#ifdef OPENQ5_STOP_GUARD
		if (openq5_stopped())
			return;
#endif
		q5_receive_commands();
		q5_periodic_service();
		q5_report_busy(1);
		q5_touch_map();
		q5_gui_pump();
		q5_watchdog_reload();
	}
}

static void disable_axis(unsigned index, unsigned pin) {
	q5_pin_write(pin, !Q5_U8(Q5_CONFIG + 0xf9 + index));
	(void)Q5_U8(Q5_CONFIG + 0x121 + index);
}

// 0x16b18. An idle timeout disables each axis and turns off every target.
// The timeout latch prevents repeated actions during the same idle period.
void q5_idle_service(void) {
	q5_periodic_service();
	uint32_t now = q5_millis();
	if (MOVES || (Q5_U8(Q5_MOTION + 0x110) & 4)) {
		LAST_ACTIVE = now;
		return;
	}
	uint32_t timeout = IDLE_TIMEOUT;
	if (!timeout || now - LAST_ACTIVE <= timeout) {
		IDLE_FLAGS &= ~8;
		return;
	}
	if (IDLE_FLAGS & 8)
		return;
	Q5_MOTION_FLAGS |= 1;
	disable_axis(0, 49);
	disable_axis(1, 13);
	disable_axis(2, 34);
	q5_disable_extruders();
	for (int i = 0; i < (int8_t)Q5_U8(Q5_CONFIG + 0x74); ++i)
		q5_set_hotend_target(0, i, 0, 0);
	q5_set_bed_target(0, 0);
	IDLE_FLAGS |= 8;
	q5_report_temperature(0);
}
