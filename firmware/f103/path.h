#ifndef OPENQ5_NATIVE_PATH_H
#define OPENQ5_NATIVE_PATH_H

#include "delta.h"

// The path engine only produces numbers. It never writes a pin or
// assumes that the current machine position is known.
typedef struct {
	Q5Point from, to;
	unsigned feed;         // mm/min
	unsigned acceleration; // mm/s^2
} Q5Line;

typedef struct {
	int32_t change[3];
	unsigned micros;
} Q5Segment;

typedef struct {
	const Q5Delta *geometry;
	const Q5Survey *survey;
	Q5Line line;
	int32_t last[3];
	unsigned length, speed, acceleration, count, index;
} Q5Path;

// The owner keeps the geometry and the active survey fixed until the
// last segment. A null survey selects an uncompensated path.
int q5_path_begin(Q5Path *path, const Q5Delta *geometry, const Q5Survey *survey, const Q5Line *line);
// Returns 1 for a new segment, 0 at the end or -1 on a failed transform.
int q5_path_next(Q5Path *path, Q5Segment *segment);

enum { Q5_MIN_TICK_US = 200, Q5_MAX_TICKS = 65535 };

typedef struct {
	unsigned steps[3], error[3], direction;
	unsigned count, left, interval, extra, fraction;
} Q5DDA;

// One scheduling event can step several towers. A zero mask is a delay.
// The caller must enforce hardware interlocks and pulse widths separately.
int q5_dda_begin(Q5DDA *dda, const Q5Segment *segment);
unsigned q5_dda_next(Q5DDA *dda, unsigned *mask);

#endif
