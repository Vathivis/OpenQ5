/* The queue producers and q5_delta_towers use separate correction
 * caches. Each cache holds the sample age, last Z and applied change. */
#ifndef OPENQ5_MOTION_TOWERS_H
#define OPENQ5_MOTION_TOWERS_H

#include "correction.h"
#include "numbers.h"
#include "numeric_arithmetic.h"
#include "report.h"
#include "single.h"
#include "state.h"

static inline int tower_error(unsigned tower, unsigned reason) {
	static const char *const errors[3][5] = {
		{"Apos y steps ", "Apos y square ", "Apos x steps ", "Apos x square ", "A hit floor"},
		{"Bpos y steps ", "Bpos y square ", "Bpos x steps ", "Bpos x square ", "B hit floor"},
		{"Cpos y steps ", "Cpos y square ", "Cpos x steps ", "Cpos x square ", "C hit floor"}
	};
	q5_error_line(errors[tower][reason]);
	return 0;
}

static inline uint32_t tower_magnitude(int32_t value) {
	return value < 0 ? 0u - (uint32_t)value : (uint32_t)value;
}

static inline int motion_towers(uintptr_t cache, const int32_t xyz[3], int32_t height[3]) {
	if ((int32_t)++Q5_U32(cache) >= 15 || Q5_I32(cache + 4) != xyz[2]) {
		Q5_U32(cache) = 0;
		Q5_I32(cache + 4) = xyz[2];
		Q5_I32(cache + 8) = q5_z_correction((const Q5Correction *)Q5_MOTION, xyz[0], xyz[1], xyz[2]);
	}
	int32_t z = (int32_t)((uint32_t)xyz[2] + Q5_U32(cache + 8));
	int single = Q5_MOTION_FLAGS & 128;
	for (unsigned i = 0; i < 3; ++i) {
		uintptr_t rod = 0x20002050 + 4*i;
		int32_t dy = (int32_t)(Q5_U32(0x2000206c + 8*i) - (uint32_t)xyz[1]);
		int32_t dx = (int32_t)(Q5_U32(0x20002068 + 8*i) - (uint32_t)xyz[0]);
		if (single) {
			float y = q5_int_to_float(dy), x = q5_int_to_float(dx);
			float square = q5_float_subtract(Q5_F32(rod), q5_float_multiply(y, y));
			square = q5_float_subtract(square, q5_float_multiply(x, x));
			if (!(square >= 0.0f))
				return 0;
			double h = q5_double_add(q5_float_to_double(q5_sqrt_single(square)), 0.5);
			height[i] = q5_double_to_int(q5_floor_double(q5_double_add(h, q5_int_to_double(z))));
		} else {
			double square = q5_uint_to_double(Q5_U32(rod));
			double y = q5_uint_to_double(tower_magnitude(dy));
			if (y > 65534)
				return tower_error(i, 0);
			if (square < y*y)
				return tower_error(i, 1);
			square = q5_double_subtract(square, y*y);
			double x = q5_uint_to_double(tower_magnitude(dx));
			if (x > 65534)
				return tower_error(i, 2);
			if (square < x*x)
				return tower_error(i, 3);
			double h = q5_sqrt_double(q5_double_subtract(square, x*x));
			height[i] = q5_double_to_int(q5_double_add(q5_int_to_double(z), h));
		}
		if (height[i] < Q5_I32(0x20002064) && !(Q5_MOTION_FLAGS & 64))
			return single ? 0 : tower_error(i, 4);
	}
	return 1;
}

#endif
