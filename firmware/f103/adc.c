// Keep the DIAG-02 image reproducible. Reuse its touch driver, formatting,
// ADC conversion and type 1 table. Only this application calibrates ADC1.
#define diag_temperatures diag02_temperatures
#include "../../diagnostic/f103/sensors.c"
#undef diag_temperatures
#include "firmware.h"
#if OPENQ5_REVISION >= 18
#include "bench_clock.h"
#endif

static const char *fault;

static void power_up(void) {
	REG32(RCC + 0x0c) = BIT(9);
	REG32(RCC + 0x0c) = 0;
	APB2 |= BIT(9);
	(void)APB2;
	REG32(ADC1 + 0x0c) = 63;
	ADC_CR2 = ADC_MODE;
	// HSI 8 MHz with PCLK2 / 2. Wait for stabilization and at least
	// two ADC clock cycles before calibration (RM0008 sections 11.3-4).
#if OPENQ5_REVISION >= 18
	// Scale the 8 MHz delay loop with HCLK. Allow at least 10 us.
	diag_delay_us((REG32(RCC+4) & 12u) == 8 ? 10*Q5_FAST_TICKS : 10);
#else
	diag_delay_us(10);
#endif
}

static int calibrate(unsigned bit) {
	ADC_CR2 = ADC_MODE | bit;
	for (unsigned i = 0; i < 8192; ++i)
		if (!(ADC_CR2 & bit))
			return 1;
	ADC_CR2 = 0;
	return 0;
}

static const char *calibration(void) {
	if (!calibrate(BIT(3)))
		return "ADC RESET TIMEOUT";
	if (!calibrate(BIT(2)))
		return "ADC CAL TIMEOUT";
	return 0;
}

const char *q5_adc_start(void) {
	power_up();
	fault = calibration();
	return fault;
}

static const char *acquire(Q5Sample *out, unsigned timing) {
	unsigned sums[2] = {0, 0};
	out->minimum[0] = out->minimum[1] = 4095;
	out->maximum[0] = out->maximum[1] = out->rail = 0;
	out->value[0] = out->value[1] = 0;
	REG32(ADC1 + 0x0c) = timing | (timing << 3);
	for (unsigned i = 0; i < 64; ++i) {
		for (unsigned j = 0; j < 2; ++j) {
			int v = sample(11-j);
			if (v < 0) {
				ADC_CR2 = 0;
				out->rail = 3;
				return "ADC READ TIMEOUT";
			}
			if (v < 4 || v >= 4092)
				out->rail |= 1u << j;
			if (v < out->minimum[j])
				out->minimum[j] = v;
			if (v > out->maximum[j])
				out->maximum[j] = v;
			// Match the stock 64-sample filter before interpolation.
			sums[j] += (unsigned)v >> 2;
		}
	}
	for (unsigned i = 0; i < 2; ++i)
		out->value[i] = sums[i] >> 4;
	return 0;
}

// ADC1 channel 17 sees the chip reference. Report its raw 12-bit mean,
// with no adjustment to either thermistor. The reference has part spread.
static const char *reference(unsigned *mean) {
	REG32(ADC1+0x0c) = 63 | (7u << 21);
	ADC_CR2 = ADC_MODE | BIT(23);
	diag_delay_us(50);
	unsigned sum = 0;
	for (unsigned i = 0; i <= 32; ++i) {
		ADC_SR = 0;
		REG32(ADC1+0x34) = 17;
		ADC_CR2 = ADC_MODE | BIT(23) | BIT(22);
		unsigned budget = 2048;
		while (!(ADC_SR & BIT(1))) {
			if (!--budget) {
				ADC_CR2 = 0;
				return "ADC REF TIMEOUT";
			}
		}
		unsigned v = REG32(ADC1+0x4c) & 4095;
		if (i)
			sum += v;
	}
	ADC_CR2 = ADC_MODE;
	*mean = (sum+16)/32;
	return 0;
}

const char *q5_adc_compare(Q5Comparison *result) {
	// Test only with all outputs inhibited. No uncalibrated measurement
	// is published to the live temperature state.
	if (!usb_safe())
		return "OUTPUT LOCK ERROR";
	power_up();
	// First take the same 239.5-cycle readings as DIAG-02. Repeat at
	// that timing and at the stock 55.5-cycle sample time after CAL.
	fault = acquire(&result->raw, 7);
	if (!fault)
		fault = calibration();
	if (!fault)
		fault = acquire(&result->calibrated, 7);
	if (!fault)
		fault = acquire(&result->shorter, 5);
	if (!fault)
		fault = reference(&result->reference);
	REG32(ADC1 + 0x0c) = 63;
	return fault;
}

