#ifndef OPENQ5_TRANSFER_SERIAL_H
#define OPENQ5_TRANSFER_SERIAL_H

#include "serial.h"

typedef struct {
	uint32_t baud;
	uint16_t bits, stop, parity, mode, flow;
} Q5UartConfig;

// Q5Serial is the shared prefix. Each of the two instances reserves 48 bytes.
typedef struct {
	Q5Serial port;
	Q5UartConfig config;
	uint8_t irq;
	uint32_t index;
} Q5SerialDevice;

Q5ReceiveQueue *q5_receive_queue_init(Q5ReceiveQueue *queue);
Q5Serial *q5_serial_construct(Q5Serial *port, uintptr_t uart, unsigned irq, unsigned index, Q5ReceiveQueue *queue);
void q5_serial_init(void);
void q5_uart_configure(uintptr_t uart, const Q5UartConfig *config);
void q5_serial_start(Q5Serial *port, uint32_t baud, int interrupts);
void q5_serial_stop(Q5Serial *port);

#endif
