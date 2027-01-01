#ifndef OPENQ5_MACHINE_PROFILE_H
#define OPENQ5_MACHINE_PROFILE_H

#include <stdint.h>

// Distances, angles, rates and steps/mm are in thousandths. Offsets at
// the upper switches are integer tower steps. Only named fields are read.
typedef struct {
	int32_t steps[4], length[3], probe[3];
	int32_t rod, radius, printable, home[3], lift;
	int32_t angle[3], tower_radius[3], rod_adjust[3], offset[3];
	uint8_t drive, hotend, bed, probe_high;
	uint8_t invert[4], enable[4], direction[3], dual[3];
} Q5Machine;

const char *q5_inspect_settings(Q5Machine *machine);
const char *q5_decode_settings(const uint8_t *image, Q5Machine *machine);
void q5_report_settings(void);
#if OPENQ5_REVISION >= 27
int q5_saved_feed_min(void);
#endif
#if OPENQ5_REVISION >= 18
const char *q5_inspect_speeds(int32_t rates[3]);
void q5_report_speeds(void);
#endif

#endif
