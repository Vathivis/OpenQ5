#include "kinematics.h"
#include "correction.h"
#include "numbers.h"
#include "report.h"
#include "state.h"

#define AGE Q5_U32(0x20002878)
#define LAST_Z Q5_I32(0x2000287c)
#define CACHED_Z Q5_I32(0x20002880)
#define TOWER_X(i) Q5_I32(0x20002068 + 8*(i))
#define TOWER_Y(i) Q5_I32(0x2000206c + 8*(i))
#define ROD_SQUARED(i) (0x20002050 + 4*(i))
#define MIN_TOWER Q5_I32(0x20002064)

static int unreachable(unsigned tower, unsigned reason) {
	static const char *const errors[3][5] = {
		{"Apos y steps ", "Apos y square ", "Apos x steps ", "Apos x square ", "A hit floor"},
		{"Bpos y steps ", "Bpos y square ", "Bpos x steps ", "Bpos x square ", "B hit floor"},
		{"Cpos y steps ", "Cpos y square ", "Cpos x steps ", "Cpos x square ", "C hit floor"}
	};
	q5_error_line(errors[tower][reason]);
	return 0;
}

static double distance(int32_t center, int32_t coordinate) {
	int32_t delta = (int32_t)((uint32_t)center - coordinate);
	return (double)(delta < 0 ? 0u - (uint32_t)delta : (uint32_t)delta);
}

// 0x1e580. Single-precision mode stores squared rod lengths as floats.
// The other path stores unsigned steps squared and reports failure reasons.
int q5_delta_towers(const int32_t cartesian[3], int32_t towers[3]) {
	int32_t z = cartesian[2];
	++AGE;
	if ((int32_t)AGE >= 15 || LAST_Z != z) {
		AGE = 0;
		LAST_Z = z;
		CACHED_Z = q5_z_correction((const Q5Correction *)Q5_MOTION, cartesian[0], cartesian[1], z);
	}
	z += CACHED_Z;
	int single = Q5_MOTION_FLAGS & 128;
	for (unsigned i = 0; i < 3; ++i) {
		if (single) {
			float dy = (float)(TOWER_Y(i) - cartesian[1]);
			float dx = (float)(TOWER_X(i) - cartesian[0]);
			float square = (Q5_F32(ROD_SQUARED(i)) - dy*dy) - dx*dx;
			if (square < 0)
				return 0;
			double height = (double)q5_sqrt_single(square) + 0.5 + z;
			towers[i] = q5_double_to_int(q5_floor_double(height));
		} else {
			double square = Q5_U32(ROD_SQUARED(i));
			double dy = distance(TOWER_Y(i), cartesian[1]);
			if (dy > 65534)
				return unreachable(i, 0);
			if (square < dy*dy)
				return unreachable(i, 1);
			square -= dy*dy;
			double dx = distance(TOWER_X(i), cartesian[0]);
			if (dx > 65534)
				return unreachable(i, 2);
			if (square < dx*dx)
				return unreachable(i, 3);
			towers[i] = q5_double_to_int(q5_sqrt_double(square - dx*dx) + z);
		}
		if (towers[i] < MIN_TOWER && !(Q5_MOTION_FLAGS & 64))
			return single ? 0 : unreachable(i, 4);
	}
	return 1;
}

static uint16_t ramp_steps(uint32_t peak, uint32_t edge, uint32_t acceleration) {
	uint64_t difference = (uint64_t)peak * peak - (uint64_t)edge * edge;
	// The original division helper returns the dividend when the doubled
	// acceleration is zero (0x38a2e branches to BX LR at 0x58970).
	uint32_t divisor = 2u * acceleration;
	return (uint16_t)((divisor ? difference / divisor : difference) + 1);
}

// 0x1e4b0. Two adjacent flag words can prevent an update. Short moves
// reduce both ramps by half the excess, stopping each reduction at zero.
void q5_plan_ramps(uintptr_t move) {
	uint32_t flags = Q5_U32(move);
	if ((flags & 1) || (Q5_U32(move + 4) & 1))
		return;
	float scale = Q5_F32(move + 0x4c);
	uint32_t peak = Q5_U32(move + 0x188);
	uint32_t start = q5_float_to_uint((Q5_F32(move + 0x58) * scale) * peak);
	uint32_t finish = q5_float_to_uint((Q5_F32(move + 0x5c) * scale) * peak);
	Q5_U32(move + 0x18c) = start;
	Q5_U32(move + 0x190) = finish;
	uint32_t acceleration = Q5_U32(move + 0x180);
	uint16_t up = ramp_steps(peak, start, acceleration);
	uint16_t down = ramp_steps(peak, finish, acceleration);
	int32_t total = Q5_I32(move + 0x194);
	if (up + down >= total) {
		uint16_t extra = ((uint32_t)(up + down + 2 - total) >> 1) & 0xffff;
		up = up > extra ? up - extra : 0;
		down = down > extra ? down - extra : 0;
	}
	Q5_U16(move + 0x17e) = down;
	Q5_U16(move + 0x17c) = up;
	Q5_U32(move) = flags | 1;
}
