// Stop-and-wait on the Q5 USB serial bridge. No SD or printer commands here.
#include "slots.h"

static const char digits[] = "0123456789ABCDEF";

static void hex32(uint32_t n) {
	char text[9];
	for (unsigned i = 0; i < 8; ++i)
		text[i] = digits[(n >> (28-4*i)) & 15];
	text[8] = 0;
	usb_send(text);
}

static uint32_t parse(const char *text, unsigned count) {
	uint32_t n = 0;
	while (count--) {
		char c = *text++;
		n = (n << 4) | (unsigned)(c <= '9' ? c-'0' : c-'A'+10);
	}
	return n;
}

static int hexadecimal(const char *p, unsigned n) {
	for (unsigned i = 0; i < n; ++i)
		if ((p[i] < '0' || p[i] > '9') && (p[i] < 'A' || p[i] > 'F'))
			return 0;
	return 1;
}

void usb_hello(uint32_t slot) {
#ifdef Q5_MONITOR
	usb_send("OQ5/1 BOOT ");
#else
	usb_send("OQ5/1 APP ");
#endif
	if (!slot) {
		usb_send("NO VALID SLOT\r\n");
		return;
	}
	const Header *h = (const Header *)slot;
	usb_send(slot == SLOT_A ? "A " : "B ");
	hex32(h->sequence);
	usb_send(" ");
	hex32(h->length);
	usb_send(" ");
	hex32(h->crc);
	usb_send(h->state == CONFIRMED ? " OK\r\n" : " TRIAL\r\n");
}

static int same(const Header *a, const Header *b) {
	return a->vectors == b->vectors && a->sequence == b->sequence &&
		a->length == b->length && a->crc == b->crc;
}

#ifdef Q5_MONITOR
typedef struct {
	Header request;
	uint32_t slot, offset, crc;
	unsigned last_offset, last_crc;
	int mode, staged;
	uint8_t page[PAGE];
} Transfer;

static Transfer rx;

static void acknowledge(void) {
	usb_send("OK D ");
	hex32(rx.offset);
	usb_send("\r\n");
}

static int chunk(const char *line, unsigned length, uint32_t checksum) {
	if (!rx.mode || length < 9+8 || length > 9+2*CHUNK || (length-9)%8 ||
			!hexadecimal(line+1, length-1))
		return 0;
	unsigned offset = parse(line+1, 8);
	if (rx.offset && offset == rx.last_offset && checksum == rx.last_crc) {
		acknowledge();
		return 1;
	}
	unsigned amount = (length-9)/2;
	if (offset != rx.offset || amount > rx.request.length-offset ||
			(amount < CHUNK && offset+amount != rx.request.length))
		return 0;
	unsigned position = offset+PREFIX, index = position%PAGE;
	if (index+amount > PAGE)
		return 0;
	for (unsigned i = 0; i < amount; ++i)
		rx.page[index+i] = parse(line+9+2*i, 2);
	rx.crc = usb_crc(rx.crc, rx.page+index, amount);
	rx.last_offset = offset;
	rx.last_crc = checksum;
	rx.offset += amount;
	if (index+amount == PAGE || rx.offset == rx.request.length) {
		if (rx.mode == 'W' && !usb_program(rx.slot, position-index, rx.page, index+amount, 1)) {
			rx.mode = 0;
			return 0;
		}
	}
	acknowledge();
	return 1;
}

static int handle(char op, uint32_t active, uint32_t slot, const Header *h) {
	if (!active || active == slot || h->sequence != ((const Header *)active)->sequence+1 ||
			!h->sequence || h->length < 516 || h->length > SLOT_SIZE-PREFIX || (h->length & 3))
		return 0;
	if (op == 'W' || op == 'V') {
		rx.mode = op;
		rx.staged = 0;
		rx.slot = slot;
		rx.request.vectors = h->vectors;
		rx.request.length = h->length;
		rx.request.sequence = h->sequence;
		rx.request.crc = h->crc;
		rx.offset = rx.crc = 0;
		for (unsigned i = 0; i < PREFIX; ++i)
			rx.page[i] = 0xff;
		usb_send(op == 'W' ? "OK W\r\n" : "OK V\r\n");
		return 1;
	}
	if (!same(h, &rx.request))
		return 0;
	if (op == 'F' && rx.mode && rx.offset == h->length && rx.crc == h->crc) {
		int write = rx.mode == 'W';
		rx.mode = 0;
		if (write) {
			if (!usb_program(slot, 0, h, 28, 0) || !usb_valid(slot, TRIAL))
				return 0;
			rx.staged = 1;
		}
		usb_send(write ? "STAGED " : "CHECKED ");
		hex32(h->crc);
		usb_send("\r\n");
		return 1;
	}
	if (op == 'T' && rx.staged && usb_valid(slot, TRIAL) && same(h, (const Header *)slot))
		usb_jump(h->vectors);
	return 0;
}
#else
static int handle(char op, uint32_t current, uint32_t slot, const Header *h) {
	const uint16_t marker = CONFIRMED;
	if (op != 'K' || slot != current || !same(h, (const Header *)slot))
		return 0;
	if (!usb_valid(slot, CONFIRMED)) {
		uint32_t old = usb_active();
		if (!old || old == slot || h->sequence != ((const Header *)old)->sequence+1 ||
				!usb_program(slot, 28, &marker, sizeof(marker), 0) || !usb_valid(slot, CONFIRMED))
			return 0;
	}
	usb_send("OK K\r\n");
	return 1;
}
#endif

void usb_request(const char *line, unsigned length, uint32_t slot) {
	// ! + body + eight hex digits of CRC over the body. Fixed record sizes.
	if (length < 10 || line[0] != '!' || !hexadecimal(line+length-8, 8))
		goto error;
	unsigned n = length-9;
	++line;
	uint32_t checksum = usb_crc(0, line, n);
	if (parse(line+n, 8) != checksum)
		goto error;
#ifdef Q5_MONITOR
	if (line[0] == 'D') {
		if (chunk(line, n, checksum))
			return;
		goto error;
	}
#endif
	if (n != 26 || (line[1] != 'A' && line[1] != 'B') || !hexadecimal(line+2, 24))
		goto error;
	uint32_t target = line[1] == 'A' ? SLOT_A : SLOT_B;
	Header h;
	h.magic = MARKER;
	h.sequence = parse(line+2, 8);
	h.vectors = target+PREFIX;
	h.length = parse(line+10, 8);
	h.crc = parse(line+18, 8);
	h.abi = ABI;
	h.header_crc = usb_crc(0, &h, 24);
	h.state = TRIAL;
	h.reserved = 0xffff;
	if (handle(line[0], slot, target, &h))
		return;
error:
	usb_send("ERR Q5\r\n");
}
