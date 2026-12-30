// STM32F103 high-density FPEC, ST PM0075, main flash only.
// No mass erase, option byte, bootloader or settings operations.
#include "slots.h"

#define KEYR REG32(0x40022004)
#define STATUS REG32(0x4002200c)
#define CONTROL REG32(0x40022010)
#define ADDRESS REG32(0x40022014)

enum { LOCK = BIT(7), BUSY = BIT(0), ERRORS = BIT(2) | BIT(4), DONE = BIT(5) };

static int ready(void) {
	unsigned budget = 1000000;
	while (STATUS & BUSY)
		if (!--budget)
			return 0;
	return 1;
}

static int finished(void) {
	if (!ready())
		return 0;
	unsigned flags = STATUS;
	CONTROL = 0;
	STATUS = DONE | ERRORS;
	return (flags & (DONE | ERRORS)) == DONE;
}

static int write_bytes(uint32_t address, const uint8_t *p, unsigned count, int erase) {
	if (erase) {
		CONTROL = BIT(1);
		ADDRESS = address;
		CONTROL = BIT(1) | BIT(6);
		if (!finished())
			return 0;
		for (unsigned i = 0; i < PAGE; i += 4)
			if (REG32(address+i) != UINT32_MAX)
				return 0;
	}
	for (unsigned i = 0; i < count; i += 2) {
		uint16_t half = p[i] | (p[i+1] << 8);
		if (REG16(address+i) != 0xffff)
			return 0;
		if (half != 0xffff) {
			CONTROL = BIT(0);
			REG16(address+i) = half;
			if (!finished() || REG16(address+i) != half)
				return 0;
		}
	}
	return 1;
}

int usb_program(uint32_t slot, unsigned offset, const void *data, unsigned count, int erase) {
	if ((slot != SLOT_A && slot != SLOT_B) || offset >= SLOT_SIZE || (offset & 1) ||
			(count & 1) || count > PAGE-offset%PAGE || (erase && offset%PAGE) ||
			REG16(0x1ffff7e0) != 512 || !usb_safe() || !ready())
		return 0;
#ifdef Q5_MONITOR
	// Only the monitor can erase pages. The chosen default must stay intact.
	uint32_t active = usb_active();
	if (REG32(0xe000ed08) != BOOT || !active || active == slot)
		return 0;
#else
	// A running trial can only confirm its own header. No erase operation.
	if (erase || count != 2 || offset != 28 || !data || *(const uint16_t *)data != CONFIRMED ||
			REG32(0xe000ed08) != slot+PREFIX || !usb_valid(slot, TRIAL))
		return 0;
#endif
	if (CONTROL & LOCK) {
		KEYR = 0x45670123;
		KEYR = 0xcdef89ab;
	}
	if (CONTROL & LOCK)
		return 0;
	STATUS = DONE | ERRORS;
	int ok = write_bytes(slot+offset, data, count, erase);
	CONTROL = LOCK;
	return ok && (CONTROL & LOCK) && usb_safe();
}
