/* Shared fields observed on the F103. Keep the two configuration areas
 * separate from live motion state and EEPROM offsets. */
#ifndef OPENQ5_STATE_H
#define OPENQ5_STATE_H

#include "registers.h"

enum {
	Q5_CONFIG = 0x2000a448,
	Q5_DERIVED = 0x2000a5a4,
	Q5_MOTION = 0x20001f18,
	Q5_JOB_STATUS = 0x20009a24,
	Q5_LCD_IDENTIFIER = 0x20009a26,
	Q5_MIRROR = 0x20009a28,
	Q5_ROTATION = 0x2000cd0c,
	Q5_EXTRUDERS = 0x20001324,
	Q5_EXTRUDER_BYTES = 0x9c,
	Q5_EMPTY_TOOL_SCRIPT = 0x08038330,
	Q5_BED = 0x200016cc,
	Q5_HEATERS = 0x20001724,
	Q5_DUTY = 0x2000ce08
};

#define Q5_MOTION_FLAGS Q5_U8(Q5_MOTION + 0x10c)
#define Q5_PRINT_STATUS Q5_U8(Q5_JOB_STATUS)
#define Q5_DEBUG Q5_U8(Q5_MOTION + 0x10f)
#define Q5_MIN_STEPS(i) Q5_U32(Q5_MOTION + 0x188 + 4*(i))
#define Q5_MAX_STEPS(i) Q5_U32(Q5_MOTION + 0x17c + 4*(i))
#define Q5_DESTINATION(i) Q5_U32(Q5_MOTION + 0x9c + 4*(i))
#define Q5_STABLE Q5_U32(Q5_MOTION + 0x1e8)
#define Q5_PREVIOUS Q5_U32(Q5_MOTION + 0x1ec)
#define Q5_LATCHED Q5_U32(Q5_MOTION + 0x1f0)
#define Q5_PROBE_ENABLED Q5_U8(Q5_CONFIG + 0xbc)
#define Q5_ENDSTOP_ENABLED(i) Q5_U8(Q5_DERIVED + 6 + (i))
#define Q5_STEPS_PER_MM(i) Q5_F32(Q5_MOTION + 0x2c + 4*(i))
#define Q5_MM_PER_STEP(i) Q5_F32(Q5_MOTION + 0x3c + 4*(i))
#define Q5_PLANNED(i) Q5_I32(Q5_MOTION + 0x8c + 4*(i))
#define Q5_CURRENT(i) Q5_F32(Q5_MOTION + 0xd8 + 4*(i))
#define Q5_LAST_MM(i) Q5_F32(Q5_MOTION + 0xe4 + 4*(i))
#define Q5_OFFSET(i) Q5_F32(Q5_MOTION + 0x1c0 + 4*(i))

#endif
