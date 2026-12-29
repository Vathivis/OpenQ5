#include "serial.h"
#ifdef OPENQ5_STOP_GUARD
#include "simulated_stop.h"
#endif
#include "gpio.h"
#include "registers.h"

enum {
	USART1 = 0x40013800, RX_READY = 0x20, TX_EMPTY = 0x80, RX_INTERRUPT = 0x525,
	DATA = 4, CONTROL1 = 12, CONTROL2 = 16, CONTROL3 = 20
};

static uintptr_t control(uintptr_t uart, uint16_t source) {
	unsigned index = (source >> 5) & 7;
	return uart + (index == 1 ? CONTROL1 : index == 2 ? CONTROL2 : CONTROL3);
}

void q5_uart_enable(uintptr_t uart, int active) {
	uint16_t value = Q5_U16(uart + CONTROL1);
	Q5_U16(uart + CONTROL1) = active ? value | 0x2000 : value & ~0x2000;
}

// 0x4f000 updates a whole word. The other control operations use halfwords.
void q5_uart_interrupt_enable(uintptr_t uart, uint16_t source, int active) {
	uintptr_t reg = control(uart, source);
	uint32_t bit = 1u << (source & 31);
	uint32_t value = Q5_U32(reg);
	Q5_U32(reg) = active ? value | bit : value & ~bit;
}

void q5_uart_dma_enable(uintptr_t uart, uint16_t mask, int active) {
	uint16_t value = Q5_U16(uart + CONTROL3);
	Q5_U16(uart + CONTROL3) = active ? value | mask : value & ~mask;
}

void q5_uart_write(uintptr_t uart, uint16_t data) {
	Q5_U16(uart + DATA) = data & 511;
}

uint16_t q5_uart_read(uintptr_t uart) {
	return Q5_U16(uart + DATA) & 511;
}

int q5_uart_flag(uintptr_t uart, uint16_t mask) {
	return (Q5_U16(uart) & mask) != 0;
}

void q5_uart_clear(uintptr_t uart, uint16_t mask) {
	Q5_U16(uart) = ~mask;
}

static uint16_t status_mask(uint16_t source) {
	unsigned index = source >> 8;
	return index < 16 ? 1u << index : 0;
}

int q5_uart_pending(uintptr_t uart, uint16_t source) {
	uint16_t enabled = Q5_U16(control(uart, source));
	uint16_t status = Q5_U16(uart);
	return (enabled & (1u << (source & 31))) && (status & status_mask(source));
}

void q5_uart_clear_pending(uintptr_t uart, uint16_t source) {
	q5_uart_clear(uart, status_mask(source));
}

// 0x4f5c0. Reserve one byte to distinguish an empty queue from a full one.
void q5_enqueue_text(Q5ReceiveQueue *queue, uint8_t byte) {
	unsigned head = queue->head;
	unsigned next = (head + 1) % Q5_RX_CAPACITY;
	if (next != queue->tail) {
		queue->bytes[head] = byte;
		queue->head = next;
	}
}

unsigned q5_serial_available(Q5Serial *port) {
	Q5ReceiveQueue *queue = port->queue;
	unsigned head = queue->head;
	return (head + Q5_RX_CAPACITY - queue->tail) % Q5_RX_CAPACITY;
}

int q5_serial_read(Q5Serial *port) {
	Q5ReceiveQueue *queue = port->queue;
	unsigned tail = queue->tail;
	if (queue->head == tail)
		return -1;
	uint8_t byte = queue->bytes[tail];
	queue->tail = (tail + 1) % Q5_RX_CAPACITY;
	return byte;
}

void q5_serial_discard(Q5Serial *port) {
	port->queue->tail = port->queue->head;
}

int q5_serial_byte(Q5Serial *port, uint8_t byte) {
	q5_uart_write(port->uart, byte);
	while (!q5_uart_flag(port->uart, TX_EMPTY)) {
		// Stock waits for the data register to empty.
	}
	return 1;
}

// Check parity, overrun and framing in that order. Each check samples
// the status register again before the receive interrupt is inspected.
static int receive_byte(uintptr_t uart) {
	static const uint8_t errors[] = {1, 8, 2};
	for (unsigned i = 0; i < sizeof(errors); ++i) {
		if (q5_uart_flag(uart, errors[i])) {
			q5_uart_read(uart);
			q5_uart_clear(uart, errors[i]);
		}
	}
	if (!q5_uart_pending(uart, RX_INTERRUPT))
		return -1;
	uint8_t value = q5_uart_read(uart);
	q5_uart_clear_pending(uart, RX_INTERRUPT);
	return value;
}

void q5_serial_receive(Q5Serial *port) {
	int value = receive_byte(port->uart);
#ifdef OPENQ5_STOP_GUARD
	if (port == Q5_CONSOLE && value >= 0)
		openq5_stop_input(value);
#endif
	if (value >= 0)
		q5_enqueue_text(port->queue, value);
}

// USART1 has its own 1 KiB receive queue, with tail before head.
enum { BLOCK_MASK = 1023 };
static uint8_t *const block = (uint8_t *)0x2000a644;
#define BLOCK_TAIL Q5_U32(0x2000aa44)
#define BLOCK_HEAD Q5_U32(0x2000aa48)

void q5_usart1_reset(void) {
	BLOCK_TAIL = 0;
	BLOCK_HEAD = 0;
	for (unsigned i = 0; i <= BLOCK_MASK; ++i)
		block[i] = 0;
}

void q5_usart1_flush(void) {
	while (q5_uart_flag(USART1, RX_READY))
		q5_uart_read(USART1);
}

unsigned q5_usart1_available(void) {
	unsigned head = BLOCK_HEAD;
	return (head - BLOCK_TAIL) & BLOCK_MASK;
}

unsigned q5_usart1_read(uint8_t *destination, unsigned limit) {
	unsigned count = 0;
	while (count < limit) {
		unsigned tail = BLOCK_TAIL;
		if (tail == BLOCK_HEAD)
			break;
		destination[count++] = block[tail];
		BLOCK_TAIL = (tail + 1) & BLOCK_MASK;
	}
	return count;
}

void q5_usart1_receive(void) {
	int value = receive_byte(USART1);
	if (value < 0)
		return;
	unsigned head = BLOCK_HEAD;
	unsigned next = (head + 1) & BLOCK_MASK;
	if (next != BLOCK_TAIL) {
		block[head] = value;
		BLOCK_HEAD = next;
	}
	q5_gpio_set(0x40011000, 0x80);
}

void q5_usart1_irq(void) {
	q5_usart1_receive();
}

void q5_usart3_irq(void) {
	q5_serial_receive(Q5_CONSOLE);
}
