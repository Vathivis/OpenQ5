#ifndef OPENQ5_NATIVE_SERIAL_H
#define OPENQ5_NATIVE_SERIAL_H

#include <stdint.h>

void q5_usart3_irq(void);
void q5_rx_start(void);
int q5_rx_take(void);
unsigned q5_rx_period_time(void);
unsigned q5_rx_count(void);
unsigned q5_rx_errors(void);
unsigned q5_rx_drops(void);

static inline void mask_irqs(void) {
	__asm volatile ("cpsid i" ::: "memory");
}

static inline void unmask_irqs(void) {
	__asm volatile ("cpsie i\n isb" ::: "memory");
}

#endif
