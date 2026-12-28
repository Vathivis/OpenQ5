#ifndef OPENQ5_SD_HOMING_H
#define OPENQ5_SD_HOMING_H

#include "kinematics.h"
#include "numbers.h"
#include "single.h"
#include "single_runtime.h"
#include "state.h"
#include "thermal_targets_io.h"
#include "travel.h"

#define Q5_HOME_FEED(axis) Q5_F32(Q5_MOTION + 0xbc + 4*(axis))
#define Q5_HOME_DIR(axis) ((int8_t)Q5_U8(Q5_CONFIG + 0x7c + (axis)))
#define Q5_HOME_FLAGS Q5_U8(Q5_MOTION + 0x10e)
#define Q5_HOME_STATE Q5_U8(Q5_MOTION + 0x10d)
#define Q5_HOME_TOWER(axis) Q5_U32(Q5_MOTION + 0xc8 + 4*(axis))
#define Q5_HOME_LIMIT(axis) Q5_U32(Q5_MOTION + 0xfc + 4*(axis))
#define Q5_HOME_CLEARANCE(axis) Q5_F32(Q5_DERIVED + 0x8c + 4*(axis))

static inline int home_positive(float value) {
	return !(q5_float_reverse_flags(value, 0) & (1u << 29));
}

static inline void home_towers(void) {
	q5_delta_towers((const int32_t *)(Q5_MOTION + 0x8c), (int32_t *)(Q5_MOTION + 0xc8));
}

void q5_home_delta(void);
void q5_home_axes(int x, int y, int z);
void q5_home_cartesian(int x, int y, int z);

#endif
