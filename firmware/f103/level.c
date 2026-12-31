// The Q5 survey uses a removable probe at the nozzle. Restrict its
// search around the expected contact. Do not recover from an unknown Z.
#include "level.h"

enum {
	PROBE = 8, CLEARANCE = 5*Q5_UNITS, RELEASE = 2*Q5_UNITS,
	VERTICAL_US = 3125, SAMPLE_LIMIT = 8, STABLE = 3
};

static int fail(Q5Level *l, enum Q5LevelFault fault) {
	if (l->phase != Q5_LEVEL_ERROR) {
		l->fault = fault;
		if (l->survey)
			q5_survey_abort(l->survey);
	}
	l->phase = Q5_LEVEL_ERROR;
	l->delay_us = l->step = l->positive = l->pending = 0;
	return 0;
}

void q5_level_abort(Q5Level *l) {
	if (l->phase != Q5_LEVEL_COMPLETE)
		fail(l, Q5_LEVEL_STOP);
}

static int schedule(Q5Level *l) {
	if (!l->dda.left) {
		Q5Segment segment;
		int next = q5_path_next(&l->path, &segment);
		if (next <= 0)
			return next;
#if OPENQ5_REVISION >= 18
		if (l->route ? !q5_grid_dda_begin(&l->dda, &segment) : !q5_dda_begin(&l->dda, &segment))
#else
		if (!q5_dda_begin(&l->dda, &segment))
#endif
			return -1;
	}
	l->delay_us = q5_dda_next(&l->dda, &l->pending);
#if OPENQ5_REVISION >= 16
	if (l->route) {
#if OPENQ5_REVISION >= 18
		if (!l->pending || l->delay_us < Q5_FAST_PERIOD_US || l->delay_us > Q5_GRID_XY_MAX_US)
			return -1;
#else
		if (!l->pending || l->delay_us < Q5_MIN_TICK_US || l->delay_us > Q5_GRID_PERIOD)
			return -1;
		l->delay_us = Q5_GRID_PERIOD;
#endif
	}
#endif
	return l->delay_us >= Q5_MIN_TICK_US ? 1 : -1;
}

static int go(Q5Level *l, enum Q5LevelPhase phase, int x, int y) {
	Q5Line line = {l->position, {x, y, l->nominal+CLEARANCE}, 2400, 300};
	l->phase = phase;
	l->dda.left = 0;
#if OPENQ5_REVISION >= 16
	if (l->route) {
#if OPENQ5_REVISION >= 18
		line.feed = Q5_FAST_FEED;
		line.acceleration = Q5_FAST_ACCEL;
#endif
		unsigned order = l->count+(phase == Q5_LEVEL_RETURN);
		if (!q5_grid_load(l->route, order, &line, &l->path) || l->path.geometry != l->geometry ||
				schedule(l) != 1)
			return fail(l, Q5_LEVEL_PATH);
		return 1;
	}
#endif
	if (!q5_path_begin(&l->path, l->geometry, 0, &line) || schedule(l) != 1)
		return fail(l, Q5_LEVEL_PATH);
	return 1;
}

static int next_point(Q5Level *l) {
#if OPENQ5_REVISION >= 22
	if (l->ring_height ? !q5_rings_point(l->count, &l->node) : !q5_survey_next(l->survey, &l->node))
#else
	if (!q5_survey_next(l->survey, &l->node))
#endif
		return fail(l, Q5_LEVEL_RECORD);
	int32_t tower[3];
	Q5Point low = {l->node.x, l->node.y, l->nominal-Q5_HEIGHT_LIMIT};
#if OPENQ5_REVISION >= 16
	if (l->route)
		low.z = Q5_GRID_LOW;
#endif
	if (!q5_delta_at(l->geometry, &low, tower))
		return fail(l, Q5_LEVEL_PATH);
	return go(l, Q5_LEVEL_TRAVEL, l->node.x, l->node.y);
}

