#ifndef OPENQ5_TIMERS_H
#define OPENQ5_TIMERS_H

#include <stdint.h>

typedef struct {
	uint32_t reserved;
	uintptr_t base;
	uint16_t divider;
	uint16_t unknown;
	uint16_t period;
} Q5Timer;

void q5_timer_enable(uintptr_t base, int enable);
void q5_timer_main_output(uintptr_t base, int enable);
void q5_timer_interrupt_enable(uintptr_t base, uint16_t mask, int enable);
void q5_timer_prescaler(uintptr_t base, uint16_t divider, uint16_t event);
void q5_timer_period_preload(uintptr_t base, int enable);
void q5_timer_preload_1(uintptr_t base, uint16_t mode);
void q5_timer_preload_2(uintptr_t base, uint16_t mode);
void q5_timer_preload_3(uintptr_t base, uint16_t mode);
void q5_timer_preload_4(uintptr_t base, uint16_t mode);
int q5_timer_interrupt_pending(uintptr_t base, uint16_t mask);
void q5_timer_interrupt_clear(uintptr_t base, uint16_t mask);
uint16_t q5_timer_set_interval(Q5Timer *timer, uint32_t microseconds);
void q5_tim2_irq(void);
void q5_tim3_irq(void);
void q5_tim4_irq(void);
void q5_tim5_irq(void);
void q5_tim6_irq(void);
void q5_tim7_irq(void);

#endif
