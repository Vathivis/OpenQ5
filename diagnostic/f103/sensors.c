// Read-only diagnostics. No heater targets and no use of saved calibration.
#include "diagnostic.h"

#define ADC1 0x40012400u
#define ADC_SR REG32(ADC1)
#define ADC_CR2 REG32(ADC1 + 8)
#define ADC_MODE (BIT(0) | (7u << 17) | BIT(20))
#define SPI2 0x40003800u
#define SPI_SR REG16(SPI2 + 8)
#define SPI_DR REG16(SPI2 + 12)
#define TOUCH_SELECT BIT(7)
#define FLASH_SELECT BIT(12)

// The longest display line, "TOOL -55.0 C  ADC 4092", fits in 32 bytes.
char *append(char *p, const char *text) {
	while (*text)
		*p++ = *text++;
	*p = 0;
	return p;
}

char *number(char *p, unsigned value) {
	char reversed[10];
	unsigned count = 0;
	do {
		reversed[count++] = '0'+value%10;
		value /= 10;
	} while (value);
	while (count)
		*p++ = reversed[--count];
	*p = 0;
	return p;
}

static void spi_start(void) {
	REG32(RCC + 0x10) = BIT(14);
	REG32(RCC + 0x10) = 0;
	APB1 |= BIT(14);
	(void)APB1;
	pin_mode(GPIOB, 13, 10);
	pin_mode(GPIOB, 14, 8);
	pin_mode(GPIOB, 15, 10);
	// SPI2 mode 3, master, software NSS, HSI / 16.
	REG16(SPI2) = 0x307 | (3u << 3);
	REG16(SPI2) |= BIT(6);
}

void diag_sensors_start(void) {
	// Do not send a command to the serial flash on the shared SPI bus.
	BSRR(GPIOB) = FLASH_SELECT | BIT(14);
	BSRR(GPIOA) = TOUCH_SELECT;
	pin_mode(GPIOB, 12, 2);
	pin_mode(GPIOA, 7, 2);
	pin_mode(GPIOC, 1, 0);  // tool, ADC1 input 11
	pin_mode(GPIOC, 0, 0);  // bed, ADC1 input 10
	// Q5 tower switches and removable probe. Use external board bias.
	pin_mode(GPIOA, 15, 4);
	pin_mode(GPIOA, 12, 4);
	pin_mode(GPIOC, 4, 4);
	pin_mode(GPIOA, 11, 4);
	spi_start();
}

static int sample(unsigned channel) {
	ADC_SR = 0;
	REG32(ADC1 + 0x34) = channel;
	ADC_CR2 = ADC_MODE | BIT(22);
	for (unsigned i = 0; i < 2048; ++i)
		if (ADC_SR & BIT(1))
			return REG32(ADC1 + 0x4c) & 4095;
	return -1;
}

// Integer tenths of a degree. These endpoints are the cumulative
// type 1 segments in src/f103/thermal_sensor.c. Never extrapolate.
static int estimate(unsigned sample) {
	static const struct {
		uint16_t count;
		int16_t celsius;
	} curve[] = {
		{0,500}, {92,300}, {105,290}, {121,280}, {140,270}, {162,260},
		{189,250}, {222,240}, {261,230}, {308,220}, {365,210}, {434,200},
		{519,190}, {621,180}, {744,170}, {891,160}, {1067,150}, {1272,140},
		{1771,120}, {2357,100}, {2943,80}, {3429,60}, {3760,40}, {3869,30},
		{3912,25}, {3948,20}, {4077,-20}, {4094,-55}
	};
	for (unsigned i = 1; i < sizeof(curve)/sizeof(curve[0]); ++i) {
		if (sample > curve[i].count)
			continue;
		int delta = sample - curve[i-1].count;
		int span = curve[i].count - curve[i-1].count;
		int drop = 10*(curve[i-1].celsius - curve[i].celsius);
		return 10*curve[i-1].celsius - (delta*drop + span/2)/span;
	}
	return -550;
}

char *decimal(char *p, int t) {
	if (t < 0) {
		*p++ = '-';
		t = -t;
	}
	p = number(p, t/10);
	*p++ = '.';
	*p++ = '0'+t%10;
	*p = 0;
	return p;
}

static int format_reading(char *out, const char *name, unsigned count, int rail) {
	char *p = append(out, name);
	int t = rail ? INVALID_TEMP : estimate(count);
	p = rail ? append(p, "RANGE") : append(decimal(p, t), " C");
	number(append(p, "  ADC "), count);
	return t;
}

void diag_temperatures(DiagReadings *r) {
	// Single conversions at PCLK2 / 2. A new request must produce
	// its own samples. Never report stale data after a timeout.
	REG32(RCC + 0x0c) = BIT(9);
	REG32(RCC + 0x0c) = 0;
	APB2 |= BIT(9);
	(void)APB2;
	REG32(ADC1 + 0x0c) = 0x3f;  // 239.5 cycles for PC0 and PC1
	ADC_CR2 = ADC_MODE;
	diag_delay_us(10);
	unsigned tool = 0, bed = 0;
	int bad_tool = 0, bad_bed = 0;
	for (unsigned i = 0; i < 64; ++i) {
		int t = sample(11);
		int b = t < 0 ? -1 : sample(10);
		if (b < 0) {
			ADC_CR2 = 0;
			r->temperature[0] = r->temperature[1] = INVALID_TEMP;
			append(r->tool, "TOOL ADC TIMEOUT");
			append(r->bed, "BED  ADC TIMEOUT");
			return;
		}
		bad_tool |= t < 4 || t >= 4092;
		bad_bed |= b < 4 || b >= 4092;
		tool += t >> 2;
		bed += b >> 2;
	}
	ADC_CR2 = 0;
	r->temperature[0] = format_reading(r->tool, "TOOL ", tool >> 4, bad_tool);
	r->temperature[1] = format_reading(r->bed, "BED  ", bed >> 4, bad_bed);
}

static int exchange(unsigned data) {
	unsigned budget = 1024;
	while (!(SPI_SR & BIT(1)))
		if (!--budget)
			return -1;
	SPI_DR = data;
	budget = 1024;
	while (!(SPI_SR & BIT(0)))
		if (!--budget)
			return -1;
	return SPI_DR & 255;
}

static int axis(unsigned command) {
	BSRR(GPIOA) = TOUCH_SELECT << 16;
	int high = exchange(command) < 0 ? -1 : exchange(0);
	int low = high < 0 ? -1 : exchange(0);
	unsigned budget = 1024;
	while ((SPI_SR & BIT(7)) && --budget) {}
	BSRR(GPIOA) = TOUCH_SELECT;
	return !budget || low < 0 ? -1 : ((high << 8 | low) >> 3) & 4095;
}

void diag_touch(DiagReadings *r) {
	int y = axis(0x90);
	int x = y < 0 ? -1 : axis(0xd0);
	r->x = r->y = 0;
	r->touch_error = x < 0;
	if (x < 0) {
		// Both selects are high. Reset the controller before another
		// request can pick up a reply from the failed transfer.
		spi_start();
		append(r->touch, "TOUCH SPI TIMEOUT");
	} else if (x < 11 || y < 11 || x > 4084 || y > 4084) {
		append(r->touch, "TOUCH RELEASED");
	} else {
		r->x = x;
		r->y = y;
		char *p = number(append(r->touch, "TOUCH X:"), x);
		number(append(p, " Y:"), y);
	}
}
