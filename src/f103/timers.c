/* STM32F103 timer register accesses recovered from Q5 2.5. */
#include "timers.h"
#ifdef OPENQ5_STOP_GUARD
#include "simulated_stop.h"
#endif
#include "services.h"
#include "thermal_pwm.h"
#include "registers.h"

enum {
	CONTROL = 0, ENABLE = 0x0c, STATUS = 0x10, EVENT = 0x14,
	MODE12 = 0x18, MODE34 = 0x1c, PRESCALER = 0x28, RELOAD = 0x2c, BREAK = 0x44
};

static void toggle(uintptr_t address, uint16_t bits, int enable) {
	uint16_t value = Q5_U16(address);
	Q5_U16(address) = enable ? value | bits : value & ~bits;
}

void q5_timer_enable(uintptr_t base, int enable) {
	toggle(base + CONTROL, 1, enable);
}

void q5_timer_main_output(uintptr_t base, int enable) {
	toggle(base + BREAK, 0x8000, enable);
}

void q5_timer_interrupt_enable(uintptr_t base, uint16_t mask, int enable) {
	toggle(base + ENABLE, mask, enable);
}

void q5_timer_prescaler(uintptr_t base, uint16_t divider, uint16_t event) {
	Q5_U16(base + PRESCALER) = divider;
	Q5_U16(base + EVENT) = event;
}

void q5_timer_period_preload(uintptr_t base, int enable) {
	toggle(base + CONTROL, 0x80, enable);
}

// The second parameter contains the bit value (0 or 8), not a Boolean.
static void preload(uintptr_t address, uint16_t mode, unsigned shift) {
	uint16_t value = Q5_U16(address);
	Q5_U16(address) = (value & ~(8u << shift)) | ((uint32_t)mode << shift);
}

void q5_timer_preload_1(uintptr_t base, uint16_t mode) {
	preload(base + MODE12, mode, 0);
}

void q5_timer_preload_2(uintptr_t base, uint16_t mode) {
	preload(base + MODE12, mode, 8);
}

void q5_timer_preload_3(uintptr_t base, uint16_t mode) {
	preload(base + MODE34, mode, 0);
}

void q5_timer_preload_4(uintptr_t base, uint16_t mode) {
	preload(base + MODE34, mode, 8);
}

// 0x4d8b6. The two masks are tested independently even for multiple bits.
int q5_timer_interrupt_pending(uintptr_t base, uint16_t mask) {
	uint16_t status = Q5_U16(base + STATUS);
	uint16_t enabled = Q5_U16(base + ENABLE);
	return (status & mask) && (enabled & mask);
}

void q5_timer_interrupt_clear(uintptr_t base, uint16_t mask) {
	Q5_U16(base + STATUS) = ~mask;
}

// 0x2a700. Preserve the 32-bit multiplication and 16-bit divisor in the
// stock conversion. The Cortex-M3 in the comparison has DIV_0_TRP clear.
uint16_t q5_timer_set_interval(Q5Timer *timer, uint32_t microseconds) {
	uint16_t divider = 1, period = 1;
	if (microseconds) {
		uint32_t ticks = microseconds * 72u;
		divider = ticks / 65535u + 1;
		period = divider ? (ticks + divider / 2u) / divider : 0;
	}
	timer->divider = divider;
	q5_timer_prescaler(timer->base, divider, 0);
	timer->period = period;
	Q5_U16(timer->base + RELOAD) = period;
	return period;
}

static int acknowledge_update(uintptr_t base) {
	if (!q5_timer_interrupt_pending(base, 1))
		return 0;
	q5_timer_interrupt_clear(base, 1);
	return 1;
}

void q5_tim2_irq(void) {
#ifdef OPENQ5_COLD_START
	acknowledge_update(0x40000000);
#elif defined(OPENQ5_STOP_GUARD)
	if (acknowledge_update(0x40000000) && !openq5_stopped())
		q5_stepper_timer();
#else
	if (acknowledge_update(0x40000000))
		q5_stepper_timer();
#endif
}

void q5_tim3_irq(void) {
	acknowledge_update(0x40000400);
}

void q5_tim4_irq(void) {
	if (acknowledge_update(0x40000800))
		q5_pwm_and_adc();
}

void q5_tim5_irq(void) {
	acknowledge_update(0x40000c00);
}

void q5_tim6_irq(void) {
	acknowledge_update(0x40001000);
}

void q5_tim7_irq(void) {
	acknowledge_update(0x40001400);
}
