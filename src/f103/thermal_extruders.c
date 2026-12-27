#include "thermal_extruders.h"
#include "thermal_adc.h"
#include "thermal_channels.h"
#include "gpio.h"
#include "interrupts.h"
#include "state.h"

#define TOOLS ((int8_t)Q5_U8(Q5_CONFIG + 0x74))
#define TOOL(i) (Q5_EXTRUDERS + Q5_EXTRUDER_BYTES*(i))
#define ACTIVE Q5_U32(Q5_HEATERS + 0x24)
#define ENABLE_PIN(tool) ((int8_t)Q5_U8((tool) + 0x14))
#define ENABLE_LEVEL(tool) Q5_U8((tool) + 0x15)

enum { STEP_PIN = 17, DIRECTION_PIN = 26, ENABLE_PIN_0 = 29 };

// 0x2f858. Select the first tool, disable each driver, deselect both
// digital sensors when present, then start acquisition.
void q5_init_extruders(void) {
	ACTIVE = Q5_EXTRUDERS;
	if (TOOLS > 0) {
		q5_pin_mode(DIRECTION_PIN, 1);
		q5_pin_mode(STEP_PIN, 1);
	}
	for (int i = 0; i < TOOLS; ++i) {
		uintptr_t tool = TOOL(i);
		int pin = ENABLE_PIN(tool);
		if (pin >= 0) {
			q5_pin_mode(pin, 1);
			q5_pin_write(ENABLE_PIN(tool), !ENABLE_LEVEL(tool));
		}
		Q5_U32(tool + 0x40) = q5_millis();
		uint8_t sensor = Q5_U8(tool + 0x31);
		if (sensor == 101 || sensor == 102) {
			Q5_U32(0x42230194) = 1;
			Q5_U32(0x42230198) = 1;
		}
	}
	q5_pin_mode(58, 1);
	q5_pin_write(58, 0);
	if (Q5_U8(Q5_CONFIG + 0x75) == 1)
		q5_heater_integral_limits(Q5_BED);
	q5_init_adc_history();
}

// With one tool the board pins are fixed. Stock passes -1 for the
// unassigned pins of tool 1, and skips other tool numbers entirely.
static int selected(void) {
	if (TOOLS == 1)
		return 0;
	uint8_t number = Q5_U8(ACTIVE);
	return number <= 1 && number < TOOLS ? number : -1;
}

static void step(unsigned level) {
	int number = selected();
	if (number >= 0)
		q5_pin_write(number ? UINT32_MAX : STEP_PIN, level);
}

// 0x2ffe4
void q5_set_extruder_step(void) {
	step(1);
}

// 0x30024
void q5_clear_extruder_step(void) {
	step(0);
}

// 0x30066
void q5_extruder_direction(int forward) {
	int number = selected();
	if (number >= 0) {
		int invert = (int8_t)Q5_U8(Q5_CONFIG + 0x79 + number);
		q5_pin_write(number ? UINT32_MAX : DIRECTION_PIN, forward ? !invert : invert);
	}
}

// 0x300de
void q5_enable_extruder(void) {
	if (TOOLS == 1) {
		q5_pin_write(ENABLE_PIN_0, Q5_U8(Q5_CONFIG + 0xfc));
	} else if (TOOLS >= 1) {
		uintptr_t tool = ACTIVE;
		int pin = ENABLE_PIN(tool);
		if (pin >= 0)
			q5_write_output(pin, ENABLE_LEVEL(tool));
	}
}

// 0x30114
void q5_disable_extruders(void) {
	for (int i = 0; i < TOOLS; ++i) {
		int pin = ENABLE_PIN(TOOL(i));
		if (pin >= 0)
			q5_pin_write(pin, !ENABLE_LEVEL(TOOL(i)));
	}
}

// 0x2f66c. The negative target is the saved value for wait_hotends.
void q5_suspend_extruders(void) {
	q5_disable_extruders();
	for (int i = 0; i < TOOLS; ++i) {
		uintptr_t target = TOOL(i) + 0x3c;
		float temperature = Q5_F32(target);
		if (0 < temperature)
			Q5_F32(target) = -temperature;
	}
}
