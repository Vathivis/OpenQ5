#ifndef OPENQ5_INTERRUPTS_H
#define OPENQ5_INTERRUPTS_H

#include <stdint.h>

void q5_priority_group(uint32_t group);
void q5_nvic_init(const uint8_t *config);
void q5_vector_base(uint32_t base, uint32_t offset);
int q5_exti_pending(uint32_t mask);
void q5_exti_clear(uint32_t mask);
void q5_enable_interrupts(void);
void q5_enter_critical(void *guard, int skip);
void q5_leave_critical(void);
void q5_exti0_irq(void);
void q5_exti1_irq(void);
void q5_exti2_irq(void);
void q5_exti3_irq(void);
void q5_exti4_irq(void);
void q5_exti9_5_irq(void);
void q5_exti15_10_irq(void);
uint32_t q5_millis(void);
uint32_t q5_tick_count(void);
uint32_t q5_tick_difference(uint32_t now, uint32_t previous);
void q5_systick_irq(void);
void q5_watchdog_reload(void);

#endif
