// Count real step groups separately from the numerical survey. Reaching
// the last node alone does not establish a successful release or return.
#include "grid_cycle.h"

void q5_grid_reset(Q5GridCycle *g) {
	g->requested = g->stage = g->prior = g->mask = g->positive = 0;
	g->approach = g->xy = g->down = g->up = g->lift = 0;
	g->draft.active = g->draft.next = 0;
	g->draft.map[0].grid = g->draft.map[1].grid = 0;
#if OPENQ5_REVISION >= 22
	g->route.rings = g->route.grid = g->route.rim = g->route.groups = 0;
	g->level.ring_height = 0;
#endif
}

static const int grid_angles[] = {210000, 330000, 90000};

#if OPENQ5_REVISION >= 20
static inline int grid_profile(const Q5Delta *d, const Q5Machine *m, const int angle[3], int relaxed) {
#else
static inline int grid_profile(const Q5Delta *d, const Q5Machine *m, const int angle[3]) {
#endif
	// The separate center check qualifies Z, the input polarity and
	// the saved trims. Lateral moves also require the measured frame.
	if (m->rod != 214100 || m->radius != 106900 || m->printable != 105000 ||
			m->length[0] != 105000 || m->length[1] != 105000 || m->length[2] != 218529 ||
			m->lift || d->height != 17482)
		return 0;
#if OPENQ5_REVISION >= 20
	int original = d->trim[0] == 26 && d->trim[1] == 18 && !d->trim[2];
	if (relaxed ? !q5_home_measurement_trims(d, m) : !original)
#else
	if (d->trim[0] != 26 || d->trim[1] != 18 || d->trim[2])
#endif
		return 0;
	for (unsigned i = 0; i < 3; ++i)
		if (m->angle[i] != angle[i] || m->tower_radius[i] || m->rod_adjust[i] ||
				m->steps[i] != 80000 || m->home[i] != 30000)
			return 0;
	return 1;
}

#if OPENQ5_REVISION >= 19
// The carriage opposite a grid point can start well below its center
// position. Bound its stroke over the whole survey disk, without trusting
// coordinates from before a reset. All three towers have the same rod
// length and untrimmed switch height on this calibrated Q5.
int q5_grid_home(Q5Home *h, const Q5Delta *d, const Q5Machine *m) {
#if OPENQ5_REVISION >= 20
	for (unsigned i = 0; i < 3; ++i)
		h->absolute[i] = h->spread[i] = 0;
	if (h->phase != Q5_HOME_CHECK || !grid_profile(d, m, grid_angles, 1) ||
			h->first_limit != (unsigned)d->height+2*Q5_UNITS)
		return 0;
	unsigned absolute[3], spread[3];
#else
	if (h->phase != Q5_HOME_CHECK || !grid_profile(d, m, grid_angles) ||
			h->first_limit != (unsigned)d->height+2*Q5_UNITS)
		return 0;
#endif
	unsigned rod = q5_isqrt(d->rod_squared[0]);
	for (unsigned i = 0; i < 3; ++i) {
#if OPENQ5_REVISION >= 20
		if (h->trim[i] != (unsigned)d->trim[i])
			return 0;
#endif
		unsigned radius = q5_isqrt(d->x[i]*d->x[i]+d->y[i]*d->y[i]);
		unsigned reach = radius+1+Q5_OUTER;
		if (d->ceiling[i] != d->ceiling[0] || d->rod_squared[i] != d->rod_squared[0] ||
				reach >= rod)
			return 0;
		// Round the horizontal reach up and the vertical projection down.
		// Allow the same 2 mm margin as the original first-pass limit.
		unsigned low = q5_isqrt(d->rod_squared[i]-reach*reach);
		unsigned allowance = d->trim[i]+2*Q5_UNITS;
#if OPENQ5_REVISION >= 20
		absolute[i] = d->ceiling[i]-Q5_GRID_LOW-low+allowance;
		spread[i] = rod-low+allowance;
#else
		h->absolute[i] = d->ceiling[i]-Q5_GRID_LOW-low+allowance;
		h->spread[i] = rod-low+allowance;
#endif
	}
#if OPENQ5_REVISION >= 20
	for (unsigned i = 0; i < 3; ++i) {
		h->absolute[i] = absolute[i];
		h->spread[i] = spread[i];
	}
#endif
	return 1;
}
#endif

int q5_grid_arm(Q5GridCycle *g, const Q5Delta *d, const Q5Machine *m) {
	q5_grid_reset(g);
#if OPENQ5_REVISION >= 20
	if (!grid_profile(d, m, grid_angles, 0))
#else
	if (!grid_profile(d, m, grid_angles))
#endif
		return 0;
	if (!q5_grid_prepare(&g->route, d, Q5_GRID_SIZE, 0) || g->route.groups != Q5_GRID_XY)
		return 0;
	// Plan from the future handoff, never from an arbitrary USB position.
	// First reach and verify this position in q5_grid_sent().
	const Q5Point clearance = {0, 0, Q5_GRID_CLEAR};
	g->requested = q5_level_begin_prepared(&g->level, &g->draft, d, m, &clearance, &g->route);
	return g->requested;
}

#if OPENQ5_REVISION >= 22
int q5_rings_arm(Q5GridCycle *g, const Q5Delta *d, const Q5Machine *m) {
	q5_grid_reset(g);
	if (!grid_profile(d, m, grid_angles, 0) || !q5_rings_prepare(&g->route, d))
		return 0;
	const Q5Point clearance = {0, 0, Q5_GRID_CLEAR};
	if (!q5_level_begin_rings(&g->level, d, m, &clearance, &g->route, g->ring_height)) {
		q5_grid_reset(g);
		return 0;
	}
	g->requested = 1;
	return 1;
}
#endif

static int matches(const Q5GridCycle *g, const Q5Point *p) {
	int32_t expected[3];
	if (!q5_delta_at(g->level.geometry, p, expected))
		return 0;
	for (unsigned i = 0; i < 3; ++i)
		if (g->tower[i] != expected[i])
			return 0;
	return 1;
}

const char *q5_grid_start(Q5GridCycle *g, const Q5Point *from, const int32_t tower[3]) {
	if (!g->requested || g->stage || g->level.phase != Q5_LEVEL_TRAVEL ||
			from->x || from->y || from->z != Q5_GRID_TOP)
		return "GRID ORIGIN";
	for (unsigned i = 0; i < 3; ++i)
		g->tower[i] = tower[i];
	if (!matches(g, from))
		return "GRID TOWERS";
	g->stage = Q5_GRID_APPROACH;
	return 0;
}

static const char *level_error(const Q5Level *l) {
	switch (l->fault) {
	case Q5_LEVEL_PATH: return "GRID PATH";
	case Q5_LEVEL_EARLY: return "GRID EARLY";
	case Q5_LEVEL_MISS: return "GRID MISS";
#if OPENQ5_REVISION >= 17
	case Q5_LEVEL_REPEAT: return "GRID REPEAT";
#endif
	case Q5_LEVEL_BOUNCE: return "GRID BOUNCE";
	case Q5_LEVEL_STUCK: return "GRID STUCK";
	case Q5_LEVEL_INPUTS: return "GRID INPUT";
	case Q5_LEVEL_DEADLINE: return "GRID TIME";
	case Q5_LEVEL_RECORD: return "GRID RECORD";
	default: return "GRID STOP";
	}
}

const char *q5_grid_poll(Q5GridCycle *g, unsigned inputs) {
	if (g->stage == Q5_GRID_MEASURE)
		return q5_level_poll(&g->level, inputs) ? 0 : level_error(&g->level);
#if OPENQ5_REVISION >= 22
	if (g->route.rings && g->stage == Q5_GRID_PARKED && inputs)
		g->requested = 0;
#endif
	return inputs ? "GRID INPUT" : 0;
}

#if OPENQ5_REVISION >= 17
unsigned q5_grid_period(const Q5GridCycle *g) {
#if OPENQ5_REVISION >= 18
	if (g->stage == Q5_GRID_APPROACH)
		return q5_fast_step_period(g->approach, Q5_GRID_STROKE);
	if (g->stage == Q5_GRID_LIFT)
		return q5_fast_step_period(g->lift, Q5_GRID_STROKE);
	if (g->stage != Q5_GRID_MEASURE)
		return 0;
#else
	if (g->stage != Q5_GRID_MEASURE)
		return Q5_PROBE_FAST_US;
#endif
	if (g->level.phase == Q5_LEVEL_DOWN || g->level.phase == Q5_LEVEL_UP)
		return q5_probe_period(&g->level.stroke);
#if OPENQ5_REVISION >= 18
	if (g->level.phase == Q5_LEVEL_TRAVEL || g->level.phase == Q5_LEVEL_RETURN) {
		unsigned delay = g->level.delay_us;
		return delay >= Q5_FAST_PERIOD_US && delay <= Q5_GRID_XY_MAX_US ? delay : 0;
	}
#endif
	return Q5_GRID_PERIOD;
}
#endif

const char *q5_grid_tick(Q5GridCycle *g, unsigned inputs, unsigned elapsed_us) {
	if (g->mask)
		return "GRID PENDING";
#if OPENQ5_REVISION >= 18
	unsigned interval = q5_grid_period(g);
	if (!interval || elapsed_us < interval || elapsed_us-interval > Q5_STEP_SLACK_US)
#elif OPENQ5_REVISION >= 17
	unsigned interval = q5_grid_period(g);
	if (elapsed_us < interval || elapsed_us > interval+1000)
#else
	if (elapsed_us < Q5_GRID_PERIOD || elapsed_us > Q5_GRID_PERIOD+1000)
#endif
		return "GRID TIME";
	if (g->stage == Q5_GRID_APPROACH || g->stage == Q5_GRID_LIFT) {
		if (inputs)
			return "GRID INPUT";
		g->mask = 7;
		g->positive = g->stage == Q5_GRID_LIFT ? 7 : 0;
		return 0;
	}
	if (g->stage != Q5_GRID_MEASURE)
		return "GRID STATE";
	Q5Level *l = &g->level;
	g->prior = l->phase;
	if (!q5_level_tick(l, inputs, elapsed_us))
		return level_error(l);
	if (l->phase == Q5_LEVEL_COMPLETE) {
#if OPENQ5_REVISION >= 22
		unsigned count = g->route.rings ? Q5_RINGS_COUNT : Q5_GRID_SIZE*Q5_GRID_SIZE;
#else
		unsigned count = Q5_GRID_SIZE*Q5_GRID_SIZE;
#endif
		if (l->step || l->count != count || g->xy != g->route.groups ||
				g->up != g->down || l->position.x || l->position.y || l->position.z != Q5_GRID_CLEAR ||
				!matches(g, &l->position))
			return "GRID RETURN";
		g->stage = Q5_GRID_LIFT;
		return 0;
	}
#if OPENQ5_REVISION >= 18
	unsigned planned = q5_grid_period(g);
	if (!planned || l->delay_us != planned || ((l->step | l->positive) & ~7u))
#elif OPENQ5_REVISION >= 17
	if (l->delay_us != q5_grid_period(g) || ((l->step | l->positive) & ~7u))
#else
	if (l->delay_us != Q5_GRID_PERIOD || ((l->step | l->positive) & ~7u))
#endif
		return "GRID PLAN";
	g->mask = l->step;
	g->positive = l->positive;
	return 0;
}

const char *q5_grid_recheck(Q5GridCycle *g, unsigned inputs) {
	if (!g->mask)
		return "GRID NO STEP";
	if (g->stage == Q5_GRID_MEASURE) {
		if (!q5_level_recheck(&g->level, g->prior, inputs))
			return level_error(&g->level);
		g->mask = g->level.step;
		return 0;
	}
	if (g->stage != Q5_GRID_APPROACH && g->stage != Q5_GRID_LIFT)
		return "GRID STATE";
	return inputs ? "GRID INPUT" : 0;
}

const char *q5_grid_sent(Q5GridCycle *g) {
	if (!g->mask)
		return "GRID NO STEP";
	for (unsigned i = 0; i < 3; ++i)
		if (g->mask & (1u << i))
			g->tower[i] += (g->positive & (1u << i)) ? 1 : -1;
	g->mask = 0;
	if (g->stage == Q5_GRID_APPROACH) {
		if (++g->approach == Q5_GRID_STROKE) {
			if (!matches(g, &g->level.position))
				return "GRID ENTRY";
			g->stage = Q5_GRID_MEASURE;
		}
	} else if (g->stage == Q5_GRID_LIFT) {
		if (++g->lift == Q5_GRID_STROKE) {
			const Q5Point top = {0, 0, Q5_GRID_TOP};
			if (!matches(g, &top))
				return "GRID PARK";
			g->stage = Q5_GRID_PARKED;
		}
	} else if (g->stage == Q5_GRID_MEASURE) {
#if OPENQ5_REVISION >= 17
		if ((g->prior == Q5_LEVEL_DOWN || g->prior == Q5_LEVEL_UP) &&
				!q5_level_probe_sent(&g->level, g->prior))
			return "GRID STROKE";
#endif
		if (g->prior == Q5_LEVEL_DOWN)
			++g->down;
		else if (g->prior == Q5_LEVEL_UP)
			++g->up;
		else if (g->prior == Q5_LEVEL_TRAVEL || g->prior == Q5_LEVEL_RETURN)
			++g->xy;
		else
			return "GRID PHASE";
		// Check the end of each leg and each fully retracted stroke.
		if ((g->prior != g->level.phase || (g->prior == Q5_LEVEL_UP &&
				g->level.position.z == Q5_GRID_CLEAR)) && !matches(g, &g->level.position))
			return "GRID POSITION";
	} else {
		return "GRID STATE";
	}
	return 0;
}

#if OPENQ5_REVISION >= 22
static int rings_complete(const Q5GridCycle *g) {
	if (!g->requested || g->route.rings != 1 || g->route.grid || g->route.rim || g->route.groups != Q5_RINGS_XY ||
			g->level.phase != Q5_LEVEL_COMPLETE || g->level.count != Q5_RINGS_COUNT || g->mask ||
			g->level.route != &g->route || g->level.ring_height != g->ring_height)
		return 0;
	unsigned steps = 0;
	for (unsigned i = 0; i < Q5_RINGS_COUNT; ++i) {
		unsigned z = g->ring_height[i];
		if (z < Q5_GRID_LOW || z > Q5_GRID_HIGH)
			return 0;
		steps += Q5_GRID_CLEAR+Q5_PROBE_BACK-z;
	}
	return steps == g->down;
}

int q5_rings_height(const Q5GridCycle *g, unsigned index) {
	if (index >= Q5_RINGS_COUNT || !g->route.rings || !q5_grid_complete(g))
		return 0;
	return g->ring_height[index];
}
#endif

int q5_grid_complete(const Q5GridCycle *g) {
	if (g->stage != Q5_GRID_PARKED || g->approach != Q5_GRID_STROKE ||
			g->lift != g->approach || g->xy != g->route.groups || g->up != g->down)
		return 0;
#if OPENQ5_REVISION >= 22
	if (g->route.rings)
		return rings_complete(g);
#endif
	if (!q5_survey_ready(&g->draft))
		return 0;
	const Q5Map *map = &g->draft.map[g->draft.active];
	if (map->grid != Q5_GRID_SIZE || map->rim)
		return 0;
	unsigned steps = 0;
	for (unsigned i = 0; i < Q5_GRID_SIZE*Q5_GRID_SIZE; ++i) {
		int z = g->level.nominal+map->height[i];
		if (z < Q5_GRID_LOW || z > Q5_GRID_HIGH)
			return 0;
#if OPENQ5_REVISION >= 17
		// First contact cancels out. Total descent includes the 2 mm
		// backoff and reaches the second contact, the reported height.
		steps += Q5_GRID_CLEAR+Q5_PROBE_BACK-z;
#else
		steps += Q5_GRID_CLEAR-z;
#endif
	}
	return steps == g->down;
}
