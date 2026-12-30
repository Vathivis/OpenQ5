// Reuse the reviewed SD v2 command and transfer code. A normal card
// scan ends immediately. A selected preview file needs the read session
// across multiple passes through the main loop.
#include "controller.h"
#include "../../diagnostic/f103/card.c"

const char *q5_read_start(DiagCard *summary) {
	AHB |= BIT(10);
	(void)AHB;
	MASK = 0;
	DCTRL = 0;
	CMD = 0;
	CLKCR = 0;
	POWER = 0;
	ICR = 0x7ff;
	// Narrow bus. Leave the unused data lines pulled up.
	BSRR(GPIOC) = BIT(9) | BIT(10) | BIT(11);
	for (unsigned pin = 9; pin <= 11; ++pin)
		pin_mode(GPIOC, pin, 8);
	pin_mode(GPIOC, 8, 11);
	pin_mode(GPIOC, 12, 11);
	pin_mode(GPIOD, 2, 11);
	POWER = 3;
	diag_delay_us(1000);
	CLKCR = BIT(8) | 38u;
	diag_delay_us(2000);
	return probe(summary);
}

void q5_read_end(void) {
	DCTRL = 0;
	CMD = 0;
	ICR = 0x7ff;
	CLKCR = 0;
	POWER = 0;
	pin_mode(GPIOC, 8, 4);
	pin_mode(GPIOC, 12, 4);
	pin_mode(GPIOD, 2, 4);
	AHB &= ~BIT(10);
}
