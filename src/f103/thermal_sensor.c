#include "thermal_sensor.h"
#include "spi.h"
#include "state.h"
#ifdef OPENQ5_CHECK_SAMPLES
#include "simulated_stop.h"
#endif

#define FILTERED(index) Q5_U16(0x2000cd84 + 2*(index))

// Fitted from the temperature output of the stock sensor routine.
// The first pair sets the origin. Each subsequent pair gives the span
// in ADC counts and the change in degrees C over that span.
typedef struct {
	uint16_t counts;
	float degrees;
} Segment;

static const Segment sensor_1[] = {
	{0, 500}, {92, -200}, {13, -10}, {16, -10}, {19, -10}, {22, -10},
	{27, -10}, {33, -10}, {39, -10}, {47, -10}, {57, -10}, {69, -10},
	{85, -10}, {102, -10}, {123, -10}, {147, -10}, {176, -10}, {205, -10},
	{499, -20}, {586, -20}, {586, -20}, {486, -20}, {331, -20}, {109, -10},
	{43, -5}, {36, -5}, {129, -40}, {17, -35}
};

static const Segment sensor_2[] = {
	{4, 848}, {212, -573}, {212, -47}, {212, -26}, {212, -17}, {212, -14},
	{212, -11}, {212, -10}, {212, -9}, {212, -8}, {212, -8}, {212, -7},
	{212, -8}, {212, -7}, {212, -8}, {212, -9}, {212, -9}, {212, -12},
	{212, -16}, {212, -32}, {48, -17}
};

static const Segment sensor_3[] = {
	{4, 864}, {80, -564}, {48, -30}, {24, -10}, {28, -10}, {32, -10},
	{40, -10}, {44, -10}, {60, -10}, {68, -10}, {84, -10}, {104, -10},
	{120, -10}, {148, -10}, {176, -10}, {204, -10}, {236, -10}, {264, -10},
	{288, -10}, {300, -10}, {584, -20}, {488, -20}, {328, -20}, {192, -20},
	{88, -20}, {40, -20}
};

static const Segment sensor_4[] = {
	{4, 430}, {212, -293}, {212, -30}, {212, -16}, {212, -11}, {212, -9},
	{212, -7}, {212, -7}, {212, -6}, {212, -5}, {212, -5}, {212, -6},
	{212, -5}, {212, -5}, {212, -5}, {212, -6}, {212, -7}, {212, -7},
	{212, -11}, {212, -24}
};

static const Segment sensor_8[] = {
	{0, 1000}, {69, -700}, {10, -10}, {13, -10}, {15, -10}, {18, -10},
	{21, -10}, {26, -10}, {32, -10}, {18, -10}, {69, -10}, {59, -10},
	{72, -10}, {89, -10}, {110, -10}, {134, -10}, {163, -10}, {196, -10},
	{230, -10}, {264, -10}, {294, -10}, {314, -10}, {323, -10}, {312, -10},
	{286, -10}, {248, -10}, {203, -10}, {158, -10}, {117, -10}, {82, -10},
	{57, -10}, {36, -10}, {23, -10}, {14, -10}
};

static const Segment sensor_9[] = {
	{4, 941}, {72, -579}, {72, -63}, {72, -33}, {72, -21}, {72, -16},
	{72, -13}, {72, -10}, {72, -9}, {144, -14}, {144, -12}, {72, -5},
	{72, -4}, {72, -5}, {144, -8}, {72, -3}, {72, -4}, {72, -3},
	{72, -4}, {288, -12}, {72, -2}, {216, -9}, {72, -2}, {72, -3},
	{72, -2}, {144, -6}, {72, -2}, {72, -3}, {72, -2}, {144, -6},
	{72, -2}, {432, -18}, {72, -4}, {72, -3}, {144, -8}, {144, -10},
	{72, -6}, {72, -8}, {72, -10}, {72, -16}, {56, -1}
};

static const Segment sensor_10[] = {
	{4, 704}, {212, -488}, {212, -41}, {212, -23}, {212, -15}, {212, -12},
	{212, -10}, {212, -9}, {212, -7}, {212, -8}, {212, -6}, {212, -7},
	{212, -7}, {212, -6}, {212, -7}, {212, -8}, {212, -8}, {212, -11},
	{212, -14}, {212, -17}
};

static const Segment sensor_11[] = {
	{4, 936}, {140, -636}, {140, -54}, {140, -28}, {140, -19}, {140, -14},
	{140, -12}, {140, -10}, {140, -8}, {140, -8}, {140, -7}, {140, -6},
	{140, -6}, {140, -6}, {245, -8.75}, {245, -8.75}, {245, -8.75}, {245, -8.75},
	{140, -6}, {140, -5}, {140, -6}, {280, -14}, {140, -8}, {140, -10},
	{140, -15}, {96, -18}, {44, -5}
};

static const Segment sensor_12[] = {
	{0, 947}, {144, -648}, {140, -53}, {140, -29}, {140, -19}, {140, -14},
	{140, -11}, {140, -10}, {140, -9}, {280, -14}, {140, -6}, {140, -6},
	{140, -6}, {350, -12.5}, {350, -12.5}, {140, -6}, {420, -15}, {140, -6},
	{280, -14}, {140, -8}, {140, -10}, {140, -15}, {96, -18}, {44, -5}
};

