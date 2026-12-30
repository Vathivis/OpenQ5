// Separate from the printer application. This target never enables a driver.
#include "diagnostic.h"

#define CR REG32(RCC)
#define CFGR REG32(RCC + 4)
#define AFIO_MAPR REG32(0x40010004)
#define DBGMCU_CR REG32(0xe0042004)
#define USART3 0x40004800u
#define SR REG16(USART3)
#define DR REG16(USART3 + 4)

static void inactive_levels(void) {
	// Include HEATER2 and the spare E1 socket on the V1.2 drawings.
	// Never apply the Q5 file-completion action that can drive PA3 low.
	BSRR(GPIOC) = BIT(3 + 16);  // tool heater low
	BSRR(GPIOA) = BIT(0 + 16) | BIT(3);  // bed low, E1 disable
	BSRR(GPIOE) = BIT(4) | BIT(1);  // X and Y enables high
	BSRR(GPIOB) = BIT(8) | BIT(3) | BIT(0 + 16);  // Z and E0 disable, HEATER2 low
}

static void safe_output(uint32_t port, unsigned pin, unsigned high) {
	// If the latch is stuck active, stop driving even an inherited
	// output. An input leaves the electrical level to the board.
	// held() will reject that mode and normal startup cannot continue.
	if (((REG32(port + 12) >> pin) & 1u) == high)
		pin_mode(port, pin, 2);
	else
		pin_mode(port, pin, 4);
}

static int held(uint32_t port, unsigned pin, unsigned high) {
	uint32_t control = REG32(port + (pin >= 8 ? 4u : 0u));
	return ((control >> (4*(pin & 7))) & 15u) == 2 &&
		((REG32(port + 12) >> pin) & 1u) == high;
}

static int disabled(void) {
	return held(GPIOE, 4, 1) && held(GPIOE, 1, 1) && held(GPIOB, 8, 1) &&
		held(GPIOB, 3, 1) && held(GPIOA, 3, 1);
}

static int inhibited(void) {
	// Check the selected mode and data latch. These registers cannot
	// establish the voltage at a connector or the state of a driver.
	return held(GPIOC, 3, 0) && held(GPIOA, 0, 0) && held(GPIOB, 0, 0) && disabled() &&
		held(GPIOE, 3, 0) && held(GPIOE, 0, 0) && held(GPIOB, 5, 0) &&
		held(GPIOD, 6, 0) && held(GPIOA, 6, 0);
}

int diag_inhibit(void) {
	// Do not rely on clock setup, C globals or an initialized console.
	// Keep SRAM and flash interface clocks. Stop DMA and peripheral clocks.
	AHB = BIT(2) | BIT(4);
	APB1 = 0;
	REG32(RCC + 0x0c) = 0;
	APB2 = 0x7d;  // AFIO and GPIO A through E
	(void)APB2;
	inactive_levels();
	// 2 MHz push-pull. Preload before selecting output mode.
	safe_output(GPIOC, 3, 0);
	safe_output(GPIOA, 0, 0);
	safe_output(GPIOE, 4, 1);
	safe_output(GPIOE, 1, 1);
	safe_output(GPIOB, 8, 1);
	safe_output(GPIOB, 3, 1);
	// PB3 is JTDO / SWO at reset. Keep SWD on PA13 and PA14.
	int release_debug = held(GPIOB, 3, 1);
	if (release_debug) {
		DBGMCU_CR &= ~BIT(5);
		AFIO_MAPR = 2u << 24;
		__asm volatile ("dsb" ::: "memory");
	}
	safe_output(GPIOB, 0, 0);
	safe_output(GPIOA, 3, 1);
	if (!release_debug || !disabled())
		return 0;
	// Only after disabling every driver may a step output change.
	BSRR(GPIOE) = BIT(3 + 16) | BIT(0 + 16);
	BSRR(GPIOB) = BIT(5 + 16);
	BSRR(GPIOD) = BIT(6 + 16);
	BSRR(GPIOA) = BIT(6 + 16);
	safe_output(GPIOE, 3, 0);
	safe_output(GPIOE, 0, 0);
	safe_output(GPIOB, 5, 0);
	safe_output(GPIOD, 6, 0);
	safe_output(GPIOA, 6, 0);
	__asm volatile ("dsb" ::: "memory");
	return inhibited();
}

void diag_release_io(void) {
	// Only after checking all outputs. An interrupted read can leave
	// touch selected or the SD clock and data pins in alternate mode.
	// Do not restart or access a failed controller in the fault loop.
	if (held(GPIOA, 7, 0))
		BSRR(GPIOA) = BIT(7);
	if (((REG32(GPIOC + 4) >> 16) & 15u) == 11)
		pin_mode(GPIOC, 12, 4);
	if ((REG32(GPIOC + 4) & 15u) == 11)
		pin_mode(GPIOC, 8, 4);
	if (((REG32(GPIOD) >> 8) & 15u) == 11)
		pin_mode(GPIOD, 2, 4);
}

