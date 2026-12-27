#include "timer_setup.h"
#include "clocks.h"
#include "interrupts.h"
#include "pwm.h"
#include "timers.h"

static void start(uintptr_t base, uint32_t clock, uint16_t prescaler, uint16_t period,
		uint8_t irq, uint8_t priority, uint8_t subpriority) {
	const Q5TimeBase timing = {.prescaler = prescaler, .period = period};
	const uint8_t interrupt[] = {irq, priority, subpriority, 1};
	q5_apb1_clock(clock, 1);
	q5_timer_configure(base, &timing);
	q5_timer_interrupt_clear(base, 1);
	q5_timer_interrupt_enable(base, 1, 1);
	q5_timer_enable(base, 1);
	q5_nvic_init(interrupt);
}

// 0x2a24c. Stepper timer initial interval.
void q5_init_tim2(void) {
	start(0x40000000, 1, 7199, 4, 28, 0, 1);
}

// 0x2a2ba. PWM and ADC service.
void q5_init_tim4(void) {
	start(0x40000800, 4, 100, 208, 30, 1, 2);
}

// 0x2a324
void q5_init_tim5(void) {
	start(0x40000c00, 8, 7199, 39, 50, 0, 1);
}

// 0x2a38e. This entry and the final branch to 0x2a390 simply return.
void q5_timer_setup_hook(void) {
}

// 0x0efc4
void q5_init_timers(void) {
	q5_init_tim2();
	q5_timer_setup_hook();
	q5_init_tim4();
	q5_init_tim5();
}
