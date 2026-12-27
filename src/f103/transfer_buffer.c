#include "transfer_buffer.h"
#include "transfer_helpers.h"
#include "display_menu.h"
#include "report.h"
#include "runtime.h"

static void frame_header(unsigned channel, unsigned length) {
	uint8_t *frame = Q5_TRANSFER_FRAME;
	frame[0] = 0xa5;
	frame[1] = (uint8_t)channel;
	frame[2] = (uint8_t)length;
	frame[3] = (uint8_t)(length >> 8);
}

static void send_frame(unsigned length) {
	uint8_t *frame = Q5_TRANSFER_FRAME;
	frame[4 + length] = 0xfc;
	for (unsigned i = 0; i < length + 5; ++i)
		q5_serial_byte(Q5_TRANSFER_PORT, frame[i]);
}

// A line can arrive in several calls. Only the final byte triggers a send.
// The firmware discards status messages that start with these three prefixes.
static void append_line(const void *data, unsigned count) {
	uint8_t *line = Q5_TRANSFER_FRAME + 4;
	unsigned used = Q5_TRANSFER_USED;
	if (count <= Q5_TRANSFER_PAYLOAD - used) {
		if ((int32_t)count < 1)
			return;
		q5_copy_bytes(line + used, data, count);
		used = Q5_TRANSFER_USED + count;
		Q5_TRANSFER_USED = used;
		if ((int32_t)used < 1 || line[used - 1] != '\n')
			return;
		if (!(line[0] == 'w' && line[1] == 'a' && line[2] == 'i' && line[3] == 't') &&
				!(line[0] == 'b' && line[1] == 'u' && line[2] == 's' && line[3] == 'y') &&
				!(line[0] == 'X' && line[1] == ':')) {
			frame_header(2, used);
			send_frame(used);
		}
	}
	q5_clear_bytes(Q5_TRANSFER_FRAME, Q5_TRANSFER_CAPACITY);
	Q5_TRANSFER_USED = 0;
}

// 0x2ab90. Channel 0 has two counted strings. Channel 4 has one
// counted string and a little-endian port number.
void q5_buffer_write(unsigned channel, const void *data, unsigned count) {
	uint8_t *frame = Q5_TRANSFER_FRAME;
	uint8_t *payload = frame + 4;
	unsigned length;
	switch (channel) {
	case 0: {
		const uint8_t *name = (const uint8_t *)(Q5_UI + 0x112);
		const uint8_t *key = (const uint8_t *)(Q5_UI + 0x132);
		unsigned n = q5_string_length((const char *)name);
		unsigned k = q5_string_length((const char *)key);
		q5_fill_bytes(frame, Q5_TRANSFER_CAPACITY, 0);
		Q5_TRANSFER_USED = 0;
		payload[0] = Q5_U8(Q5_UI + 0x172);
		payload[1] = (uint8_t)n;
		q5_string_copy_padded(payload + 2, name, n);
		payload[2 + n] = (uint8_t)k;
		q5_string_copy_padded(payload + 3 + n, key, k);
		length = n + k + 3;
		Q5_TRANSFER_USED = length;
		break;
	}
	case 2:
		append_line(data, count);
		return;
	case 3:
		q5_fill_bytes(frame, Q5_TRANSFER_CAPACITY, 0);
		length = 1;
		break;
	case 4: {
		const uint8_t *host = (const uint8_t *)(Q5_UI + 0x174);
		unsigned n = q5_string_length((const char *)host);
		q5_fill_bytes(frame, Q5_TRANSFER_CAPACITY, 0);
		Q5_TRANSFER_USED = 0;
		payload[0] = Q5_U8(Q5_UI + 0x173) == 1 ? 10 : 5;
		payload[1] = (uint8_t)n;
		q5_string_copy_padded(payload + 2, host, n);
		payload[n + 2] = (uint8_t)Q5_U32(Q5_UI + 0x1d4);
		payload[n + 3] = (uint8_t)(Q5_U32(Q5_UI + 0x1d4) >> 8);
		length = n + 4;
		Q5_TRANSFER_USED = length;
		break;
	}
	case 5:
		q5_fill_bytes(frame, Q5_TRANSFER_CAPACITY, 0);
		length = 0;
		break;
	default:
		return;
	}
	frame_header(channel, length);
	if (channel == 3)
		payload[0] = *(const uint8_t *)data;
	send_frame(length);
	q5_fill_bytes(frame, Q5_TRANSFER_CAPACITY, 0);
	Q5_TRANSFER_USED = 0;
}
