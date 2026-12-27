#include "transfer_packet.h"
#include "transfer_buffer.h"
#include "interrupts.h"

enum { END = 0xc0, ESC = 0xdb, ESC_END = 0xdc, ESC_ESC = 0xdd };

static uint8_t read_byte(void) {
	uint8_t byte;
	return q5_usart1_read(&byte, 1) == 1 ? byte : 0;
}

// 0x4daac. Wait for two queued bytes before each header or body byte.
// This leaves the final delimiter in the queue until the body is complete.
int q5_transfer_reply(unsigned command, uint32_t *value, uint32_t *length, uint32_t timeout) {
	enum { START, HEADER, BODY, FINISH } state = START;
	uint8_t header[8];
	unsigned index = 0;
	uint16_t consumed = 0;
	uint32_t start = q5_millis();
	*length = 0;
	for (;;) {
		q5_watchdog_reload();
		if (q5_millis() - start > timeout)
			return 1;
		unsigned needed = state == START || state == FINISH ? 1 : 2;
		if (q5_usart1_available() < needed)
			continue;

		if (state == START || state == FINISH) {
			if (read_byte() != END)
				return 7;
			if (state == FINISH)
				return header[0] == 1 && header[1] == (uint8_t)command ? 0 : 6;
			state = HEADER;
			continue;
		}

		if (!q5_usart1_available())
			return 9;
		uint8_t byte = read_byte();
		if (byte == END)
			return 7;
		if (byte == ESC) {
			if (!q5_usart1_available())
				return 9;
			byte = read_byte();
			if (byte == ESC_END)
				byte = END;
			else if (byte == ESC_ESC)
				byte = ESC;
			else
				return 7;
		}
		if (state == HEADER) {
			header[index++] = byte;
			if (index == sizeof(header)) {
				*length = header[2] | (header[3] << 8);
				if (value)
					*value = header[4] | (header[5] << 8) | (header[6] << 16) | ((uint32_t)header[7] << 24);
				state = *length ? BODY : FINISH;
			}
		} else if (++consumed >= *length) {
			state = FINISH;
		}
	}
}

static void send_byte(uint8_t byte, int escape) {
	if (escape && (byte == END || byte == ESC)) {
		q5_serial_byte(Q5_TRANSFER_PORT, ESC);
		byte = byte == END ? ESC_END : ESC_ESC;
	}
	q5_serial_byte(Q5_TRANSFER_PORT, byte);
}

// 0x4dc10. Command 8 transmits the header and data verbatim.
// Generate the other frames as a stream instead of staging escaped bytes.
void q5_transfer_send(unsigned command, uint32_t value, const uint8_t *payload, unsigned length) {
	while (q5_usart1_available()) {
		read_byte();
		q5_watchdog_reload();
	}
	int escape = (uint8_t)command != 8;
	q5_serial_byte(Q5_TRANSFER_PORT, END);
	send_byte(0, escape);
	send_byte((uint8_t)command, escape);
	send_byte((uint8_t)length, escape);
	send_byte((uint8_t)(length >> 8), escape);
	for (unsigned i = 0; i < 4; ++i)
		send_byte((uint8_t)(value >> (8 * i)), escape);
	for (unsigned i = 0; i < length; ++i)
		send_byte(payload[i], escape);
	q5_serial_byte(Q5_TRANSFER_PORT, END);
}

// 0x4debc. The request uses four little-endian words. The start offset
// rounds down to the block boundary and the block count rounds up.
int q5_transfer_begin(uint32_t offset, uint32_t size) {
	uint32_t request[] = {size, (size + 1023) >> 10, 1024, offset & ~1023u};
	uint32_t length;
	q5_transfer_send(2, 0, (const uint8_t *)request, sizeof(request));
	int result = q5_transfer_reply(2, 0, &length, size ? 15000 : 500);
	if (result)
		return result;
	return length == 2 ? 0 : 3;
}
