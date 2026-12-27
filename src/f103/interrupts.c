#include "interrupts.h"
#include "gpio.h"
#include "registers.h"
#include "services.h"

#define TICKS Q5_U32(0x2000ce74)
#define AIRCR Q5_U32(0xe000ed0c)

// 0x39644. Group is already positioned in the AIRCR field.
void q5_priority_group(uint32_t group) {
	AIRCR = 0x05fa0000 | group;
}

// 0x3964e. Config contains IRQ number, preemption priority, subpriority and enable.
void q5_nvic_init(const uint8_t *config) {
	unsigned irq = config[0];
	uint32_t mask = 1u << (irq & 31);
	if (!config[3]) {
		Q5_U32(0xe000e180 + 4 * (irq >> 5)) = mask;
		return;
	}
	unsigned bits = 7 - ((AIRCR >> 8) & 7);
	// With more than four bits, the original register shift produces zero.
	unsigned priority = bits <= 4 ? (unsigned)config[1] << (4 - bits) : 0;
	priority |= config[2] & (15u >> bits);
	Q5_U8(0xe000e400 + irq) = (uint8_t)(priority << 4);
	Q5_U32(0xe000e100 + 4 * (irq >> 5)) = mask;
}

void q5_vector_base(uint32_t base, uint32_t offset) {
	Q5_U32(0xe000ed08) = base | (offset & 0x1fffff80);
}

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

// 0x22608 and 0x22614. Queue code passes a local object in R0.
// The original neither stores nor restores an earlier interrupt mask.
void q5_enter_critical(void *guard, int skip) {
	(void)guard;
	if (!skip)
		__asm__ volatile ("cpsid i" ::: "memory");
}

void q5_leave_critical(void) {
	q5_enable_interrupts();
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

static void callback_line(unsigned line) {
	q5_write_output(72, 1);
	uint32_t mask = 1u << line;
	if (q5_exti_pending(mask)) {
		q5_exti_clear(mask);
		uintptr_t target = Q5_U32(0x2000cb60 + 4*line);
		if (target)
			((void (*)(void))target)();
	}
}

void q5_exti0_irq(void) {
	callback_line(0);
}

void q5_exti4_irq(void) {
	callback_line(4);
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
