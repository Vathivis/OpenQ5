#include "path.h"

static unsigned minimum(unsigned a, unsigned b) {
	return a < b ? a : b;
}

static unsigned maximum(unsigned a, unsigned b) {
	return a > b ? a : b;
}

static unsigned magnitude(int a) {
	return a < 0 ? 0u-(unsigned)a : (unsigned)a;
}

static unsigned ceiling(unsigned a, unsigned b) {
	return a/b+(a%b != 0);
}

// Interpolate the absolute position. This keeps reversed moves on the
// same integer points and avoids adding one rounding error per segment.
static int component(int a, int b, int i, int n) {
	int value = a*(n-i)+b*i;
	return (value+(value < 0 ? -n/2 : n/2))/n;
}

#if OPENQ5_REVISION >= 14
// Both endpoints of a straight line are in the disk. Independent XY
// rounding can still put a sample outside it. Pick the nearest in-disk
// corner of that sample's grid cell, using the same tie in reverse.
static void round_rim(const Q5Path *path, int i, Q5Point *p) {
#ifdef OPENQ5_ARCS
	if (path->arc.sweep)
		return;
#endif
	int r = path->geometry->radius;
	if (p->x*p->x+p->y*p->y <= r*r)
		return;
	const Q5Point *a = &path->line.from, *b = &path->line.to;
	int n = path->count;
	int x = a->x*(n-i)+b->x*i, y = a->y*(n-i)+b->y*i;
	int u = x/n, v = y/n;
	int inside_x = u*u+p->y*p->y <= r*r;
	int inside_y = p->x*p->x+v*v <= r*r;
	if (inside_x && (!inside_y || magnitude(p->x*n-x) >= magnitude(p->y*n-y)))
		p->x = u;
	else if (inside_y)
		p->y = v;
	else {
		// Truncating both coordinates cannot increase the radius.
		p->x = u;
		p->y = v;
	}
}
#endif

static int target(const Q5Path *path, unsigned index, int32_t result[3]) {
	const Q5Point *a = &path->line.from, *b = &path->line.to;
	Q5Point p = {
		component(a->x, b->x, index, path->count),
		component(a->y, b->y, index, path->count),
		component(a->z, b->z, index, path->count)
	};
#ifdef OPENQ5_ARCS
	if (path->arc.sweep && index && index < path->count)
		q5_arc_point(&path->arc, a, index, path->count, &p);
#endif
#if OPENQ5_REVISION >= 14
	if (index && index < path->count)
		round_rim(path, index, &p);
#endif
	if (path->survey) {
		int height;
		if (!q5_survey_correction(path->survey, p.x, p.y, &height))
			return 0;
		p.z += height;
	}
	return q5_delta_at(path->geometry, &p, result);
}

