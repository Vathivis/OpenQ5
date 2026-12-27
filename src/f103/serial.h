#ifndef OPENQ5_SERIAL_H
#define OPENQ5_SERIAL_H

#include <stdint.h>

enum { Q5_RX_CAPACITY = 96 };

typedef struct {
	uint8_t bytes[Q5_RX_CAPACITY];
	volatile uint32_t head;
	volatile uint32_t tail;
} Q5ReceiveQueue;

typedef struct {
	uint32_t reserved[4];
	Q5ReceiveQueue *queue;
	uintptr_t uart;
} Q5Serial;

#define Q5_CONSOLE ((Q5Serial *)0x2000ba5c)

void q5_uart_enable(uintptr_t uart, int active);
void q5_uart_interrupt_enable(uintptr_t uart, uint16_t source, int active);
void q5_uart_dma_enable(uintptr_t uart, uint16_t mask, int active);
void q5_uart_write(uintptr_t uart, uint16_t data);
uint16_t q5_uart_read(uintptr_t uart);
int q5_uart_flag(uintptr_t uart, uint16_t mask);
void q5_uart_clear(uintptr_t uart, uint16_t mask);
int q5_uart_pending(uintptr_t uart, uint16_t source);
void q5_uart_clear_pending(uintptr_t uart, uint16_t source);
void q5_enqueue_text(Q5ReceiveQueue *queue, uint8_t byte);
unsigned q5_serial_available(Q5Serial *port);
int q5_serial_read(Q5Serial *port);
void q5_serial_discard(Q5Serial *port);
int q5_serial_byte(Q5Serial *port, uint8_t byte);
void q5_serial_receive(Q5Serial *port);
void q5_usart1_reset(void);
void q5_usart1_flush(void);
unsigned q5_usart1_available(void);
unsigned q5_usart1_read(uint8_t *destination, unsigned limit);
void q5_usart1_receive(void);
void q5_usart1_irq(void);
void q5_usart3_irq(void);

#endif
