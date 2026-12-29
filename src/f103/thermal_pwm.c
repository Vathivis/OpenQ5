#include "thermal_pwm.h"
#ifdef OPENQ5_STOP_GUARD
#include "simulated_stop.h"
#endif
#include "state.h"

#define BED_ENABLED (Q5_U8(Q5_CONFIG + 0x75) == 1)
#define BED_CHANNEL ((int8_t)Q5_U8(Q5_CONFIG + 0x74))
#define FAN_CHANNEL Q5_U8(Q5_DERIVED + 0x31)
#define FAN_START Q5_U8(0x2000a22a)
#define FAN_PHASE Q5_U8(0x2000cc48)
#define HEATER_PHASE Q5_U8(0x2000cc49)
#define LATCHED(i) Q5_U8(0x2000cc50 + (i))
#define SERVICE_TICKS Q5_U32(0x2000ce38)
#define SERVICE_DUE Q5_U8(0x2000ce86)

#define CHANNELS Q5_U8(Q5_DERIVED + 0x14)
#define SAMPLE(i) Q5_U16(0x2000ce30 + 2*(i))
#define SAMPLE_COUNT Q5_U32(0x2000cc4c)
#define SUM(i) Q5_U32(0x2000cc24 + 4*(i))
#define FILTERED(i) Q5_U16(0x2000cd84 + 2*(i))

enum { HOTEND_PORT = 0x40011000, BED_PORT = 0x40010800, FAN_PORT = 0x40010c00 };

#ifdef OPENQ5_CHECK_SAMPLES
void openq5_check_power(void) {
	if (openq5_stopped())
		return;
	// A target can precede the first request. A latched pulse can
	// outlast that request. Check both channels throughout this interval.
	if (!Q5_U32(Q5_EXTRUDERS + 0x30 + 12) && !Q5_U32(Q5_BED + 12) &&
			!Q5_U8(Q5_DUTY) && !Q5_U8(Q5_DUTY + 1) && !LATCHED(0) && !LATCHED(1))
		return;
	for (unsigned i = 0; i < 2; ++i) {
		uint16_t value = FILTERED(i);
		if (!OPENQ5_STOP->samples_ready || value < OPENQ5_STOP->minimum[i] ||
				value > OPENQ5_STOP->maximum) {
			OPENQ5_STOP->sensor_fault = Q5_U8(Q5_HEATERS + 0x21) < 2 ? 2 : 1;
			openq5_request_stop();
			return;
		}
	}
}
#endif

static void begin_pulse(int channel, uintptr_t port, unsigned mask) {
	uint8_t duty = Q5_U8(Q5_DUTY + channel);
#ifdef OPENQ5_COLD_START
	// Continue the ADC and fan cycles. Never latch a heater pulse.
	if (port == HOTEND_PORT || port == BED_PORT)
		duty = 0;
#elif defined(OPENQ5_STOP_GUARD)
	if (port != FAN_PORT && openq5_stopped())
		duty = 0;
#endif
	LATCHED(channel) = duty;
	if (duty)
		Q5_U32(port + 0x10) = mask;
}

static void end_pulse(int channel, uint8_t phase, uintptr_t port, unsigned mask) {
	uint8_t duty = LATCHED(channel);
	if (duty == phase && duty != 255)
		Q5_U32(port + 0x14) = mask;
}

// The DMA slots are in physical order. The running sums omit unused slots.
static void sample_inputs(void) {
	uint32_t n = SAMPLE_COUNT;
	if (CHANNELS) {
		switch (CHANNELS) {
		case 1:
			if (BED_ENABLED)
				SUM(0) += SAMPLE(2) >> 2;
			else
				SUM(0) += SAMPLE(Q5_U8(Q5_CONFIG + 5) <= 100 ? 0 : 1) >> 2;
			break;
		case 2:
			if (BED_ENABLED) {
				uint16_t bed = SAMPLE(2);
				SUM(0) += SAMPLE(Q5_U8(Q5_CONFIG + 5) <= 100 ? 0 : 1) >> 2;
				SUM(1) += bed >> 2;
			} else {
				SUM(0) += SAMPLE(0) >> 2;
				SUM(1) += SAMPLE(1) >> 2;
			}
			break;
		case 3:
			for (unsigned i = 0; i < 3; ++i)
				SUM(i) += SAMPLE(i) >> 2;
			break;
		}
		// Each of the 64 samples loses two low bits before accumulation.
		++n;
		if ((int32_t)n >= 64) {
			for (unsigned i = 0; i < CHANNELS; ++i) {
				FILTERED(i) = SUM(i) >> 4;
				SUM(i) = 0;
			}
#ifdef OPENQ5_CHECK_SAMPLES
			// A zero filter value alone cannot distinguish startup
			// from a completed conversion at the high end of the curve.
			OPENQ5_STOP->samples_ready = CHANNELS == 2 && BED_ENABLED;
			OPENQ5_STOP->samples_changed = 1;
			openq5_check_power();
#endif
			n = 0;
		}
	}
	SAMPLE_COUNT = n;
}

// 0x0f0cc. TIM4 runs heater and fan PWM with independent byte phases.
void q5_pwm_and_adc(void) {
	uint8_t heat = HEATER_PHASE;
	if (!heat) {
#ifdef OPENQ5_CHECK_SAMPLES
		// A command can change the duty after the last window.
		if (Q5_U8(Q5_DUTY) || Q5_U8(Q5_DUTY + 1))
			openq5_check_power();
#endif
		begin_pulse(0, HOTEND_PORT, 8);
		if (BED_ENABLED)
			begin_pulse(BED_CHANNEL, BED_PORT, 1);
	}
	uint8_t fan = FAN_PHASE;
	if (!fan)
		begin_pulse(FAN_CHANNEL, FAN_PORT, 2);

	end_pulse(0, heat, HOTEND_PORT, 8);
	uint8_t startup = FAN_START;
	if (!startup)
		end_pulse(FAN_CHANNEL, fan, FAN_PORT, 2);
	if (BED_ENABLED)
		end_pulse(BED_CHANNEL, heat, BED_PORT, 1);

	++SERVICE_TICKS;
	if (SERVICE_TICKS >= 390) {
		SERVICE_TICKS = 0;
		SERVICE_DUE = 1;
		if (startup)
			FAN_START = startup - 1;
	}
	sample_inputs();
	FAN_PHASE = fan + 1;
	HEATER_PHASE = heat + 1;
}