#ifdef OPENQ5_ARCS
int q5_path_curve(Q5Path *path, const Q5Delta *geometry, const Q5Survey *survey,
		const Q5Line *line, const Q5ArcSpec *spec) {
#else
int q5_path_begin(Q5Path *path, const Q5Delta *geometry, const Q5Survey *survey, const Q5Line *line) {
#endif
	path->count = path->index = 0;
	const Q5Point *a = &line->from, *b = &line->to;
	int32_t tower[3];
	if (!line->feed || line->feed > 12000 || !line->acceleration || line->acceleration > 1000)
		return 0;
#if OPENQ5_REVISION >= 14
	// Check the logical envelope now. The loop below validates both
	// endpoints and all intervening tower targets after correction.
	if (!q5_delta_bounds(geometry, a) || !q5_delta_bounds(geometry, b))
		return 0;
#else
	if (!q5_delta_at(geometry, a, tower) || !q5_delta_at(geometry, b, tower))
		return 0;
#endif
#ifdef OPENQ5_ARCS
	path->arc.sweep = 0;
	if (spec) {
		if (!q5_arc_setup(&path->arc, a, b, spec))
			return 0;
		path->length = path->arc.length;
	} else
#endif
	{
		int dx = b->x-a->x, dy = b->y-a->y, dz = b->z-a->z;
		unsigned square = dx*dx+dy*dy+dz*dz;
		if (!square)
			return 0;
		unsigned root = q5_isqrt(square);
		path->length = root+(root*root != square);
	}
	path->geometry = geometry;
	path->survey = survey;
	path->line.from = *a;
	path->line.to = *b;
	path->line.feed = line->feed;
	path->line.acceleration = line->acceleration;
	path->speed = line->feed*Q5_UNITS/60;
	path->acceleration = line->acceleration*Q5_UNITS;
#ifdef OPENQ5_ARCS
	unsigned spacing = Q5_UNITS/2;
	if (path->arc.sweep) {
		// Reserve half of the acceleration for curvature. Also keep
		// the arc-to-chord deviation below half a step before rounding.
		path->acceleration /= 2;
		path->curve_limit = q5_isqrt(path->acceleration*path->arc.radius);
		spacing = minimum(spacing, q5_isqrt(4*path->arc.radius));
	}
#else
	const unsigned spacing = Q5_UNITS/2;
#endif
	// At most 0.5 mm per chord before rounding. Split a short move
	// at least once so it has an acceleration and a braking interval.
	path->count = path->length == 1 ? 1 : maximum(2, ceiling(path->length, spacing));
	// Validate the full path before releasing any steps. A tower can
	// reach its maximum between two valid Cartesian endpoints.
	for (unsigned i = 0; i <= path->count; ++i) {
		if (!target(path, i, i ? tower : path->last)) {
			path->count = 0;
			return 0;
		}
	}
	return 1;
}

#ifdef OPENQ5_ARCS
int q5_path_begin(Q5Path *path, const Q5Delta *geometry, const Q5Survey *survey, const Q5Line *line) {
	return q5_path_curve(path, geometry, survey, line, 0);
}
#endif

static unsigned rate(const Q5Path *path) {
#ifdef OPENQ5_ARCS
	if (path->arc.sweep)
		return minimum(path->speed, path->curve_limit);
#endif
	return path->speed;
}

// Start and finish each line at rest. The two distance bounds limit the
// speed at each segment boundary. Curves can span 52,800 steps but
// use at most half the acceleration, so the product fits in 32 bits.
static unsigned velocity(const Q5Path *path, unsigned at) {
	unsigned distance = minimum(at, path->length-at);
	return minimum(rate(path), q5_isqrt(2*path->acceleration*distance));
}

static unsigned elapsed(const Q5Path *path, unsigned i) {
	if (path->length == 1)
		return maximum(ceiling(1000000, rate(path)), ceiling(2000000, q5_isqrt(path->acceleration)));
	unsigned from = path->length*i/path->count, to = path->length*(i+1)/path->count;
	unsigned sum = velocity(path, from)+velocity(path, to);
	return ceiling(2000000*(to-from), sum);
}

int q5_path_next(Q5Path *path, Q5Segment *segment) {
	if (path->index >= path->count)
		return 0;
	int32_t dest[3];
	if (!target(path, path->index+1, dest)) {
		path->count = 0;
		return -1;
	}
	unsigned ticks = 1;
	for (unsigned i = 0; i < 3; ++i) {
		segment->change[i] = dest[i]-path->last[i];
		ticks = maximum(ticks, magnitude(segment->change[i]));
		path->last[i] = dest[i];
	}
	segment->micros = maximum(elapsed(path, path->index), ticks*Q5_MIN_TICK_US);
	++path->index;
	return 1;
}

int q5_dda_begin(Q5DDA *dda, const Q5Segment *segment) {
	dda->left = 0;
	dda->direction = 0;
	unsigned count = 1;
	for (unsigned i = 0; i < 3; ++i) {
		int d = segment->change[i];
		dda->steps[i] = magnitude(d);
		if (d > 0)
			dda->direction |= 1u << i;
		count = maximum(count, dda->steps[i]);
	}
	if (count > Q5_MAX_TICKS || segment->micros < count*Q5_MIN_TICK_US)
		return 0;
	for (unsigned i = 0; i < 3; ++i)
		dda->error[i] = count/2;
	dda->count = dda->left = count;
	dda->interval = segment->micros/count;
	dda->extra = segment->micros%count;
	dda->fraction = 0;
	return 1;
}

unsigned q5_dda_next(Q5DDA *dda, unsigned *mask) {
	*mask = 0;
	if (!dda->left)
		return 0;
	--dda->left;
	for (unsigned i = 0; i < 3; ++i) {
		dda->error[i] += dda->steps[i];
		if (dda->error[i] >= dda->count) {
			dda->error[i] -= dda->count;
			*mask |= 1u << i;
		}
	}
	// Distribute fractional microseconds instead of accumulating drift.
	dda->fraction += dda->extra;
	if (dda->fraction < dda->count)
		return dda->interval;
	dda->fraction -= dda->count;
	return dda->interval+1;
}