#if OPENQ5_REVISION >= 16
#if OPENQ5_REVISION >= 22
static int begin(Q5Level *l, Q5Survey *survey, const Q5Delta *d, const Q5Machine *m,
		const Q5Point *known, unsigned grid, unsigned rim, const Q5GridRoute *route, uint16_t *ring_height) {
	l->ring_height = 0;
#else
static int begin(Q5Level *l, Q5Survey *survey, const Q5Delta *d, const Q5Machine *m,
		const Q5Point *known, unsigned grid, unsigned rim, const Q5GridRoute *route) {
#endif
	l->route = route;
	l->hold = 0;
#else
int q5_level_begin(Q5Level *l, Q5Survey *survey, const Q5Delta *d, const Q5Machine *m,
		const Q5Point *known, unsigned grid, unsigned rim) {
#endif
	l->phase = Q5_LEVEL_IDLE;
	l->fault = l->count = l->step = l->positive = l->pending = 0;
	l->survey = 0;
#if OPENQ5_REVISION >= 16
	if (route && (known->z != Q5_GRID_CLEAR || m->probe[2] != 18500 ||
			route->leg[0].geometry != d || !route->groups))
		return fail(l, Q5_LEVEL_SETTINGS);
#endif
#if OPENQ5_REVISION >= 22
	if (m->probe_high || m->probe[0] || m->probe[1] || m->probe[2] < 5000 || m->probe[2] > 30000 ||
			known->x || known->y || d->radius < Q5_OUTER)
		return fail(l, Q5_LEVEL_SETTINGS);
	if (ring_height) {
		if (survey || !route || route->rings != 1 || route->grid || route->rim || route->groups != Q5_RINGS_XY)
			return fail(l, Q5_LEVEL_SETTINGS);
		for (unsigned i = 0; i < Q5_RINGS_COUNT; ++i)
			ring_height[i] = 0;
		l->ring_height = ring_height;
	} else if (!survey || survey->active > 1 || (route && route->rings) || !q5_survey_begin(survey, grid, rim)) {
		return fail(l, Q5_LEVEL_SETTINGS);
	}
#else
	if (survey->active > 1 || m->probe_high || m->probe[0] || m->probe[1] ||
			m->probe[2] < 5000 || m->probe[2] > 30000 || known->x || known->y ||
			d->radius < Q5_OUTER || !q5_survey_begin(survey, grid, rim))
		return fail(l, Q5_LEVEL_SETTINGS);
#endif
	l->survey = survey;
	l->geometry = d;
	l->position = *known;
	l->nominal = (m->probe[2]*Q5_UNITS+500)/1000;
	if (known->z < l->nominal+CLEARANCE || known->z > d->height)
		return fail(l, Q5_LEVEL_SETTINGS);
	return known->z == l->nominal+CLEARANCE ? next_point(l) : go(l, Q5_LEVEL_CENTER, 0, 0);
}

#if OPENQ5_REVISION >= 16
int q5_level_begin(Q5Level *l, Q5Survey *survey, const Q5Delta *d, const Q5Machine *m,
		const Q5Point *known, unsigned grid, unsigned rim) {
#if OPENQ5_REVISION >= 22
	return begin(l, survey, d, m, known, grid, rim, 0, 0);
#else
	return begin(l, survey, d, m, known, grid, rim, 0);
#endif
}

int q5_level_begin_prepared(Q5Level *l, Q5Survey *survey, const Q5Delta *d, const Q5Machine *m,
		const Q5Point *known, const Q5GridRoute *route) {
#if OPENQ5_REVISION >= 22
	return begin(l, survey, d, m, known, route ? route->grid : 0, route ? route->rim : 0, route, 0);
#else
	if (!route)
		return begin(l, survey, d, m, known, 0, 0, 0);
	return begin(l, survey, d, m, known, route->grid, route->rim, route);
#endif
}

#if OPENQ5_REVISION >= 22
int q5_level_begin_rings(Q5Level *l, const Q5Delta *d, const Q5Machine *m, const Q5Point *known,
		const Q5GridRoute *route, uint16_t height[Q5_RINGS_COUNT]) {
	return begin(l, 0, d, m, known, 0, 0, route, height);
}
#endif

#if OPENQ5_REVISION >= 17
static int probe_result(Q5Level *l, enum Q5ProbeFault result) {
	switch (result) {
	case Q5_PROBE_OK: return 1;
	case Q5_PROBE_EARLY: return fail(l, Q5_LEVEL_EARLY);
	case Q5_PROBE_MISS: return fail(l, Q5_LEVEL_MISS);
	case Q5_PROBE_BOUNCE: return fail(l, Q5_LEVEL_BOUNCE);
	case Q5_PROBE_DISAGREE: return fail(l, Q5_LEVEL_REPEAT);
	case Q5_PROBE_RECONTACT: case Q5_PROBE_STUCK: return fail(l, Q5_LEVEL_STUCK);
	default: return fail(l, Q5_LEVEL_INPUTS);
	}
}

// A reserved vertical group can still be suppressed at the output pins.
// Advance the two counters and Z only after both step ports returned low.
int q5_level_probe_sent(Q5Level *l, unsigned phase) {
	Q5ProbeStroke *s = &l->stroke;
	if (!l->route || l->step != 7 || l->phase != phase)
		return fail(l, Q5_LEVEL_PATH);
	if (phase == Q5_LEVEL_DOWN && s->phase == Q5_CENTER_DOWN && !s->latched && !l->positive) {
		++s->down;
		--l->position.z;
	} else if (phase == Q5_LEVEL_UP && s->phase == Q5_CENTER_UP && l->positive == 7) {
		++s->up;
		++l->position.z;
	} else {
		return fail(l, Q5_LEVEL_PATH);
	}
#if OPENQ5_REVISION >= 18
	l->delay_us = q5_probe_period(s);
#endif
	return 1;
}
#endif

int q5_level_poll(Q5Level *l, unsigned inputs) {
	if (!l->route || l->phase == Q5_LEVEL_ERROR || l->phase == Q5_LEVEL_COMPLETE)
		return 0;
	if (inputs & ~15u)
		return fail(l, Q5_LEVEL_STOP);
	if (inputs & 7)
		return fail(l, Q5_LEVEL_INPUTS);
#if OPENQ5_REVISION >= 17
	if (l->phase == Q5_LEVEL_DOWN || l->phase == Q5_LEVEL_UP)
		return probe_result(l, q5_probe_poll(&l->stroke, inputs));
	return inputs & PROBE ? fail(l, Q5_LEVEL_INPUTS) : 1;
#else
	if (!(inputs & PROBE))
		return 1;
	if (l->phase == Q5_LEVEL_DOWN) {
		if (l->position.z > Q5_GRID_HIGH)
			return fail(l, Q5_LEVEL_EARLY);
		l->hold = 1;
		return 1;
	}
	if (l->phase != Q5_LEVEL_UP)
		return fail(l, Q5_LEVEL_INPUTS);
	if (l->same >= STABLE || l->age >= RELEASE)
		return fail(l, Q5_LEVEL_STUCK);
	return 1;
#endif
}

int q5_level_recheck(Q5Level *l, unsigned prior, unsigned inputs) {
	if (!l->route || !l->step || l->phase == Q5_LEVEL_ERROR || l->phase == Q5_LEVEL_COMPLETE)
		return 0;
	// The last XY group has already selected the next phase. It is
	// still a lateral move and must never be treated as a Z contact.
	if (prior == Q5_LEVEL_TRAVEL || prior == Q5_LEVEL_RETURN)
		return inputs ? fail(l, Q5_LEVEL_INPUTS) : 1;
#if OPENQ5_REVISION >= 17
	if (!q5_level_poll(l, inputs))
		return 0;
	if (prior == Q5_LEVEL_DOWN && l->stroke.latched)
		l->step = 0;
	return 1;
#else
	if (prior == Q5_LEVEL_DOWN && ((inputs & PROBE) || l->hold)) {
		// Undo only the reservation. No edge has reached the pins yet.
		++l->position.z;
		l->step = 0;
	}
	if (prior == Q5_LEVEL_UP && l->phase == Q5_LEVEL_UP && inputs == PROBE) {
		// age includes the pending pulse. Check release at the actual
		// position now and at the new position immediately afterwards.
		if (l->same >= STABLE || l->age > RELEASE)
			return fail(l, Q5_LEVEL_STUCK);
		return 1;
	}
	return q5_level_poll(l, inputs);
#endif
}
#endif

static unsigned vertical(const Q5Level *l) {
#if OPENQ5_REVISION >= 16
	if (l->route)
		return Q5_GRID_PERIOD;
#else
	(void)l;
#endif
	return VERTICAL_US;
}

static int travel(Q5Level *l, unsigned inputs) {
	if (inputs)
		return fail(l, Q5_LEVEL_INPUTS);
	l->positive = l->dda.direction;
	l->step = l->pending;
	int more = schedule(l);
	if (more < 0)
		return fail(l, Q5_LEVEL_PATH);
	if (more)
		return 1;
	l->position = l->path.line.to;
	if (l->phase == Q5_LEVEL_CENTER)
		return next_point(l);
	if (l->phase == Q5_LEVEL_RETURN) {
		l->phase = Q5_LEVEL_SETTLE;
		l->same = 0;
		l->delay_us = vertical(l);
		return 1;
	}
	l->phase = Q5_LEVEL_DOWN;
#if OPENQ5_REVISION >= 17
	if (l->route) {
		q5_probe_begin(&l->stroke, l->position.z);
		l->delay_us = q5_probe_period(&l->stroke);
		return 1;
	}
#endif
#if OPENQ5_REVISION >= 16
	l->hold = 0;
#endif
	l->age = l->same = 0;
	l->delay_us = vertical(l);
	return 1;
}

// Stop at the first contact. The following samples confirm it at rest.
static int down(Q5Level *l, unsigned probe) {
	int height = l->position.z-l->nominal;
#if OPENQ5_REVISION >= 16
	if (probe || l->age || l->hold) {
#else
	if (probe || l->age) {
#endif
		if (height > Q5_HEIGHT_LIMIT)
			return fail(l, Q5_LEVEL_EARLY);
		if (++l->age > SAMPLE_LIMIT)
			return fail(l, Q5_LEVEL_BOUNCE);
		l->same = probe ? l->same+1 : 0;
		if (l->same == STABLE) {
			l->phase = Q5_LEVEL_UP;
			l->sample = height;
			l->age = l->same = 0;
		}
		return 1;
	}
#if OPENQ5_REVISION >= 16
	if (l->route && l->position.z <= Q5_GRID_LOW)
		return fail(l, Q5_LEVEL_MISS);
#endif
	if (height <= -Q5_HEIGHT_LIMIT)
		return fail(l, Q5_LEVEL_MISS);
	l->step = 7;
	--l->position.z;
	return 1;
}

#if OPENQ5_REVISION >= 17
#if OPENQ5_REVISION >= 22
static int record_sample(Q5Level *l) {
	if (l->ring_height) {
		Q5Node expected;
		int height = l->nominal+l->sample;
		if (!q5_rings_point(l->count, &expected) || l->node.index != expected.index ||
				l->node.x != expected.x || l->node.y != expected.y ||
				height < Q5_GRID_LOW || height > Q5_GRID_HIGH || l->ring_height[expected.index])
			return 0;
		l->ring_height[expected.index] = height;
		return 1;
	}
	return q5_survey_record(l->survey, &l->node, l->sample);
}
#endif

static int record_point(Q5Level *l) {
#if OPENQ5_REVISION >= 22
	unsigned grid = l->ring_height ? 0 : l->survey->map[l->survey->active ^ 1].grid;
	unsigned total = l->ring_height ? Q5_RINGS_COUNT : grid*grid;
	if (l->count+1 == total)
		return go(l, Q5_LEVEL_RETURN, 0, 0);
	if (!record_sample(l))
#else
	unsigned grid = l->survey->map[l->survey->active ^ 1].grid;
	if (l->count+1 == grid*grid)
		return go(l, Q5_LEVEL_RETURN, 0, 0);
	if (!q5_survey_record(l->survey, &l->node, l->sample))
#endif
		return fail(l, Q5_LEVEL_RECORD);
	++l->count;
	return next_point(l);
}

static int probe_tick(Q5Level *l, unsigned inputs) {
	Q5ProbeStroke *s = &l->stroke;
	if (!probe_result(l, q5_probe_tick(s, inputs, &l->step)))
		return 0;
	if (s->phase == Q5_CENTER_DONE) {
		if (l->step || l->position.z != Q5_GRID_CLEAR || s->up != s->down || !s->repeat)
			return fail(l, Q5_LEVEL_PATH);
		l->sample = (int)s->z-l->nominal;
		return record_point(l);
	}
	l->phase = s->phase == Q5_CENTER_UP ? Q5_LEVEL_UP : Q5_LEVEL_DOWN;
	l->positive = l->phase == Q5_LEVEL_UP ? l->step : 0;
	l->delay_us = q5_probe_period(s);
	return 1;
}
#endif

static int up(Q5Level *l, unsigned probe) {
	if (probe && (l->same >= STABLE || l->age >= RELEASE))
		return fail(l, Q5_LEVEL_STUCK);
	l->same = probe ? 0 : l->same+1;
	if (l->position.z < l->nominal+CLEARANCE) {
		++l->age;
		l->step = l->positive = 7;
		++l->position.z;
		return 1;
	}
	if (l->same < STABLE)
		return fail(l, Q5_LEVEL_STUCK);
#if OPENQ5_REVISION >= 17
	return record_point(l);
#else
	unsigned grid = l->survey->map[l->survey->active ^ 1].grid;
	if (l->count+1 == grid*grid)
		return go(l, Q5_LEVEL_RETURN, 0, 0);
	if (!q5_survey_record(l->survey, &l->node, l->sample))
		return fail(l, Q5_LEVEL_RECORD);
	++l->count;
	return next_point(l);
#endif
}

int q5_level_tick(Q5Level *l, unsigned inputs, unsigned elapsed_us) {
	l->step = l->positive = 0;
	if (l->phase == Q5_LEVEL_COMPLETE || l->phase == Q5_LEVEL_ERROR)
		return 0;
	if (inputs & ~15u)
		return fail(l, Q5_LEVEL_STOP);
	if (inputs & 7)
		return fail(l, Q5_LEVEL_INPUTS);
#if OPENQ5_REVISION >= 16
#if OPENQ5_REVISION >= 18
	unsigned slack = l->route ? Q5_STEP_SLACK_US : Q5_MIN_TICK_US;
#else
	unsigned slack = l->route ? 1000 : Q5_MIN_TICK_US;
#endif
	if (!l->delay_us || elapsed_us < l->delay_us || elapsed_us-l->delay_us > slack)
#else
	if (!l->delay_us || elapsed_us < l->delay_us || elapsed_us-l->delay_us > Q5_MIN_TICK_US)
#endif
		return fail(l, Q5_LEVEL_DEADLINE);
#if OPENQ5_REVISION >= 17
	if (l->route && (l->phase == Q5_LEVEL_DOWN || l->phase == Q5_LEVEL_UP))
		return probe_tick(l, inputs);
#endif
	switch (l->phase) {
	case Q5_LEVEL_CENTER: case Q5_LEVEL_TRAVEL: case Q5_LEVEL_RETURN:
		return travel(l, inputs);
	case Q5_LEVEL_DOWN:
		return down(l, inputs);
	case Q5_LEVEL_UP:
		return up(l, inputs);
	case Q5_LEVEL_SETTLE:
		if (inputs)
			return fail(l, Q5_LEVEL_INPUTS);
		if (++l->same < STABLE)
			return 1;
		// Commit only after the final move and three open samples.
#if OPENQ5_REVISION >= 22
		if (!record_sample(l))
#else
		if (!q5_survey_record(l->survey, &l->node, l->sample))
#endif
			return fail(l, Q5_LEVEL_RECORD);
		++l->count;
		l->phase = Q5_LEVEL_COMPLETE;
		l->delay_us = 0;
		return 1;
	default:
		return fail(l, Q5_LEVEL_SETTINGS);
	}
}