void q5_sense(Q5State *app) {
	DiagReadings *r = &app->io;
	Q5Sample *s = &app->adc;
	if (!fault)
		fault = acquire(s, 7);
	if (fault) {
		s->rail = 3;
		r->temperature[0] = r->temperature[1] = INVALID_TEMP;
		append(append(r->tool, "TOOL "), fault);
		append(append(r->bed, "BED  "), fault);
		return;
	}
	r->temperature[0] = format_reading(r->tool, "TOOL ", s->value[0], s->rail & 1);
	r->temperature[1] = format_reading(r->bed, "BED  ", s->value[1], s->rail & 2);
}

#if OPENQ5_REVISION >= 8
// Match the stock reduction of the two least significant bits.
// Read 16 new pairs for each check. The locked scan checks every 4 ms.
// A moving test checks once per scheduled interval, before its pulse.
static int permitted(int tool, int bed) {
#if OPENQ5_REVISION >= 19
	return q5_cold_channels(tool, bed);
#else
	return tool >= 120 && tool <= 320 && bed >= 120 && bed <= 320 &&
		tool-bed <= 50 && bed-tool <= 50;
#endif
}

#if OPENQ5_REVISION >= 22
const char *q5_dma_sense(DiagReadings *panel, Q5DmaSample *out) {
	if (fault)
		return "ADC FAULT";
	if (!q5_adc_dma(panel, out)) {
		fault = "ADC DMA";
		return fault;
	}
	return out->rail ? "ADC RAIL" : 0;
}

const char *q5_cold_window(Q5ColdScan *stats, DiagReadings *panel) {
	Q5DmaSample sample;
	const char *error = q5_dma_sense(panel, &sample);
	if (error)
		return error;
	if (!permitted(estimate(sample.first[0]), estimate(sample.first[1])))
		++stats->single;
	int t = estimate(sample.value[0]), b = estimate(sample.value[1]);
#if OPENQ5_REVISION >= 25
	stats->tool = t;
	stats->bed = b;
#endif
#else
const char *q5_cold_window(Q5ColdScan *stats) {
	unsigned tool = 0, bed = 0;
	if (fault)
		return "ADC FAULT";
	for (unsigned i = 0; i < 16; ++i) {
		int t = sample(11);
		int b = t < 0 ? -1 : sample(10);
		if (b < 0) {
			ADC_CR2 = 0;
			fault = "ADC READ TIMEOUT";
			return "ADC TIMEOUT";
		}
		if (t < 4 || t >= 4092 || b < 4 || b >= 4092)
			return "ADC RAIL";
#if OPENQ5_REVISION < 20
		// 3847 through 4012 are exactly the type 1 table counts
		// between 32.0 C and 0 C. Check every individual conversion
		// before averaging. A single hot reading always stops the test.
		if (t < 3847 || b < 3847)
			return "ADC HOT";
		if (t > 4012 || b > 4012)
			return "ADC COLD";
#endif
		// In DEV-20 the short scan provides telemetry. The separate
		// 64-pair check still qualifies the printer before motion.
		if (!i && !permitted(estimate(t), estimate(b)))
			++stats->single;
		tool += (unsigned)t >> 2;
		bed += (unsigned)b >> 2;
	}
	int t = estimate(tool >> 2), b = estimate(bed >> 2);
#endif
	unsigned difference = t >= b ? t-b : b-t;
	if (difference > stats->difference)
		stats->difference = difference;
#if OPENQ5_REVISION < 20
	if (!permitted(t, b))
#if OPENQ5_REVISION >= 19
		return "ADC WINDOW";
#else
		return difference > 50 ? "ADC DIFFERENCE" : "ADC WINDOW";
#endif
#endif
	++stats->windows;
	return 0;
}
#elif defined(OPENQ5_DESCENT)
// One fresh tool/bed pair per step during the short cold direction test.
// A full 64-pair scan takes longer than one step interval. Keep the
// filtered preflight and never feed a single pair to the heat controller.
int q5_cold_pair(void) {
	if (fault)
		return 0;
	int t = sample(11);
	int b = t < 0 ? -1 : sample(10);
	if (b < 0) {
		ADC_CR2 = 0;
		fault = "ADC READ TIMEOUT";
		return 0;
	}
	if (t < 4 || t >= 4092 || b < 4 || b >= 4092)
		return 0;
	t = estimate(t);
	b = estimate(b);
	return t >= 120 && t <= 320 && b >= 120 && b <= 320 &&
		t-b <= 50 && b-t <= 50;
}
#endif
