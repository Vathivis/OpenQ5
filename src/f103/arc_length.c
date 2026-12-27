#include "arc_length.h"
#include "float_scale.h"
#include "numbers.h"
#include "numeric_arithmetic.h"
#include "numeric_scale.h"
#include "single.h"
#include "single_runtime.h"

// Power of two removed from both inputs. Stock uses 2 when the
// even half-exponent would be zero, so a scaled result is unambiguous.
static int scaling(int exponent) {
	int power = 2*(exponent / 4);
	return power ? power : 2;
}

// 0x58524. Separate the exponents before forming squares. Once x is
// the larger magnitude, add y/(x/y + sqrt(1 + (x/y)^2)) to x. The
// near-equal branch evaluates that denominator around x/y = 1.
float q5_scaled_hypot_single(float x, float y, int *power) {
	int16_t ex, ey;
	int xc = q5_float_unpack(&ex, &x);
	int yc = q5_float_unpack(&ey, &y);
	*(volatile int *)power = 0;
	if (xc == Q5_INFINITY || yc == Q5_INFINITY)
		return bits_float(Q5_F_INFINITY);
	if (xc == Q5_NAN || yc == Q5_NAN)
		return xc == Q5_NAN ? x : y;
	if (x < 0)
		x = -x;
	if (y < 0)
		y = -y;
	if (!yc && !xc)
		return 0;
	if (yc && (!xc || ex < ey || (ex == ey && x < y))) {
		float t = x;
		x = y;
		y = t;
		int16_t e = ex;
		ex = ey;
		ey = e;
	}
	int scale = scaling(ex);
	*(volatile int *)power = scale;
	q5_float_scale(&x, ex - scale);
	q5_float_scale(&y, ey - scale);
	float diff = q5_float_subtract(x, y);
	if (q5_float_equal(diff, x))
		return diff;
	float denominator;
	if (y < diff) {
		float ratio = q5_float_divide(x, y);
		float square = q5_float_multiply(ratio, ratio);
		denominator = q5_float_add(ratio, q5_sqrt_single(q5_float_add(square, 1.0f)));
	} else {
		float d = q5_float_divide(diff, y);
		float t = q5_float_multiply(q5_float_add(2.0f, d), d);
		float root = q5_sqrt_single(q5_float_add(2.0f, t));
		float correction = q5_float_divide(t, q5_float_add(bits_float(0x3fb504f3), root));
		correction = q5_float_add(correction, bits_float(0x376389f3));
		denominator = q5_float_add(q5_float_add(correction, d), bits_float(0x401a8241));
	}
	return q5_float_add(q5_float_divide(y, denominator), x);
}

// 0x58300. Keep the two precisions separate for their rounding rules
// and their different splits of 1 + sqrt(2).
double q5_scaled_hypot_double(double x, double y, int *power) {
	int16_t ex, ey;
	int xc = q5_double_unpack(&ex, &x);
	int yc = q5_double_unpack(&ey, &y);
	*(volatile int *)power = 0;
	if (xc == Q5_INFINITY || yc == Q5_INFINITY)
		return bits_double(Q5_D_INFINITY);
	if (xc == Q5_NAN || yc == Q5_NAN)
		return xc == Q5_NAN ? x : y;
	if (x < 0)
		x = -x;
	if (y < 0)
		y = -y;
	if (!yc && !xc)
		return 0;
	if (yc && (!xc || ex < ey || (ex == ey && x < y))) {
		double t = x;
		x = y;
		y = t;
		int16_t e = ex;
		ex = ey;
		ey = e;
	}
	int scale = scaling(ex);
	*(volatile int *)power = scale;
	q5_double_scale(&x, ex - scale);
	q5_double_scale(&y, ey - scale);
	double diff = q5_double_subtract(x, y);
	if (q5_double_equal(x, diff))
		return diff;
	double denominator;
	if (y < diff) {
		double ratio = q5_double_divide(x, y);
		double square = q5_double_multiply(ratio, ratio);
		denominator = q5_double_add(q5_sqrt_double(q5_double_add(square, 1.0)), ratio);
	} else {
		double d = q5_double_divide(diff, y);
		double t = q5_double_multiply(q5_double_add(2.0, d), d);
		double root = q5_sqrt_double(q5_double_add(2.0, t));
		double correction = q5_double_divide(t, q5_double_add(0x1.6a09e667f3bcdp+0, root));
		correction = q5_double_add(correction, 0x1.c713e5d623e2bp-17);
		denominator = q5_double_add(q5_double_add(correction, d), 0x1.3504816f0068ep+1);
	}
	return q5_double_add(q5_double_divide(y, denominator), x);
}

// 0x31b64
float q5_hypot_single(float x, float y) {
	int power;
	float length = q5_scaled_hypot_single(x, y, &power);
	if (power) {
		int kind = q5_float_scale(&length, power);
		if (kind == Q5_ZERO || kind == Q5_INFINITY)
			*q5_error_location() = 34;
	}
	return length;
}

// 0x318b8
double q5_hypot_double(double x, double y) {
	int power;
	double length = q5_scaled_hypot_double(x, y, &power);
	if (power) {
		int kind = q5_double_scale(&length, power);
		if (kind == Q5_ZERO || kind == Q5_INFINITY)
			*q5_error_location() = 34;
	}
	return length;
}
