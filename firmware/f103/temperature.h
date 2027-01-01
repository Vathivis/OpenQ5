#ifndef OPENQ5_NATIVE_TEMPERATURE_H
#define OPENQ5_NATIVE_TEMPERATURE_H

#include <stdint.h>

// Portable controller. The bench checks requested duty before driving PA0.
// Both channels share one fault latch. Temperature units are 0.1 C.
enum Q5HeatFault {
	Q5_HEAT_OK, Q5_HEAT_PROFILE, Q5_HEAT_INPUT, Q5_HEAT_LIMIT, Q5_HEAT_CLOCK,
	Q5_HEAT_SLOW, Q5_HEAT_LOST, Q5_HEAT_HIGH, Q5_HEAT_OFF_RISE, Q5_HEAT_STOP
};

typedef struct {
	unsigned mode, maximum;
	int32_t kp, ki, kd;  // PID coefficients multiplied by 1000
} Q5HeatGain;

typedef struct {
	Q5HeatGain gain;
	int32_t integral, history[3], base;
	unsigned cursor, stage, started;
#if OPENQ5_REVISION >= 14
	uint8_t away, stable;
	uint16_t observed_target;
	unsigned requested_at;
#else
	unsigned away, stable;
#endif
} Q5Regulator;

typedef struct {
	unsigned fault, which, samples, at;
	int32_t temperature[2], target[2];
	unsigned duty[2];
	Q5Regulator loop[2];
} Q5Thermal;

// Decode the version 16 settings block. The input must contain all 0x44c
// checksum bytes. On failure neither output record can be used.
int q5_heat_settings(const uint8_t *e, Q5HeatGain gain[2]);

// Channel 0 is the tool, channel 1 is the bed. The owner supplies a new
// pair of readings every 100 ms and checks freshness between samples.
// A fault requires a new initialization and fresh readings.
int q5_heat_init(Q5Thermal *t, const Q5HeatGain gain[2], unsigned now);
int q5_heat_guard(Q5Thermal *t, unsigned now, unsigned stop);
int q5_heat_sample(Q5Thermal *t, unsigned now, int tool, int bed, unsigned bad);
int q5_heat_set(Q5Thermal *t, unsigned channel, int target, unsigned now);
int q5_heat_ready(const Q5Thermal *t, unsigned channel, unsigned now);
// Preserve the behavior of archived images and explicit legacy previews.
#if defined(OPENQ5_REVISION) && OPENQ5_REVISION < 27
enum { Q5_FEED_MIN = 1700 };
#else
enum { Q5_FEED_MIN = 1750 };
#endif
int q5_extrusion_ready(const Q5Thermal *t, unsigned now);

#endif
