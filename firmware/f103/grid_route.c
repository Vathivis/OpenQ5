// Validate the full XY survey before enabling the motors. A 95 mm line
// can take more than one 5 ms interval just to check the tower targets.
#include "grid_route.h"

static int same_point(const Q5Point *a, const Q5Point *b) {
	return a->x == b->x && a->y == b->y && a->z == b->z;
}

#if OPENQ5_REVISION >= 18
int q5_grid_dda_begin(Q5DDA *dda, const Q5Segment *segment) {
	if (!(segment->change[0] || segment->change[1] || segment->change[2]) ||
			!q5_dda_begin(dda, segment) || dda->interval+(dda->extra != 0) > Q5_GRID_XY_MAX_US)
		return 0;
	// Extend the whole segment to count times the minimum period. Its
	// tower targets, direction and DDA step masks stay the same.
	if (dda->interval < Q5_FAST_PERIOD_US) {
		dda->interval = Q5_FAST_PERIOD_US;
		dda->extra = 0;
	}
	return 1;
}
#endif

static int check_leg(Q5Path *path, unsigned *groups) {
	Q5Segment segment;
	Q5DDA dda;
	int next;
	while ((next = q5_path_next(path, &segment)) > 0) {
#if OPENQ5_REVISION >= 18
		if (!q5_grid_dda_begin(&dda, &segment))
			return 0;
#else
		// At least one tower must step on every group. The fixed board
		// cadence may slow a segment but must never speed one up.
		if (!(segment.change[0] || segment.change[1] || segment.change[2]) ||
				!q5_dda_begin(&dda, &segment) ||
				dda.interval+(dda.extra != 0) > Q5_GRID_PERIOD)
			return 0;
#endif
		*groups += dda.count;
	}
	if (next || path->index != path->count)
		return 0;
	// Restore the cursor so that each caller gets the first segment.
	path->index = 0;
	return q5_delta_at(path->geometry, &path->line.from, path->last);
}

#if OPENQ5_REVISION >= 22
static int prepare(Q5GridRoute *r, const Q5Delta *d, unsigned grid, unsigned rim, unsigned rings) {
	r->rings = 0;
#else
int q5_grid_prepare(Q5GridRoute *r, const Q5Delta *d, unsigned grid, unsigned rim) {
#endif
	r->grid = r->rim = r->groups = 0;
#if OPENQ5_REVISION >= 22
	if (d->radius < Q5_OUTER || (!rings && (grid < 5 || grid > Q5_GRID_MAX || (rim && rim != 89))))
		return 0;
	unsigned count = rings ? Q5_RINGS_COUNT : grid*grid;
#else
	if (grid < 5 || grid > Q5_GRID_MAX || (rim && rim != 89) || d->radius < Q5_OUTER)
		return 0;
#endif
	Q5Point center = {0, 0, Q5_GRID_CLEAR};
#if OPENQ5_REVISION >= 18
	Q5Line line = {center, center, Q5_FAST_FEED, Q5_FAST_ACCEL};
#else
	Q5Line line = {center, center, 2400, 300};
#endif
	unsigned groups = 0;
#if OPENQ5_REVISION >= 22
	for (unsigned i = 0; i <= count; ++i) {
		if (i < count) {
#else
	for (unsigned i = 0; i <= grid*grid; ++i) {
		if (i < grid*grid) {
#endif
			Q5Node node;
#if OPENQ5_REVISION >= 22
			if (rings ? !q5_rings_point(i, &node) : !q5_grid_point(grid, rim, i, &node))
#else
			if (!q5_grid_point(grid, rim, i, &node))
#endif
				return 0;
			line.to.x = node.x;
			line.to.y = node.y;
			Q5Point low = {node.x, node.y, Q5_GRID_LOW};
			int32_t tower[3];
			if (!q5_delta_at(d, &low, tower))
				return 0;
		} else {
			line.to = center;
		}
		if (!q5_path_begin(&r->leg[i], d, 0, &line) || !check_leg(&r->leg[i], &groups))
			return 0;
		line.from = line.to;
	}
#if OPENQ5_REVISION >= 22
	if (rings && groups != Q5_RINGS_XY)
		return 0;
	r->rings = rings;
#endif
	r->grid = grid;
	r->rim = rim;
	r->groups = groups;
	return 1;
}

#if OPENQ5_REVISION >= 22
int q5_grid_prepare(Q5GridRoute *r, const Q5Delta *d, unsigned grid, unsigned rim) {
	return prepare(r, d, grid, rim, 0);
}

int q5_rings_prepare(Q5GridRoute *r, const Q5Delta *d) {
	return prepare(r, d, 0, 0, 1);
}
#endif

int q5_grid_load(const Q5GridRoute *r, unsigned order, const Q5Line *expected, Q5Path *path) {
#if OPENQ5_REVISION >= 22
	if (r->rings) {
		if (r->rings != 1 || r->grid || r->rim || r->groups != Q5_RINGS_XY || order > Q5_RINGS_COUNT)
			return 0;
	} else
#endif
	if (r->grid < 5 || r->grid > Q5_GRID_MAX || order > r->grid*r->grid || !r->groups)
		return 0;
	const Q5Path *p = &r->leg[order];
	if (!same_point(&p->line.from, &expected->from) || !same_point(&p->line.to, &expected->to) ||
			p->line.feed != expected->feed || p->line.acceleration != expected->acceleration ||
			!p->count || p->index || p->survey)
		return 0;
	// Only straight, uncompensated legs are prepared. Leave the immutable
	// plan in place while the DDA advances a separate working cursor.
	path->geometry = p->geometry;
	path->survey = 0;
	path->line.from = p->line.from;
	path->line.to = p->line.to;
	path->line.feed = p->line.feed;
	path->line.acceleration = p->line.acceleration;
	for (unsigned i = 0; i < 3; ++i)
		path->last[i] = p->last[i];
	path->length = p->length;
	path->speed = p->speed;
	path->acceleration = p->acceleration;
	path->count = p->count;
	path->index = 0;
#ifdef OPENQ5_ARCS
	path->arc.sweep = 0;
#endif
	return 1;
}
