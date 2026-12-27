#ifndef OPENQ5_FLOAT_SCALE_H
#define OPENQ5_FLOAT_SCALE_H

#include <stdint.h>

enum {
	Q5_F_SIGN = 0x80000000u,
	Q5_F_UNIT = 0x00800000u,
	Q5_F_FRACTION = 0x007fffffu,
	Q5_F_INFINITY = 0x7f800000u
};

static inline uint32_t float_bits(float value) {
	uint32_t word;
	__builtin_memcpy(&word, &value, sizeof(word));
	return word;
}

static inline float bits_float(uint32_t word) {
	float value;
	__builtin_memcpy(&value, &word, sizeof(value));
	return value;
}

int q5_double_class(double value);
int q5_float_normalize(float *value);
int q5_float_unpack(int16_t *power, float *value);
int q5_float_scale(float *value, int power);
int q5_float_truncate(float *value, int power);

#endif