static void start_clock(void) {
	REG32(0xe000e010) = 0;  // SysTick
	REG32(0xe000e180) = 0xffffffff;
	REG32(0xe000e184) = 0x0fffffff;
	REG32(0xe000e280) = 0xffffffff;
	REG32(0xe000e284) = 0x0fffffff;
	REG32(0xe000ed04) = BIT(25) | BIT(27);  // clear pending SysTick and PendSV
	CR |= BIT(0);
	unsigned budget = 65536;
	while (!(CR & BIT(1)))
		if (!--budget)
			diag_fault();
	CFGR &= ~3u;
	budget = 65536;
	while (CFGR & 12u)
		if (!--budget)
			diag_fault();
	CR &= ~(BIT(24) | BIT(19) | BIT(16));  // PLL, CSS and HSE off
	CFGR = 0;  // HSI, AHB and APB at nominal 8 MHz
	REG32(RCC + 8) = 0x009f0000;
}

static void serial_start(void) {
	REG32(RCC + 0x10) = BIT(18);  // reset USART3, then release
	REG32(RCC + 0x10) = 0;
	APB1 |= BIT(18);
	(void)APB1;
	pin_mode(GPIOB, 10, 10);  // TX alternate push-pull
	pin_mode(GPIOB, 11, 4);   // RX floating input
	REG16(USART3 + 8) = (8000000u + 57600u) / 115200u;
	REG16(USART3 + 12) = BIT(13) | BIT(3) | BIT(2);  // polling only, 8N1
}

static void send(const char *text) {
	while (*text) {
		unsigned budget = 8192;
		while (!(SR & BIT(7)))
			if (!--budget)
				return;
		DR = (uint8_t)*text++;
	}
}

static int matches(const char *input, const char *expected) {
	while (*expected && *input == *expected) {
		++input;
		++expected;
	}
	return !*input && !*expected;
}

static const char identity[] = "FIRMWARE_NAME:OpenQ5 F103 DIAG-02 UNVERIFIED\r\n";
static const char status[] = "DIAG ONLY HEAT:LOCKED MOTION:LOCKED WRITES:OFF\r\n";
static DiagReadings readings;
static const char *panel_id;
static const char *card_status;

static void refresh(void) {
	diag_temperatures(&readings);
	diag_touch(&readings);
	diag_panel_update(&readings, card_status);
}

void diag_delay_us(uint32_t microseconds) {
	// At least two instructions per iteration at the 8 MHz HSI clock.
	uint32_t n = microseconds*4;
	if (n)
		__asm volatile ("1: subs %0, #1\n bne 1b" : "+r"(n) : : "cc", "memory");
}

static void report(const char *line) {
	if (matches(line, "M115"))
		send(identity);
	else if (matches(line, "STATUS"))
		send(status);
	else if (matches(line, "M105")) {
		diag_temperatures(&readings);
		send("TYPE 1 ESTIMATES\r\n");
		send(readings.tool);
		send("\r\n");
		send(readings.bed);
		send("\r\n");
	} else if (matches(line, "SD?")) {
		send("SD CHECKING LBA0\r\n");
		diag_panel_update(&readings, "SD CHECKING LBA0");
		card_status = diag_sd_read();
		diag_panel_update(&readings, card_status);
		send(card_status);
		send("\r\n");
	} else if (matches(line, "LCD?")) {
		send("LCD ID:");
		send(panel_id);
		send(diag_panel_present() ? " 320X240\r\n" : " UNSUPPORTED\r\n");
	} else if (matches(line, "TOUCH?")) {
		diag_touch(&readings);
		send(readings.touch);
		send("\r\n");
	} else {
		send("Error:Diagnostic only\r\n");
		return;
	}
	send("ok\r\n");
}

static void receive(unsigned sr) {
	static char input[32];
	static unsigned used, rejected;
	unsigned byte = DR & 0xff;
	if (sr & 15u)  // framing, noise, parity or overrun
		rejected = 1;
	if (byte == '\r' || byte == '\n') {
		if (rejected)
			send("Error:Invalid line\r\n");
		else if (used) {
			input[used] = 0;
			report(input);
		}
		used = rejected = 0;
	} else if (byte < 32 || byte > 126 || used == sizeof(input) - 1) {
		rejected = 1;
	} else if (!rejected) {
		input[used++] = (char)byte;
	}
}

_Noreturn void diag_main(void) {
	start_clock();
	diag_sensors_start();
	card_status = "SD NOT CHECKED";
	panel_id = diag_panel_start();
	if (diag_panel_present()) {
		refresh();
		// Poll COUNTFLAG at a nominal four updates per second.
		// No SysTick exception and no motion or heater timers.
		REG32(0xe000e014) = 1999999;
		REG32(0xe000e018) = 0;
		REG32(0xe000e010) = 5;
	}
	serial_start();
	if (!inhibited())
		diag_fault();
	send(identity);
	send(status);
	for (;;) {
		if (!inhibited())
			diag_fault();
		unsigned sr = SR;
		if (sr & (BIT(5) | 15u))
			receive(sr);
		else if (diag_panel_present() && (REG32(0xe000e010) & BIT(16)))
			refresh();
	}
}
