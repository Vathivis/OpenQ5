#include "clocks.h"
#include "registers.h"

#define CLOCK_CONFIG Q5_U32(0x40021004)

void q5_adc_clock_divider(uint32_t selection) {
	CLOCK_CONFIG = (CLOCK_CONFIG & ~0xc000u) | selection;
}

// 0x2a776. Both unmultiplied sources are treated as 8 MHz on this board.
// The shift and divider tables are initialized during scatter loading.
void q5_read_clocks(Q5Clocks *rates) {
	const uint8_t *shift = (const uint8_t *)0x20002840;
	const uint8_t *adc_divisor = shift + 16;
	uint32_t frequency = 8000000;
	if ((CLOCK_CONFIG & 12) == 8) {
		unsigned multiplier = ((CLOCK_CONFIG >> 18) & 15) + 2;
		unsigned reference = 4000000;
		if ((CLOCK_CONFIG & (1u << 16)) && !(CLOCK_CONFIG & (1u << 17)))
			reference = 8000000;
		frequency = multiplier * reference;
	}
	rates->system = frequency;
	rates->ahb = frequency >> shift[(CLOCK_CONFIG >> 4) & 15];
	rates->apb1 = rates->ahb >> shift[(CLOCK_CONFIG >> 8) & 7];
	rates->apb2 = rates->ahb >> shift[(CLOCK_CONFIG >> 11) & 7];
	rates->adc = rates->apb2 / adc_divisor[(CLOCK_CONFIG >> 14) & 3];
}

static void control(uintptr_t reg, uint32_t mask, int active) {
	uint32_t value = Q5_U32(reg);
	Q5_U32(reg) = active ? value | mask : value & ~mask;
}

void q5_ahb_clock(uint32_t mask, int enable) {
	control(0x40021014, mask, enable);
}

void q5_apb2_clock(uint32_t mask, int enable) {
	control(0x40021018, mask, enable);
}

void q5_apb1_clock(uint32_t mask, int enable) {
	control(0x4002101c, mask, enable);
}

void q5_apb2_reset(uint32_t mask, int active) {
	control(0x4002100c, mask, active);
}
