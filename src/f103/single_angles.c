#include "single_angles.h"
#include "float_remainder.h"
#include "float_scale.h"
#include "numbers.h"
#include "single.h"
#include "single_runtime.h"

// 0x58974. Reduce to the interval around zero and add back the
// appropriate multiple of pi/6. Bit 3 supplies the final sign.
float q5_atan_kernel(float ratio, unsigned flags) {
	static const float offsets[] = {
		0.0f, 0x1.0c1524p-1f, 0x1.921fb6p+0f, 0x1.0c1524p+0f,
		0x1.921fb6p+0f, 0x1.0c1524p+1f, 0x1.921fb6p+1f, 0x1.4f1a6cp+1f
	};
	if (ratio >= 0x1.126148p-2f) {
		const float root3 = 0x1.bb67aep+0f;
		float top = q5_float_add(q5_float_multiply(ratio, root3), -1.0f);
		ratio = q5_float_divide(top, q5_float_add(ratio, root3));
		flags |= 1;
	}
	if (ratio < -0x1p-12f || ratio >= 0x1.000002p-12f) {
		float square = q5_float_multiply(ratio, ratio);
		float cube = q5_float_multiply(ratio, square);
		float top = q5_float_add(q5_float_multiply(cube, 0x1.07aad4p-1f), ratio);
		float bottom = q5_float_add(q5_float_multiply(0x1.532856p-4f, square), 0x1.b2557p-1f);
		bottom = q5_float_add(q5_float_multiply(bottom, square), 1.0f);
		ratio = q5_float_divide(top, bottom);
	}
	if (flags & 2)
		ratio = -ratio;
	if (flags & 7)
		ratio = q5_float_add(offsets[flags & 7], ratio);
	return flags & 8 ? -ratio : ratio;
}

// 0x38b0c. Keep the signs of both zeros when selecting the quadrant.
float q5_atan2_single(float y, float x) {
	int xc = q5_float_class(x);
	int yc = q5_float_class(y);
	if (yc == Q5_NAN)
		return y;
	if (xc == Q5_NAN)
		return x;
	unsigned flags = float_bits(y) & Q5_F_SIGN ? 8 : 0;
	if (float_bits(x) & Q5_F_SIGN)
		flags ^= 6;
	float ratio;
	if (yc == Q5_INFINITY || xc == Q5_INFINITY) {
		ratio = yc == xc ? 1.0f : 0.0f;
		if (yc == Q5_INFINITY)
			flags ^= 2;
	} else {
		x = __builtin_fabsf(x);
		y = __builtin_fabsf(y);
		if (x < y) {
			ratio = q5_float_divide(x, y);
			flags ^= 2;
		} else {
			ratio = xc < 0 ? q5_float_divide(y, x) : 0.0f;
		}
	}
	return q5_atan_kernel(ratio, flags);
}

// The five separately rounded terms remove one multiple of pi/2.
static float remove_quadrants(float angle, float count) {
	float part = q5_float_multiply(0x1p-14f, count);
	angle = q5_float_subtract(angle, q5_float_multiply(0x1.92p+14f, part));
	angle = q5_float_subtract(angle, q5_float_multiply(0x1.fb4p+2f, part));
	angle = q5_float_subtract(angle, q5_float_multiply(0x1.444p-10f, part));
	angle = q5_float_subtract(angle, q5_float_multiply(0x1.68p-25f, part));
	return q5_float_subtract(angle, q5_float_multiply(0x1.846p-34f, part));
}

static float nearest(float scaled) {
	return q5_float_add(scaled >= 0 ? 0.5f : -0.5f, scaled);
}

// 0x58a68. Large inputs keep the quadrant count in single precision
// until the last reduction.
unsigned q5_reduce_angle_single(float *angle) {
	float count = nearest(q5_float_multiply(0x1.45f306p-1f, *angle));
	q5_float_truncate(&count, 0);
	if (!q5_float_equal(count, 0))
		*angle = remove_quadrants(*angle, count);
	if (count < -0x1p31f || count >= 0x1.000002p31f)
		count = q5_float_remainder(count, 0x1p31f);
	return q5_float_to_int(count) & 3;
}

static float polynomial(float x, unsigned phase) {
	if (x >= -0x1.fffffcp-13f && x < 0x1p-12f)
		return phase & 1 ? 1.0f : x;
	float square = q5_float_multiply(x, x);
	if (phase & 1) {
		float p = q5_float_add(q5_float_multiply(-0x1.649326p-10f, square), 0x1.55406cp-5f);
		p = q5_float_add(q5_float_multiply(p, square), -0x1.ffffbep-2f);
		return q5_float_add(q5_float_multiply(p, square), 1.0f);
	}
	float cube = q5_float_multiply(x, square);
	float p = q5_float_add(q5_float_multiply(-0x1.9918dcp-13f, square), 0x1.110684p-7f);
	p = q5_float_add(q5_float_multiply(p, square), -0x1.555542p-3f);
	return q5_float_add(q5_float_multiply(p, cube), x);
}

// 0x38bd8. Phases 0 and 1 return sine and cosine.
float q5_sine_phase_single(float angle, unsigned phase) {
	float scaled = q5_float_multiply(0x1.45f306p-1f, angle);
	if (__builtin_fabsf(scaled) < 0x1p31f) {
		int32_t count = q5_float_to_int(nearest(scaled));
		if (count)
			angle = remove_quadrants(angle, q5_int_to_float(count));
		phase += count & 3;
	} else {
		int kind = q5_float_class(angle);
		if (kind == Q5_NAN)
			return angle;
		if (kind == Q5_INFINITY) {
			*q5_error_location() = 33;
			return bits_float(0x7fffffff);
		}
		if (kind != Q5_ZERO)
			phase += q5_reduce_angle_single(&angle);
	}
	float value = polynomial(angle, phase);
	return phase & 2 ? -value : value;
}
