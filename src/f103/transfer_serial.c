#include "transfer_serial.h"
#include "transfer_buffer.h"
#include "clocks.h"
#include "gpio.h"
#include "interrupts.h"
#include "runtime.h"
#include <stddef.h>

enum { USART1 = 0x40013800, USART3 = 0x40004800, SERIAL_METHODS = 0x08079f20 };

_Static_assert(sizeof(Q5ReceiveQueue) == 0x68, "serial queue stride");
_Static_assert(offsetof(Q5SerialDevice, config) == 0x18, "UART configuration");
_Static_assert(offsetof(Q5SerialDevice, irq) == 0x28, "UART interrupt");
_Static_assert(offsetof(Q5SerialDevice, index) == 0x2c, "UART index");
_Static_assert(sizeof(Q5SerialDevice) == 0x30, "serial port stride");

// 0x4f5ac
Q5ReceiveQueue *q5_receive_queue_init(Q5ReceiveQueue *queue) {
	q5_clear_bytes(queue->bytes, sizeof(queue->bytes));
	queue->head = 0;
	queue->tail = 0;
	return queue;
}

// 0x2c9d8. Preserve the method table identifier for the RAM comparison.
Q5Serial *q5_serial_construct(Q5Serial *port, uintptr_t uart, unsigned irq, unsigned index, Q5ReceiveQueue *queue) {
	Q5SerialDevice *device = (Q5SerialDevice *)port;
	port->reserved[1] = 0;
	port->reserved[2] = 1000;
	port->reserved[0] = SERIAL_METHODS;
	port->queue = queue;
	port->uart = uart;
	device->irq = (uint8_t)irq;
	device->index = index;
	return port;
}

// 0x72e68
void q5_serial_init(void) {
	Q5ReceiveQueue *queues = (Q5ReceiveQueue *)0x2000b95c;
	q5_receive_queue_init(queues);
	q5_receive_queue_init(queues + 1);
	q5_serial_construct(Q5_TRANSFER_PORT, USART1, 37, 0, queues);
	q5_serial_construct(Q5_CONSOLE, USART3, 39, 3, queues + 1);
}

// 0x4ef4c. In the stock routine the two oversampling tests are separate
// register reads. A fraction that rounds up to the radix wraps to zero.
void q5_uart_configure(uintptr_t uart, const Q5UartConfig *config) {
	Q5_U16(uart + 16) = (Q5_U16(uart + 16) & 0xcfff) | config->stop;
	Q5_U16(uart + 12) = (Q5_U16(uart + 12) & 0xe9f3) | config->bits | config->parity | config->mode;
	Q5_U16(uart + 20) = (Q5_U16(uart + 20) & 0xfcff) | config->flow;
	Q5Clocks clocks;
	q5_read_clocks(&clocks);
	uint32_t frequency = uart == USART1 ? clocks.apb2 : clocks.apb1;
	uint32_t divisor = config->baud << ((Q5_U16(uart + 12) & 0x8000) ? 1 : 2);
	uint32_t scaled = divisor ? frequency * 25 / divisor : 0;
	uint32_t radix = (Q5_U16(uart + 12) & 0x8000) ? 8 : 16;
	uint32_t fraction = ((scaled % 100) * radix + 50) / 100;
	Q5_U16(uart + 8) = ((scaled / 100) << 4) | (fraction & (radix - 1));
}

static void serial_irq(uintptr_t base, uint8_t number) {
	uint32_t irq = (uint32_t)(int8_t)number;
	Q5_U32(base + 4 * (irq >> 5)) = 1u << (irq & 31);
}

// 0x2ca06
void q5_serial_start(Q5Serial *port, uint32_t baud, int interrupts) {
	Q5SerialDevice *device = (Q5SerialDevice *)port;
	switch (device->index) {
	case 0:
		q5_apb2_clock(5, 1);
		q5_apb2_clock(0x4000, 1);
		q5_output_mode(0, 0);
		q5_output_mode(1, 4);
		break;
	case 1:
		q5_apb2_clock(0x11, 1);
		q5_apb1_clock(0x80000, 1);
		q5_output_mode(15, 0);
		q5_output_mode(14, 4);
		break;
	case 2:
		q5_apb2_clock(0x21, 1);
		q5_apb1_clock(0x20000, 1);
		q5_output_mode(17, 0);
		q5_output_mode(16, 4);
		break;
	case 3:
		q5_apb2_clock(9, 1);
		q5_apb1_clock(0x40000, 1);
		q5_output_mode(70, 2);
		q5_output_mode(71, 4);
		break;
	}
	Q5UartConfig *config = &device->config;
	config->baud = baud;
	config->bits = config->stop = config->parity = config->flow = 0;
	config->mode = 12;
	q5_uart_configure(port->uart, config);
	if (interrupts) {
		uint8_t request[] = {device->irq, (uint8_t)device->index, 0, 1};
		q5_nvic_init(request);
		q5_uart_interrupt_enable(port->uart, 0x525, 1);
		serial_irq(0xe000e100, device->irq);
	}
	q5_uart_enable(port->uart, 1);
}

// 0x2cb0c
void q5_serial_stop(Q5Serial *port) {
	Q5SerialDevice *device = (Q5SerialDevice *)port;
	port->queue->head = port->queue->tail;
	serial_irq(0xe000e180, device->irq);
	if (!device->index) {
		while (q5_uart_flag(USART1, 0x20))
			q5_uart_read(USART1);
	}
	// Both instances use slot 5 of SERIAL_METHODS at the indirect call.
	q5_serial_discard(port);
	q5_uart_enable(port->uart, 0);
	switch (device->index) {
	case 0: q5_apb2_clock(0x4000, 0); break;
	case 1: q5_apb1_clock(0x80000, 0); break;
	case 2: q5_apb1_clock(0x20000, 0); break;
	case 3: q5_apb1_clock(0x40000, 0); break;
	}
}
