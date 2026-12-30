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
		if (!q5_dda_begin(&l->dda, &segment))
			return -1;
	}
	l->delay_us = q5_dda_next(&l->dda, &l->pending);
	return l->delay_us >= Q5_MIN_TICK_US ? 1 : -1;
}

static int go(Q5Level *l, enum Q5LevelPhase phase, int x, int y) {
	Q5Line line = {l->position, {x, y, l->nominal+CLEARANCE}, 2400, 300};
	l->phase = phase;
	l->dda.left = 0;
	if (!q5_path_begin(&l->path, l->geometry, 0, &line) || schedule(l) != 1)
		return fail(l, Q5_LEVEL_PATH);
	return 1;
}

static int next_point(Q5Level *l) {
	if (!q5_survey_next(l->survey, &l->node))
		return fail(l, Q5_LEVEL_RECORD);
	int32_t tower[3];
	Q5Point low = {l->node.x, l->node.y, l->nominal-Q5_HEIGHT_LIMIT};
	if (!q5_delta_at(l->geometry, &low, tower))
		return fail(l, Q5_LEVEL_PATH);
	return go(l, Q5_LEVEL_TRAVEL, l->node.x, l->node.y);
}

int q5_level_begin(Q5Level *l, Q5Survey *survey, const Q5Delta *d, const Q5Machine *m,
		const Q5Point *known, unsigned grid, unsigned rim) {
	l->phase = Q5_LEVEL_IDLE;
	l->fault = l->count = l->step = l->positive = l->pending = 0;
	l->survey = 0;
	if (survey->active > 1 || m->probe_high || m->probe[0] || m->probe[1] ||
			m->probe[2] < 5000 || m->probe[2] > 30000 || known->x || known->y ||
			d->radius < Q5_OUTER || !q5_survey_begin(survey, grid, rim))
		return fail(l, Q5_LEVEL_SETTINGS);
	l->survey = survey;
	l->geometry = d;
	l->position = *known;
	l->nominal = (m->probe[2]*Q5_UNITS+500)/1000;
	if (known->z < l->nominal+CLEARANCE || known->z > d->height)
		return fail(l, Q5_LEVEL_SETTINGS);
	return known->z == l->nominal+CLEARANCE ? next_point(l) : go(l, Q5_LEVEL_CENTER, 0, 0);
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
		l->delay_us = VERTICAL_US;
		return 1;
	}
	l->phase = Q5_LEVEL_DOWN;
	l->age = l->same = 0;
	l->delay_us = VERTICAL_US;
	return 1;
}

// Stop at the first contact. The following samples confirm it at rest.
static int down(Q5Level *l, unsigned probe) {
	int height = l->position.z-l->nominal;
	if (probe || l->age) {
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
	if (height <= -Q5_HEIGHT_LIMIT)
		return fail(l, Q5_LEVEL_MISS);
	l->step = 7;
	--l->position.z;
	return 1;
}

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
	unsigned grid = l->survey->map[l->survey->active ^ 1].grid;
	if (l->count+1 == grid*grid)
		return go(l, Q5_LEVEL_RETURN, 0, 0);
	if (!q5_survey_record(l->survey, &l->node, l->sample))
		return fail(l, Q5_LEVEL_RECORD);
	++l->count;
	return next_point(l);
}

int q5_level_tick(Q5Level *l, unsigned inputs, unsigned elapsed_us) {
	l->step = l->positive = 0;
	if (l->phase == Q5_LEVEL_COMPLETE || l->phase == Q5_LEVEL_ERROR)
		return 0;
	if (inputs & ~15u)
		return fail(l, Q5_LEVEL_STOP);
	if (inputs & 7)
		return fail(l, Q5_LEVEL_INPUTS);
	if (!l->delay_us || elapsed_us < l->delay_us || elapsed_us-l->delay_us > Q5_MIN_TICK_US)
		return fail(l, Q5_LEVEL_DEADLINE);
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
		if (!q5_survey_record(l->survey, &l->node, l->sample))
			return fail(l, Q5_LEVEL_RECORD);
		++l->count;
		l->phase = Q5_LEVEL_COMPLETE;
		l->delay_us = 0;
		return 1;
	default:
		return fail(l, Q5_LEVEL_SETTINGS);
	}
}
