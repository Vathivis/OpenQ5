/* Shared fields observed on the F103. Keep the two configuration areas
 * separate from live motion state and EEPROM offsets. */
#ifndef OPENQ5_STATE_H
#define OPENQ5_STATE_H

#include "registers.h"

enum {
	Q5_CONFIG = 0x2000a448,
	Q5_DERIVED = 0x2000a5a4,
	Q5_MOTION = 0x20001f18,
	Q5_HEATERS = 0x20001724,
	Q5_DUTY = 0x2000ce08
};

#define Q5_MOTION_FLAGS Q5_U8(Q5_MOTION + 0x10c)
#define Q5_DEBUG Q5_U8(Q5_MOTION + 0x10f)
#define Q5_MIN_STEPS(i) Q5_U32(Q5_MOTION + 0x188 + 4*(i))
#define Q5_MAX_STEPS(i) Q5_U32(Q5_MOTION + 0x17c + 4*(i))
#define Q5_DESTINATION(i) Q5_U32(Q5_MOTION + 0x9c + 4*(i))
#define Q5_STABLE Q5_U32(Q5_MOTION + 0x1e8)
#define Q5_PREVIOUS Q5_U32(Q5_MOTION + 0x1ec)
#define Q5_LATCHED Q5_U32(Q5_MOTION + 0x1f0)
#define Q5_PROBE_ENABLED Q5_U8(Q5_CONFIG + 0xbc)
#define Q5_ENDSTOP_ENABLED(i) Q5_U8(Q5_DERIVED + 6 + (i))

#endif
