// USART3 can receive a new byte every 87 us. An ADC scan or display
// update takes longer. Collect bytes and line errors during that work.
#include "serial.h"
#include "firmware.h"

#define USART3 0x40004800u
#define SR REG16(USART3)
#define DR REG16(USART3 + 4)
#define CR1 REG16(USART3 + 12)
#define NVIC_ISER1 REG32(0xe000e104)
#define NVIC_IPR39 (*(volatile uint8_t *)0xe000e427u)

enum { RX_COUNT = 256, RX_MASK = RX_COUNT-1 };
static volatile uint16_t fifo[RX_COUNT];
static volatile unsigned head, tail, overflow, received, errors, dropped, period_time;

void q5_usart3_irq(void) {
	unsigned status = SR;
	if (!(status & (BIT(5) | 15)))
		return;
	unsigned ch = DR & 255;
	++received;
	if (status & 15)
		++errors;
	unsigned next = (head+1) & RX_MASK;
	if (next == tail || overflow) {
		overflow = 1;
		++dropped;
		return;
	}
	// Record arrival at the receiver. A busy sensor or display loop must
	// not make a queued bench heartbeat fresh when it is finally read.
	if (ch == '.' && !(status & 15))
		period_time = REG32(0xe000e018);
	fifo[head] = ch | ((status & 15) << 8);
	head = next;
}

void q5_rx_start(void) {
	// F103 high-density USART3 is external interrupt 39. The monitor
	// uses polling and disables the NVIC again at every handoff.
	NVIC_IPR39 = 0x80;
	NVIC_ISER1 = BIT(7);
	CR1 = BIT(13) | BIT(5) | BIT(3) | BIT(2);
	__asm volatile ("dsb" ::: "memory");
	unmask_irqs();
}

int q5_rx_take(void) {
	int value = -1;
	mask_irqs();
	// Service a pending hardware byte before returning to slow work.
	// Only one consumer touches the UART at a time.
	if (head == tail)
		q5_usart3_irq();
	if (overflow) {
		// Invalidate the entire overrun and discard any suffix until
		// a fresh line boundary. Never dispatch a truncated command.
		tail = head;
		overflow = 0;
		value = 0x100;
	} else if (head != tail) {
		value = fifo[tail];
		tail = (tail+1) & RX_MASK;
	}
	unmask_irqs();
	return value;
}

unsigned q5_rx_period_time(void) {
	return period_time;
}

unsigned q5_rx_count(void) {
	return received;
}

unsigned q5_rx_errors(void) {
	return errors;
}

unsigned q5_rx_drops(void) {
	return dropped;
}
