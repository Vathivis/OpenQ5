#include "kinematics.h"
#include "angles.h"
#include "correction.h"
#include "numbers.h"
#include "report.h"
#include "single.h"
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
	float rate = q5_uint_to_float(peak);
	float end_ratio = q5_float_multiply(Q5_F32(move + 0x5c), scale);
	float start_ratio = q5_float_multiply(Q5_F32(move + 0x58), scale);
	uint32_t start = q5_float_to_uint(q5_float_multiply(start_ratio, rate));
	uint32_t finish = q5_float_to_uint(q5_float_multiply(rate, end_ratio));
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

// 0x152f0. EEPROM fields for the delta geometry are packed at odd addresses.
static float calibration(unsigned offset) {
	struct __attribute__((packed)) Scalar { float value; };
	return ((const volatile struct Scalar *)(Q5_MIRROR + offset))->value;
}

static int16_t segment_rate(unsigned offset) {
	struct __attribute__((packed)) Rate { int16_t value; };
	int16_t rate = ((const volatile struct Rate *)(Q5_MIRROR + offset))->value;
	return rate < 15 ? 15 : rate;
}

static int32_t tower_component(double radius, double radians, double steps, unsigned phase) {
	double component = radius * q5_sine_phase(radians, phase);
	return q5_double_to_int(q5_floor_double(q5_double_add(steps * component, 0.5)));
}

static void tower_geometry(float scale) {
	float radius = Q5_F32(Q5_MOTION + 0x148);
	uint32_t rods[3];
	for (unsigned i = 0; i < 3; ++i) {
		double effective = radius + calibration(0x391 + 4*i);
		double angle = (double)calibration(0x385 + 4*i) * 0x1.921fb54442d18p+1 / 180;
		TOWER_X(i) = tower_component(effective, angle, scale, 1);
		TOWER_Y(i) = tower_component(effective, angle, scale, 0);
	}
	for (unsigned i = 0; i < 3; ++i) {
		float length = calibration(0x371) + calibration(0x3a5 + 4*i);
		rods[i] = q5_float_to_uint(length * scale);
		Q5_U32(ROD_SQUARED(i)) = rods[i];
	}
	// The stock range check uses the first rod and the unadjusted radius.
	if (rods[0] >= 65535 || 2.0f*radius*scale > 65534.0f) {
		Q5_MOTION_FLAGS |= 128;
		for (unsigned i = 0; i < 3; ++i)
			Q5_F32(ROD_SQUARED(i)) = (float)rods[i] * (float)rods[i];
	} else {
		Q5_MOTION_FLAGS &= ~128;
		for (unsigned i = 0; i < 3; ++i)
			Q5_U32(ROD_SQUARED(i)) = rods[i] * rods[i];
	}
	float printable = calibration(0x39d);
	Q5_F32(Q5_MOTION + 0x144) = printable * printable;

	int32_t top[] = {0, 0, (int32_t)Q5_MAX_STEPS(2)};
	int32_t towers[3] = {0};
	q5_delta_towers(top, towers);
	Q5_I32(Q5_MOTION + 0x134) = towers[0];
	Q5_MAX_STEPS(0) = Q5_MAX_STEPS(1) = Q5_MAX_STEPS(2);
	MIN_TOWER = q5_float_to_int(Q5_F32(Q5_DERIVED + 0x64) * scale);
}

static float minimum_speed(unsigned axis) {
	float print = Q5_F32(Q5_MOTION + 0x4c + 4*axis);
	float travel = Q5_F32(Q5_MOTION + 0x5c + 4*axis);
	float acceleration = print < travel ? travel : print;
	return q5_float_multiply(q5_sqrt_single(2.0f / (Q5_STEPS_PER_MM(axis)*acceleration)), acceleration);
}

void q5_update_kinematics(void) {
	if (Q5_U8(Q5_DERIVED + 0x7e) == 1) {
		Q5_U16(Q5_MOTION + 0x11a) = segment_rate(0x379);
		Q5_U16(Q5_MOTION + 0x118) = segment_rate(0x37b);
	}
	int delta = Q5_U8(Q5_CONFIG + 4) == 3;
	float z_scale = Q5_STEPS_PER_MM(2);
	if (delta) {
		// In delta mode the three towers use the Z settings.
		static const uint8_t fields[] = {0x4c, 0x2c, 0xbc, 0xac, 0x5c};
		for (unsigned i = 0; i < sizeof(fields); ++i) {
			uintptr_t first = Q5_MOTION + fields[i];
			Q5_U32(first + 4) = Q5_U32(first) = Q5_U32(first + 8);
		}
		Q5_MAX_STEPS(2) = q5_float_to_int(q5_float_multiply(Q5_F32(Q5_MOTION + 0x1a4), z_scale));
	}
	for (unsigned i = 0; i < 3; ++i) {
		float start = Q5_F32(Q5_MOTION + 0x198 + 8*i);
		if (!delta) {
			float length = Q5_F32(Q5_MOTION + 0x194 + 8*i);
			float end = q5_float_add(length, start);
			Q5_MAX_STEPS(i) = q5_float_to_int(q5_float_multiply(end, Q5_STEPS_PER_MM(i)));
		}
		Q5_MIN_STEPS(i) = q5_float_to_int(q5_float_multiply(Q5_STEPS_PER_MM(i), start));
	}
	if (delta) {
		tower_geometry(z_scale);
		for (unsigned i = 0; i < 3; ++i)
			Q5_MIN_STEPS(i) = 0;
	}
	for (unsigned i = 0; i < 4; ++i) {
		float scale = Q5_STEPS_PER_MM(i);
		Q5_MM_PER_STEP(i) = 1.0f / scale;
		Q5_U32(Q5_MOTION + 0x6c + 4*i) = q5_float_to_uint(Q5_F32(Q5_MOTION + 0x4c + 4*i)*scale);
		Q5_U32(Q5_MOTION + 0x7c + 4*i) = q5_float_to_uint(Q5_F32(Q5_MOTION + 0x5c + 4*i)*scale);
	}
	Q5_F32(Q5_MOTION + 0x174) = minimum_speed(0);
	Q5_F32(Q5_MOTION + 0x178) = minimum_speed(2);
	if (delta) {
		float radius = Q5_I32(Q5_CONFIG + 0x158);
		Q5_I32(Q5_MOTION + 8) = q5_float_to_int((radius * (2*z_scale)) * 0.25f);
		Q5_I32(Q5_MOTION + 12) = q5_float_to_int(radius*z_scale);
	} else {
		for (unsigned i = 0; i < 2; ++i) {
			float scale = Q5_STEPS_PER_MM(i);
			Q5_I32(Q5_MOTION + 0x10 + 8*i) = q5_float_to_int(scale*180*0.25f);
			Q5_I32(Q5_MOTION + 0x14 + 8*i) = q5_float_to_int(scale*10);
		}
	}
	Q5_I32(Q5_MOTION + 0x20) = q5_double_to_int(0.5 * z_scale);
	Q5_I32(Q5_MOTION + 0x24) = q5_float_to_int(400 * z_scale);
	Q5_MOTION_FLAGS &= ~2;
}
