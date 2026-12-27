/* F103 angle reduction and the shared sine/cosine kernel. */
#include "angles.h"
#include "numbers.h"

static uint64_t bits(double x) {
	uint64_t word;
	__builtin_memcpy(&word, &x, sizeof(word));
	return word;
}

static double from_bits(uint64_t word) {
	double value;
	__builtin_memcpy(&value, &word, sizeof(value));
	return value;
}

// 0x5f5b2. Clear the bits below the required binary place. The return
// value distinguishes a change from exact, infinite and NaN inputs.
int q5_truncate_double(double *value, int precision) {
	uint64_t word = bits(*value);
	int exponent = (word >> 52) & 2047;
	if (exponent == 2047)
		return word << 12 ? 2 : 1;
	if (!(word << 1))
		return 0;
	int remove = 1075 - exponent - precision;
	if (remove < 1)
		return 0;
	uint64_t mask = remove >= 53 ? INT64_MAX : (UINT64_C(1) << remove) - 1;
	*value = from_bits(word & ~mask);
	return (word & mask) || remove >= 53 ? -1 : 0;
}

// Remove the multiple of pi/2 in pieces. The original code rounds each
// multiplication and subtraction separately, even at right angles.
static double remainder_angle(double x, double n) {
	if (n != 0) {
		double part = n * 0x1p-28;
		x -= part * 0x1.921fb5p+28;
		x -= part * 0x1.110b46p+2;
		x -= part * 0x1.1a6262p-26;
		x -= part * 0x1.3145cp-50;
		x -= part * 0x1.b839a2p-76;
	}
	return x;
}

static double nearest_quadrant(double angle) {
	double scaled = angle * 0x1.45f306dc9c883p-1;
	return scaled + (scaled < 0 ? -0.5 : 0.5);
}

// 0x58810. The full integer can be too large for a signed conversion.
// For a representable integer, only two significand bits affect the result.
unsigned q5_reduce_angle(double *angle) {
	double turns = nearest_quadrant(*angle);
	q5_truncate_double(&turns, 0);
	*angle = remainder_angle(*angle, turns);
	uint64_t word = bits(turns);
	int exponent = (int)((word >> 52) & 2047) - 1023;
	if (exponent < 0 || exponent >= 54)
		return 0;
	uint64_t mantissa = (word & ((UINT64_C(1) << 52) - 1)) | (UINT64_C(1) << 52);
	unsigned low = exponent > 52 ? mantissa << 1 : mantissa >> (52-exponent);
	return (word >> 63 ? 0u-low : low) & 3;
}

static double cosine(double square) {
	double p = 0x1.1ba39100a2609p-29;
	p = p*square - 0x1.27df9c661a83bp-22;
	p = p*square + 0x1.a019f9030ac63p-16;
	p = p*square - 0x1.6c16c1651fbf6p-10;
	p = p*square + 0x1.55555555502b1p-5;
	p = p*square - 0x1.fffffffffffaep-2;
	return q5_double_add(p*square, 1);
}

static double sine(double x, double square) {
	double p = 0x1.5d810c32f8fb0p-33;
	p = p*square - 0x1.ae5e1a1730c8fp-26;
	p = p*square + 0x1.71de34fe4ad4dp-19;
	p = p*square - 0x1.a01a019b5e33ep-13;
	p = p*square + 0x1.111111110f0fap-7;
	p = p*square - 0x1.5555555555542p-3;
	return q5_double_add(p*(x*square), x);
}

// 0x384ec. Phase 0 selects sine. Phase 1 selects cosine.
double q5_sine_phase(double angle, unsigned phase) {
	uint64_t magnitude = bits(angle) & INT64_MAX;
	if (magnitude > UINT64_C(0x7ff0000000000000))
		return angle;
	if (magnitude == UINT64_C(0x7ff0000000000000)) {
		q5_math_domain_error();
		return from_bits(INT64_MAX);
	}
	if (__builtin_fabs(angle * 0x1.45f306dc9c883p-1) < 2147483646.5) {
		int32_t n = q5_double_to_int(nearest_quadrant(angle));
		angle = remainder_angle(angle, n);
		phase += n;
	} else {
		phase += q5_reduce_angle(&angle);
	}
	double value;
	if (__builtin_fabs(angle) < 0x1p-27)
		value = phase & 1 ? 1 : angle;
	else {
		double square = angle*angle;
		value = phase & 1 ? cosine(square) : sine(angle, square);
	}
	return phase & 2 ? -value : value;
}
