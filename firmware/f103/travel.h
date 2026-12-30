#ifndef OPENQ5_NATIVE_TRAVEL_H
#define OPENQ5_NATIVE_TRAVEL_H

#include "gcode.h"
#include "path.h"

// Native modal state. Keep fractional coordinates between short moves.
// Distances use Q5_SCALE units/mm. Feed is in mm/min.
typedef struct {
	int32_t xyz[3], origin[3], e;
	unsigned feed, acceleration, steps_e;
	uint8_t located, relative, relative_e, inches;
} Q5Position;

typedef struct {
	Q5Position next;
	Q5Path path;
	unsigned ready, has_path;
	int32_t extrusion; // Number of E steps requested for offline planning.
} Q5Travel;

enum Q5Plan { Q5_UNSUPPORTED, Q5_MODAL, Q5_LINE, Q5_NOT_HOMED, Q5_LIMIT, Q5_COLD, Q5_FORMAT };

int q5_locate(Q5Position *position, const Q5Delta *geometry, const Q5Machine *machine, const Q5Point *known);
enum Q5Plan q5_travel(Q5Travel *travel, const Q5Position *position, const Q5GCode *cmd,
	const Q5Delta *geometry, const Q5Survey *survey, int extruder_ready);
#if OPENQ5_REVISION >= 9
int q5_change_correction(Q5Position *position, const Q5Delta *geometry,
	const Q5Survey *survey, int enable);
enum Q5Plan q5_rehome_lift(Q5Travel *travel, const Q5Position *p, const Q5Delta *d,
	const Q5Survey *survey, unsigned speed);
#endif
int q5_commit_travel(Q5Position *position, Q5Travel *travel);

#endif
