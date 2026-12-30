// Boot only complete OpenQ5 images linked for the selected slot. CRC-32
// detects damaged data. It does not authenticate an untrusted sender.
#include "slots.h"

uint32_t usb_crc(uint32_t previous, const void *bytes, unsigned count) {
	const uint8_t *p = bytes;
	uint32_t crc = ~previous;
	while (count--) {
		crc ^= *p++;
		for (unsigned i = 0; i < 8; ++i)
			crc = (crc >> 1) ^ ((0u-(crc & 1)) & 0xedb88320u);
	}
	return ~crc;
}

int usb_valid(uint32_t slot, unsigned state) {
	if (slot != SLOT_A && slot != SLOT_B)
		return 0;
	const Header *h = (const Header *)slot;
	if (h->magic != MARKER || h->state != state || h->reserved != 0xffff ||
			!h->sequence || h->abi != ABI || h->vectors != slot+PREFIX ||
			h->length < 516 || h->length > SLOT_SIZE-PREFIX || (h->length & 3) ||
			h->header_crc != usb_crc(0, h, 24))
		return 0;
	const uint32_t *v = (const uint32_t *)h->vectors;
	if (v[0] != STACK_TOP || v[1] != h->vectors+513 ||
			v[76] != ABI || v[77] != h->vectors)
		return 0;
	for (unsigned i = 1; i < 76; ++i) {
		if (i == 7 || i == 8 || i == 9 || i == 10 || i == 13) {
			if (v[i])
				return 0;
		} else if (!(v[i] & 1) || v[i] < h->vectors+512 || v[i] >= h->vectors+h->length) {
			return 0;
		}
	}
	return h->crc == usb_crc(0, v, h->length);
}

uint32_t usb_active(void) {
	int a = usb_valid(SLOT_A, CONFIRMED), b = usb_valid(SLOT_B, CONFIRMED);
	if (a && (!b || ((const Header *)SLOT_A)->sequence >= ((const Header *)SLOT_B)->sequence))
		return SLOT_A;
	return b ? SLOT_B : 0;
}
