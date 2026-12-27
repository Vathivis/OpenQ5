#include "probe.h"
#include "numbers.h"
#include "single.h"
#include "single_runtime.h"
#include "state.h"

// Keep the order of the single-precision operations. In particular,
// the three mixed products do not always use the same operand order.
static float sum(float a, float b, float c) {
	return q5_float_add(q5_float_add(q5_float_add(0, a), b), c);
}

static float products(float a, float b, float c) {
	return q5_float_add(q5_float_add(q5_float_add(a, 0), b), c);
}

static float mul(float a, float b) {
	return q5_float_multiply(a, b);
}

// 0x34534. Solve the normal equations for the plane through the three
// stored probe offsets. A singular matrix uses the stock division result.
float q5_probe_result(float x, float y) {
	float x0 = Q5_F32(Q5_MIRROR + 0x330), y0 = Q5_F32(Q5_MIRROR + 0x334);
	float x1 = Q5_F32(Q5_MIRROR + 0x338), y1 = Q5_F32(Q5_MIRROR + 0x33c);
	float x2 = Q5_F32(Q5_MIRROR + 0x340), y2 = Q5_F32(Q5_MIRROR + 0x344);
	float z0 = Q5_F32(Q5_MIRROR + 0x40c), z1 = Q5_F32(Q5_MIRROR + 0x410);
	float z2 = Q5_F32(Q5_MIRROR + 0x414);
	float sx = sum(x0, x1, x2), sy = sum(y0, y1, y2), sz = sum(z0, z1, z2);
	float xx = products(mul(x0, x0), mul(x1, x1), mul(x2, x2));
	float xy = products(mul(y0, x0), mul(y1, x1), mul(x2, y2));
	float yy = products(mul(y0, y0), mul(y1, y1), mul(y2, y2));
	float xz = products(mul(z0, x0), mul(z1, x1), mul(z2, x2));
	float yz = products(mul(z0, y0), mul(z1, y1), mul(z2, y2));

	// Cofactors of the symmetric matrix with rows (xx,xy,sx),
	// (xy,yy,sy) and (sx,sy,3).
	float a = q5_float_subtract(mul(3, yy), mul(sy, sy));
	float b = q5_float_subtract(mul(sx, sy), mul(3, xy));
	float c = q5_float_subtract(mul(xy, sy), mul(yy, sx));
	float d = q5_float_subtract(mul(3, xx), mul(sx, sx));
	float e = q5_float_subtract(mul(xy, sx), mul(xx, sy));
	float f = q5_float_subtract(mul(yy, xx), mul(xy, xy));
	float det = q5_float_add(mul(xy, b), q5_float_add(mul(a, xx), mul(sx, c)));

	float dx = q5_float_add(mul(xz, a), q5_float_add(mul(b, yz), mul(c, sz)));
	float dy = q5_float_add(mul(xz, b), q5_float_add(mul(d, yz), mul(e, sz)));
	float bias = q5_float_add(mul(xz, c), q5_float_add(mul(e, yz), mul(f, sz)));
	float height_x = mul(q5_float_divide(dx, det), x);
	float height_y = mul(q5_float_divide(dy, det), y);
	return q5_float_add(q5_float_divide(bias, det), q5_float_add(height_y, height_x));
}
