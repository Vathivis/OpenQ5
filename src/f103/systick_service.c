#include "systick_service.h"
#include "gpio.h"
#include "interrupts.h"
#include "numbers.h"
#include "numeric_arithmetic.h"
#include "numeric_convert.h"
#include "registers.h"
#include "transfer_helpers.h"

enum {
	CLOCKS = 0x2000cba4,
	DURATIONS = 0x2000a2e4,
	PERCENT = 0x2000cd80
};

// The two timed operations share a percentage. The second can overwrite
// the first in the same tick, and forces 100 on completion.
static void timed_operation(unsigned index) {
	uintptr_t active = CLOCKS + 0xb + 2*index;
	uintptr_t counter = CLOCKS + 0x38 + 4*index;
	uintptr_t duration = DURATIONS + 4*index;
	uint8_t enabled = Q5_U8(active);
	uint32_t elapsed = Q5_U32(counter);
	if (enabled == 1) {
		++elapsed;
		double ms = q5_double_multiply(q5_uint_to_double(Q5_U32(duration)), 1000.0);
		double part = q5_double_divide(q5_uint_to_double(elapsed), ms);
		Q5_U32(PERCENT) = q5_double_to_uint(q5_double_add(q5_double_multiply(part, 100.0), 0.5));
		if (elapsed >= Q5_U32(duration)*1000u) {
			elapsed = 0;
			if (index == 0) {
				Q5_U8(active) = 0;
				Q5_U8(active + 1) = 1;
			} else {
				Q5_U8(active + 1) = 1;
				Q5_U8(active) = 0;
				Q5_U32(PERCENT) = 100;
			}
		}
	}
	Q5_U32(counter) = elapsed;
}

static void count_if_enabled(unsigned flag) {
	if (Q5_U8(CLOCKS + flag) == 1)
		++Q5_U32(CLOCKS + 0x10 + 4*flag);
}

static void second_tick(void) {
	uint32_t now = q5_millis();
	uint32_t complete = Q5_U32(CLOCKS + 0x34);
	if (now % 1000 == 0) {
		++Q5_U32(CLOCKS + 0x30);
		if (Q5_U8(0x2000c82d) == 1)
			++Q5_U8(0x2000c82b);
		uint8_t seconds = Q5_U8(CLOCKS + 0xa) + 1;
		if (seconds >= 2 && Q5_U8(0x2000288d) != 1) {
			Q5_U8(0x2000288d) = 1;
			seconds = 0;
		}
		Q5_U8(CLOCKS + 0xa) = seconds;
		int64_t scaled = (int64_t)Q5_U32(0x20009540)*100;
		int64_t remainder;
		uint32_t percent = (uint32_t)q5_int64_divmod(scaled, Q5_U32(0x2000953c), &remainder);
		if (percent == 100 && Q5_U8(0x2000288e) == 5) {
			if (++complete >= 30) {
				Q5_U8(CLOCKS) = 1;
				complete = 0;
			}
		} else {
			complete = 0;
		}
	}
	Q5_U32(CLOCKS + 0x34) = complete;
}

// 0x22c9c, called after the IRQ increments the millisecond clocks.
void q5_systick_service(void) {
	++Q5_U16(0x200028aa);
	uint16_t half_second = Q5_U16(CLOCKS + 0x10) + 1;
	if (half_second >= 500) {
		Q5_U16(CLOCKS + 0x12) = 1;
		half_second = 0;
	}
	Q5_U16(CLOCKS + 0x10) = half_second;
	timed_operation(0);
	timed_operation(1);
	count_if_enabled(2);
	count_if_enabled(5);
	count_if_enabled(6);
	count_if_enabled(7);
	count_if_enabled(3);
	count_if_enabled(4);
	second_tick();
	if (Q5_U8(CLOCKS + 1)) {
		++Q5_U32(CLOCKS + 0x14);
		if (Q5_U32(CLOCKS + 0x14) >= 1000) {
			Q5_U32(CLOCKS + 0x14) = 0;
			Q5_U8(CLOCKS + 1) = 0;
			q5_gpio_clear(0x40011000, 0x20);
		}
	}
}
