#ifndef OPENQ5_STEP_PINS_H
#define OPENQ5_STEP_PINS_H

#include "gpio.h"
#include "state.h"

void q5_babystep(void);
void q5_disable_interrupts(void);

static inline void step_enable(unsigned axis) {
	static const uint8_t pins[] = {49, 13, 34};
	q5_pin_write(pins[axis], Q5_U8(Q5_CONFIG + 0xf9 + axis));
	(void)Q5_U8(Q5_CONFIG + 0x121 + axis);
}

static inline unsigned direction_pin(unsigned axis) {
	static const uint8_t pins[] = {51, 35, 30};
	return pins[axis];
}

static inline int direction_level(unsigned axis, int forward) {
	int inverted = (int8_t)Q5_U8(Q5_CONFIG + 0x76 + axis);
	return forward ? !inverted : inverted;
}

static inline void step_direction(unsigned axis, int forward) {
	q5_pin_write(direction_pin(axis), direction_level(axis, forward));
	if (Q5_U8(Q5_CONFIG + 0x121 + axis) == 1)
		q5_pin_write(UINT32_MAX, direction_level(axis, forward));
}

static inline void step_level(unsigned axis, unsigned level) {
	static const uintptr_t outputs[] = {0x4223018c, 0x42230180, 0x42218194};
	Q5_U32(outputs[axis]) = level;
	if (Q5_U8(Q5_CONFIG + 0x121 + axis) == 1)
		q5_pin_write(UINT32_MAX, level);
}

// Stock uses a volatile local for the inner delay, down through zero.
static inline void step_delay(uint32_t count) {
	volatile uint32_t delay = 0;
	if (count == UINT32_MAX)
		return;
	while (count--) {
		delay = 5;
		while (delay--)
			;
	}
}

#endif
