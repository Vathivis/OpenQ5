#ifndef OPENQ5_USB_SLOTS_H
#define OPENQ5_USB_SLOTS_H

#include "../diagnostic.h"

// All addresses are internal constants. The serial protocol has no address field.
enum {
	BOOT = 0x08007000, SLOT_A = 0x08012000, SLOT_B = 0x08046000,
	SLOT_SIZE = 0x34000, PAGE = 2048, PREFIX = 512, CHUNK = 256,
	STACK_TOP = 0x2000f690, MARKER = 0x31553551, ABI = 0x31513546,
	TRIAL = 0xffff, CONFIRMED = 0x35a5
};

typedef struct {
	uint32_t magic, sequence, vectors, length, crc, abi, header_crc;
	uint16_t state, reserved;
} Header;

_Static_assert(sizeof(Header) == 32 && SLOT_A+SLOT_SIZE == SLOT_B &&
	SLOT_B+SLOT_SIZE <= 0x0807a800, "Invalid Q5 flash layout");

uint32_t usb_crc(uint32_t previous, const void *bytes, unsigned count);
int usb_valid(uint32_t slot, unsigned state);
uint32_t usb_active(void);
int usb_program(uint32_t slot, unsigned offset, const void *data, unsigned count, int erase);
int usb_safe(void);
void usb_send(const char *text);
_Noreturn void usb_jump(uint32_t vectors);
void usb_hello(uint32_t slot);
void usb_request(const char *line, unsigned length, uint32_t slot);

#endif
