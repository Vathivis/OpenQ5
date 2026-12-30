// XY circular interpolation for the Q5. Calculate each chord from the
// original radius vector to avoid cumulative rotation error.
#include "arc.h"
#include "gcode.h"

enum { QUARTER = 90000, TURN = 360000, SUB = 256, MAX_RADIUS = 400*Q5_UNITS };
_Static_assert(Q5_SCALE == 125*Q5_UNITS, "Unexpected coordinate scale");

static uint64_t square(int n) {
	return (uint64_t)((int64_t)n*n);
}

// The longest diameter is 800 mm. Even the sum of an offset and a
// full-width chord fits in 24 bits at 256 substeps per step.
static int root(uint64_t n) {
	unsigned result = 0;
	for (unsigned bit = 1u << 23; bit; bit >>= 1) {
		unsigned trial = result | bit;
		if (square(trial) <= n)
			result = trial;
	}
	return result;
}

static int64_t cross(int x, int y, int angle) {
	return (int64_t)y*q5_sin_q28(angle+QUARTER) - (int64_t)x*q5_sin_q28(angle);
}

// Bisect the first quadrant and take the nearer of two adjacent angles.
// The caller has already rejected a zero-length radius or chord.
static int heading(int x, int y) {
	int ax = x < 0 ? -x : x, ay = y < 0 ? -y : y;
	int lo = 0, hi = QUARTER;
	while (hi-lo > 1) {
		int mid = (hi+lo)/2;
		if (cross(ax, ay, mid) >= 0)
			lo = mid;
		else
			hi = mid;
	}
	int result = cross(ax, ay, lo) <= -cross(ax, ay, hi) ? lo : hi;
	if (x < 0)
		result = 2*QUARTER-result;
	return y < 0 && result ? TURN-result : result;
}

static int substeps(int value) {
	return (value*SUB+(value < 0 ? -62 : 62))/125;
}

static int project(int distance, int angle) {
	return ((int64_t)distance*q5_sin_q28(angle)+(1 << 27)) >> 28;
}

static int center(Q5Arc *a, int dx, int dy, int r, unsigned clockwise) {
	if (!dx && !dy)
		return 0;
	int diameter = 2*substeps(r);
	uint64_t d2 = square(dx)+square(dy);
	if (d2 > square(diameter))
		return 0;
	// Twice the distance from the chord midpoint to either center.
	int height = root(square(diameter)-d2);
	if (!!clockwise != (r < 0))
		height = -height;
	int angle = heading(dx, dy);
	a->i = (dx-project(height, angle))/2;
	a->j = (dy+project(height, angle+QUARTER))/2;
	return 1;
}

static int bounded(int v, int bound) {
	return v >= -bound && v <= bound;
}

int q5_arc_setup(Q5Arc *a, const Q5Point *from, const Q5Point *to, const Q5ArcSpec *spec) {
	a->sweep = 0;
	if (spec->clockwise > 1 || from->z != to->z ||
			!bounded(from->x, 105*Q5_UNITS) || !bounded(from->y, 105*Q5_UNITS) ||
			!bounded(to->x, 105*Q5_UNITS) || !bounded(to->y, 105*Q5_UNITS) ||
			!bounded(spec->i, 400*Q5_SCALE) || !bounded(spec->j, 400*Q5_SCALE) ||
			!bounded(spec->r, 400*Q5_SCALE))
		return 0;
	int dx = (to->x-from->x)*SUB, dy = (to->y-from->y)*SUB;
	if (spec->r) {
		if (spec->i || spec->j || !center(a, dx, dy, spec->r, spec->clockwise))
			return 0;
	} else {
		a->i = substeps(spec->i);
		a->j = substeps(spec->j);
	}
	int radius = root(square(a->i)+square(a->j));
	if (radius < SUB || radius > MAX_RADIUS*SUB)
		return 0;
	int end = root(square(dx-a->i)+square(dy-a->j));
	// Endpoints are rounded to the machine grid. Reject mismatched
	// radii instead of appending a jump to an unrelated destination.
	if (end < SUB || !bounded(end-radius, 2*SUB))
		return 0;
	int angle = heading(dx-a->i, dy-a->j)-heading(-a->i, -a->j);
	if (angle < 0)
		angle += TURN;
	if (!angle && (dx || dy))
		return 0;
	if (spec->clockwise)
		angle -= TURN;
	else if (!angle)
		angle = TURN;
	// ceil(radius * abs(sweep) * pi / 180000 / SUB), with pi/180000
	// in Q37. Even a 400 mm radius and a full sweep fit in uint64_t.
	uint64_t scaled = (uint64_t)radius*(angle < 0 ? -angle : angle)*2398762;
	unsigned length = (scaled+((1ull << 45)-1)) >> 45;
	if (!length || length > 660*Q5_UNITS)
		return 0;
	a->radius = radius/SUB;
	a->length = length;
	a->sweep = angle;
	return 1;
}

static int nearest(int64_t v) {
	int64_t half = 1ll << 35;
	return v < 0 ? -(int)((half-v) >> 36) : (int)((half+v) >> 36);
}

void q5_arc_point(const Q5Arc *a, const Q5Point *from, unsigned index, unsigned count, Q5Point *at) {
	int angle = (a->sweep*(int)index+(a->sweep < 0 ? -(int)(count/2) : (int)(count/2)))/(int)count;
	if (angle < 0)
		angle += TURN;
	int64_t sine = q5_sin_q28(angle);
	int64_t shift = (1 << 28)-q5_sin_q28(angle+QUARTER);
	at->x = from->x+nearest(shift*a->i+sine*a->j);
	at->y = from->y+nearest(shift*a->j-sine*a->i);
	at->z = from->z;
}
