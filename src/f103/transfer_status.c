#include "transfer_status.h"
#include "transfer_helpers.h"
#include "display_menu.h"
#include "format.h"
#include "runtime.h"

#define NETWORK_PENDING Q5_U32(0x2000ce5c)
#define SERVER_PENDING Q5_U32(0x2000ce60)
#define NETWORK_MODE Q5_U32(Q5_TRANSFER_BASE + 0x37c)
#define SERVER_MODE Q5_U8(Q5_TRANSFER_BASE + 0x234)
#define SERVER_PORT Q5_U32(Q5_TRANSFER_BASE + 0x298)

static uint8_t *const network = (uint8_t *)(Q5_TRANSFER_BASE + 0x31c);
static uint8_t *const key = (uint8_t *)(Q5_TRANSFER_BASE + 0x33c);
static uint8_t *const server = (uint8_t *)(Q5_TRANSFER_BASE + 0x236);

static void accept_field(uint8_t *out, unsigned capacity, const uint8_t *field) {
	q5_fill_bytes(out, capacity, 0);
	q5_copy_bytes(out, field + 1, *field);
}

// A matching status acknowledges the pending change. Otherwise the stock
// handler sends the current settings again and leaves the request pending.
static void check_settings(void) {
	if (NETWORK_PENDING == 1) {
		if (NETWORK_MODE == Q5_U8(Q5_UI + 0x172) &&
				!q5_string_compare_n(network, (const uint8_t *)(Q5_UI + 0x112), 32) &&
				!q5_string_compare_n(key, (const uint8_t *)(Q5_UI + 0x132), 64))
			NETWORK_PENDING = 0;
		else
			q5_buffer_write(0, 0, 0);
	}
	if (SERVER_PENDING == 1) {
		if (((int8_t)SERVER_MODE >> 4) == (int8_t)Q5_U8(Q5_UI + 0x173) &&
				!q5_string_compare_n(server, (const uint8_t *)(Q5_UI + 0x174), 96) &&
				SERVER_PORT == Q5_U32(Q5_UI + 0x1d4))
			SERVER_PENDING = 0;
		else
			q5_buffer_write(4, 0, 0);
	}
}

// 0x2aebc. The caller supplies the complete backing buffer. A nonzero
// count selects parsing. Each field supplies its own size for the next step.
void q5_transfer_status(const uint8_t *payload, unsigned count) {
	if (!count)
		return;
	q5_format(Q5_TRANSFER_IP, (const uint8_t *)"%d.%d.%d.%d", payload[0], payload[1], payload[2], payload[3]);
	Q5_TRANSFER_STATE = payload[6] == 10 ? 14 : payload[6] == 14 ? 20 : 0;
	NETWORK_MODE = payload[7];

	const uint8_t *name = payload + 8;
	const uint8_t *password = name + 1 + *name;
	if (*name < 32) {
		accept_field(network, 32, name);
		if (*password < 64)
			accept_field(key, 64, password);
	}
	const uint8_t *host = password + 2 + *password;
	SERVER_MODE = host[-1];
	const uint8_t *port = host + 1 + *host;
	if (SERVER_MODE) {
		if (*host < 96) {
			q5_fill_backward(server, 96, 0);
			q5_copy_bytes(server, host + 1, *host);
		}
		SERVER_PORT = port[0] | (port[1] << 8);
	}

	const uint8_t *id = port + 2;
	if (*id == 20)
		accept_field((uint8_t *)(Q5_TRANSFER_BASE + 0x29c), 21, id);
	const uint8_t *version = id + 1 + *id;
	if (*version < 20)
		accept_field((uint8_t *)(Q5_TRANSFER_BASE + 0xb3c), 20, version);
	check_settings();
}
