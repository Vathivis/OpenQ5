// The fast clock is confined to a single watchdog-terminated bench check.
// Idle code, the touch prompt, storage, and the USB1 loader stay at 8 MHz.
#include "bench.h"
#include "bench_clock.h"

#define CR REG32(RCC)
#define CFGR REG32(RCC+4)
#define ACR REG32(0x40022000)
#define SYSTICK REG32(0xe000e010)
#define RELOAD REG32(0xe000e014)
#define COUNTER REG32(0xe000e018)
#define USART_SR REG16(0x40004800)
#define USART_BRR REG16(0x40004808)
#define ADC_CONTROL REG32(0x40012408)
#define ADC_SAMPLING REG32(0x4001240c)

enum {
	// Keep APB1 at HCLK/8 for USART3 and SPI2. ADC1 takes APB2/6.
	DIVIDERS = (6u << 8) | (2u << 14),
	SELECT = 2, SELECTED = 2u << 2, FLASH_TIMING = BIT(4) | 2,
	HSI_PLL = BIT(0) | BIT(1) | BIT(24) | BIT(25),
#if OPENQ5_REVISION >= 23
	// Use the Q5 crystal and the stock multiplier. HSE * 9 = 72 MHz.
	HSE_ON = BIT(16), HSE_READY = BIT(17), HSE_BYPASS = BIT(18),
	MULTIPLY = BIT(16) | (7u << 18), READY = HSI_PLL | HSE_ON | HSE_READY,
	FAST_BRR = (9000000u + 57600u) / 115200u
#else
	// HSI / 2 * 16 = 64 MHz. APB1 remains at 8 MHz.
	MULTIPLY = 14u << 18, READY = HSI_PLL, FAST_BRR = 69
#endif
};

static unsigned last_edge, stepped;
static enum Q5FastGroup previous;
static unsigned intervals[3], duration[3], longest;

static int clock_valid(void) {
	return (CR & READY) == READY && CFGR == (MULTIPLY | DIVIDERS | SELECT | SELECTED) &&
		(ACR & 0x1f) == FLASH_TIMING && (SYSTICK & 7) == 1 && RELOAD == Q5_COUNTER_MASK &&
		USART_BRR == FAST_BRR;
}

int q5_bench_clock_ready(void) {
	return clock_valid() && !(AHB & BIT(10)) && ADC_SAMPLING == 45;
}

// Start only with the outputs off and the independent watchdog running.
// A failure never returns to the parser, including a failed clock switch.
int q5_bench_fast_clock(void) {
	if (!usb_safe() || (CR & (READY | BIT(16))) != 3 || CFGR || (SYSTICK & 7) != 1 ||
			RELOAD != Q5_COUNTER_MASK || USART_BRR != 69)
		return 0;
	unsigned budget = 8192;
	while (!(USART_SR & BIT(6)))
		if (!--budget)
			return 0;
	// SD and ADC must not be running while their input clocks change.
	AHB &= ~BIT(10);  // RCC_AHBENR.SDIOEN, bit 8 is the panel FSMC.
	if (AHB & BIT(10))
		return 0;
	ADC_CONTROL = 0;
#if OPENQ5_REVISION >= 23
	// The stock Q5 uses a crystal, not a bypass clock. HSI stays on.
	if (CR & HSE_BYPASS)
		return 0;
	CR |= HSE_ON;
	budget = 65536;
	while (!(CR & HSE_READY))
		if (!--budget)
			return 0;
#endif
	ACR = FLASH_TIMING;
	if ((ACR & 0x1f) != FLASH_TIMING)
		return 0;
	CFGR = MULTIPLY;
	CR |= BIT(24);
	budget = 65536;
	while (!(CR & BIT(25)))
		if (!--budget)
			return 0;
	// Set bus dividers before raising HCLK. No USB traffic is required
	// during the switch. Any USART framing error still stops the test.
	CFGR = MULTIPLY | DIVIDERS;
	if (CFGR != (MULTIPLY | DIVIDERS))
		return 0;
	CFGR = MULTIPLY | DIVIDERS | SELECT;
	budget = 65536;
	while ((CFGR & 12) != SELECTED)
		if (!--budget)
			return 0;
	__asm volatile ("dsb\n isb" ::: "memory");
#if OPENQ5_REVISION >= 23
	USART_BRR = FAST_BRR;
#endif
	stepped = 0;
	if (!clock_valid() || q5_adc_start())
		return 0;
	// Use the original 55.5-cycle sample time on both thermistors.
	// The 16 pairs take 204 us at 64 MHz or 181.3 us at 72 MHz.
	ADC_SAMPLING = 5 | (5u << 3);
	return q5_bench_clock_ready() && usb_safe();
}

#if OPENQ5_REVISION >= 23
// Only a successful locked WATCH reaches this report. Read the selected
// clock and the actual serial divider after the output locks are checked.
void q5_bench_report_clock(void) {
	char text[80];
	char *p = number(append(text, "CLOCK HSE PLL9 CFGR:"), CFGR);
	p = number(append(p, " BRR:"), USART_BRR);
	number(append(p, " TICKS:"), Q5_FAST_TICKS);
	q5_line(text);
}
#endif

unsigned q5_bench_elapsed(unsigned start) {
	return ((start-COUNTER) & Q5_COUNTER_MASK) / Q5_FAST_TICKS;
}

void q5_bench_delay_us(unsigned us) {
	unsigned start = COUNTER;
	while (q5_bench_elapsed(start) < us) {}
}

int q5_bench_can_step(void) {
	return !stepped || q5_bench_elapsed(last_edge) >= Q5_FAST_STEP_US;
}

#if OPENQ5_REVISION >= 20
unsigned q5_bench_last_edge(void) {
	return last_edge;
}
#endif

// Sample after both rising writes. A delayed tick cannot cause a burst
// of back-to-back step pulses as the planner advances to its next slot.
void q5_bench_did_step(enum Q5FastGroup group) {
	unsigned now = COUNTER;
	if (group && previous == group) {
		unsigned us = ((last_edge-now) & Q5_COUNTER_MASK) / Q5_FAST_TICKS;
		++intervals[group];
		duration[group] += us;
		if (us > longest)
			longest = us;
	}
	last_edge = now;
	stepped = 1;
	previous = group;
}

// One watchdog-terminated motion request per boot. Report after shutdown.
// Both numbers refer to consecutive groups commanded at full rate. They
// measure pulse timing, not the physical position or XY speed of the head.
void q5_bench_report_time(void) {
	char text[96];
	char *p = number(append(text, "FAST US SEEK:"), intervals[Q5_FIRST_HOME]);
	p = number(append(p, "/"), duration[Q5_FIRST_HOME]);
	p = number(append(p, " LEVEL:"), intervals[Q5_LEVELING]);
	p = number(append(p, "/"), duration[Q5_LEVELING]);
	number(append(p, " MAX:"), longest);
	q5_line(text);
}
