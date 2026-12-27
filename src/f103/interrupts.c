#include "interrupts.h"
#include "registers.h"
#include "services.h"

#define TICKS Q5_U32(0x2000ce74)

int q5_exti_pending(uint32_t mask) {
	uint32_t enabled = Q5_U32(0x40010400);
	uint32_t pending = Q5_U32(0x40010414);
	return (enabled & mask) && (pending & mask);
}

void q5_exti_clear(uint32_t mask) {
	Q5_U32(0x40010414) = mask;
}

void q5_enable_interrupts(void) {
	__asm__ volatile ("cpsie i" ::: "memory");
}

static void service_line(uint32_t mask) {
	if (q5_exti_pending(mask)) {
		q5_exti_clear(mask);
		__asm__ volatile ("cpsid i" ::: "memory");
		if (mask == 2) {
			Q5_U8(0x2000ce87) = 1;
			Q5_U32(0x2000ce58) = 0;
		}
		q5_enable_interrupts();
	}
}

void q5_exti1_irq(void) {
	service_line(1u << 1);
}

void q5_exti2_irq(void) {
	service_line(1u << 2);
}

void q5_exti3_irq(void) {
	service_line(1u << 3);
}

void q5_exti9_5_irq(void) {
	service_line(1u << 5);
}

void q5_exti15_10_irq(void) {
	service_line(1u << 11);
}

// The two callers use separate entry points to read the same counter.
uint32_t q5_millis(void) {
	return TICKS;
}

uint32_t q5_tick_count(void) {
	return TICKS;
}

// 0x2a506. Stock omits one tick when the counter wraps.
uint32_t q5_tick_difference(uint32_t now, uint32_t previous) {
	return now >= previous ? now - previous : now + (UINT32_MAX - previous);
}

void q5_systick_irq(void) {
	++TICKS;
	++Q5_U32(0x2000ce3c);
	q5_systick_service();
}

void q5_watchdog_reload(void) {
	Q5_U32(0x40003000) = 0xaaaa;
}