static const Segment sensor_13[] = {
	{0, 0}, {1365, 1}, {62, 9}, {62, 10}, {1043, 210}, {310, 70},
	{459, 100}, {422, 100}, {372, 100}
};

static const Segment sensor_14[] = {
	{4, 938}, {120, -624}, {40, -24}, {40, -18}, {40, -14}, {40, -11},
	{40, -10}, {80, -16}, {80, -12}, {80, -10}, {40, -4}, {40, -5},
	{40, -3}, {80, -8}, {120, -9}, {320, -20}, {120, -6}, {120, -5},
	{120, -6}, {240, -10}, {480, -18}, {160, -5}, {280, -10}, {120, -5},
	{400, -16}, {360, -18}, {160, -12}, {120, -11}, {40, -5}, {40, -6},
	{40, -8}, {80, -36}, {8, -173}
};

static float interpolate(const Segment *curve, unsigned length, int sample) {
	int start = curve[0].counts;
	float degrees = curve[0].degrees;
	for (unsigned i = 1; i < length; ++i) {
		int width = curve[i].counts;
		float change = curve[i].degrees;
		if (sample < start + width)
			return degrees + (sample - start)*change / width;
		degrees += change;
		start += width;
	}
	return degrees;
}

#define CURVE(id) case id: return interpolate(sensor_##id, sizeof(sensor_##id)/sizeof(Segment), sample)

static float thermistor(unsigned type, int sample) {
	switch (type) {
	CURVE(1);
	CURVE(2);
	CURVE(3);
	CURVE(4);
	CURVE(8);
	CURVE(9);
	CURVE(10);
	CURVE(11);
	CURVE(12);
	CURVE(13);
	CURVE(14);
	default:
		// Types 5-7 and 50-52 have no table. Stock next reads address
		// zero, outside the application. Do not invent a temperature.
		__builtin_trap();
	}
}

#ifdef OPENQ5_CHECK_SAMPLES
// The simulated profile admits two type 1 thermistors only. The curve
// decreases with the filter count. Do the float work once, before TIM4.
static unsigned first_count(float limit, int inclusive) {
	unsigned low = 0, high = 4093;
	while (low < high) {
		unsigned mid = (low + high) / 2;
		float reading = thermistor(1, mid);
		if (reading < limit || (inclusive && reading == limit))
			high = mid;
		else
			low = mid + 1;
	}
	return low;
}

int openq5_prepare_sample_limits(void) {
	// Each upper temperature limit gives the lowest permitted count.
	// The common lower limit gives the highest permitted count.
	for (unsigned i = 0; i < 2; ++i) {
		float limit = Q5_F32(Q5_CONFIG + 0x64 + 4*i);
		// A missing limit is zero. A limit at or above the top of
		// the curve would allow a zero ADC count to request power.
		if (!(limit > 0 && limit < thermistor(1, 0)))
			return 0;
		OPENQ5_STOP->minimum[i] = first_count(limit, 1);
	}
	OPENQ5_STOP->maximum = first_count(-10, 0) - 1;
	return 1;
}
#endif

static int thermocouple(unsigned channel) {
	if (channel != 1 && channel != 2)
		return 0;
	uintptr_t select = 0x42230194 + 4*(channel-1);
	Q5_U32(select) = 0;
	uint32_t frame = 0;
	for (unsigned i = 0; i < 4; ++i)
		frame = frame << 8 | q5_spi2_exchange(255);
	Q5_U32(select) = 1;
	if (frame & 0x10000)
		return 20000;
	// Signed 14-bit reading in units of one quarter degree.
	int value = frame >> 18;
	return value & 0x2000 ? value - 0x4000 : value;
}

static int inverted(unsigned type) {
	return (type >= 1 && type <= 12) || type == 14 || (type >= 97 && type <= 99);
}

// 0x30154. The raw sample and temperature use different dispatch tables.
// In particular, type 62 uses the default raw value and a linear scale.
void q5_read_temperature(uintptr_t heater) {
	unsigned type = Q5_U8(heater + 1);
	if (!type)
		Q5_U16(heater + 4) = 25;
	else if (type == 102)
		Q5_U16(heater + 4) = thermocouple(Q5_U8(heater + 2));
	else if (inverted(type) || type == 13 || (type >= 50 && type <= 52) ||
			type == 60 || type == 61 || type == 100) {
		if (Q5_U8(Q5_DERIVED + 0x14)) {
			int adc = (int16_t)FILTERED(Q5_U8(heater + 2));
			Q5_U16(heater + 4) = inverted(type) ? 4092 - adc : adc;
		}
	} else {
		Q5_U16(heater + 4) = 4095;
	}

	int raw = (int16_t)Q5_U16(heater + 4);
	float temperature;
	if (!type)
		temperature = 25;
	else if (type <= 14 || (type >= 50 && type <= 52))
		temperature = thermistor(type, inverted(type) ? 4092 - raw : raw);
	else if (type == 60 || type == 61) {
		temperature = raw * 660.0f / 4096;
		if (type == 61)
			temperature -= 250;
	} else if (type == 62 || type == 100) {
		temperature = raw * 330.0f / 4096;
		if (type == 62)
			temperature -= 50;
	} else if (type == 102) {
		temperature = raw * 0.25f;
	} else {
		// Unsupported types can update the raw sample alone.
		return;
	}
	Q5_F32(heater + 8) = temperature;
}
