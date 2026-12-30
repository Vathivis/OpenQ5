#include "travel.h"

#define XYZ (Q5_ARG('X') | Q5_ARG('Y') | Q5_ARG('Z'))
#define E Q5_ARG('E')
#define F Q5_ARG('F')

// A position can come from an independent homing sequence or a fixture.
// G92 changes the origin. It cannot establish an unknown position.
int q5_locate(Q5Position *p, const Q5Delta *d, const Q5Machine *m, const Q5Point *known) {
	p->located = 0;
	int32_t tower[3];
	if (!q5_delta_at(d, known, tower) || m->steps[3] < 1000 || m->steps[3] > 1000000 ||
			m->steps[3]%1000)
		return 0;
	p->xyz[0] = known->x*(Q5_SCALE/Q5_UNITS);
	p->xyz[1] = known->y*(Q5_SCALE/Q5_UNITS);
	p->xyz[2] = known->z*(Q5_SCALE/Q5_UNITS);
	for (unsigned i = 0; i < 3; ++i)
		p->origin[i] = 0;
	p->e = p->relative = p->relative_e = p->inches = 0;
	p->feed = 1800;
	p->acceleration = 300;
	p->steps_e = m->steps[3]/1000;
	p->located = 1;
	return 1;
}

static void copy(Q5Position *to, const Q5Position *from) {
	for (unsigned i = 0; i < 3; ++i) {
		to->xyz[i] = from->xyz[i];
		to->origin[i] = from->origin[i];
	}
	to->e = from->e;
	to->feed = from->feed;
	to->acceleration = from->acceleration;
	to->steps_e = from->steps_e;
	to->located = from->located;
	to->relative = from->relative;
	to->relative_e = from->relative_e;
	to->inches = from->inches;
}

static int scale(int value, int inches, int32_t *mm) {
	if (inches) {
		// 25.4 = 127/5. Split before multiplying to keep the result
		// and the rounding term in the signed 32-bit range.
		if (value < -84000000 || value > 84000000)
			return 0;
		value = value/5*127+(value%5*127+(value < 0 ? -2 : 2))/5;
	}
	*mm = value;
	return 1;
}

static int unit(int v) {
	// After applying offsets a valid position is within 230 mm.
	return (v+(v < 0 ? -62 : 62))/125;
}

static Q5Point point(const Q5Position *p) {
	return (Q5Point){unit(p->xyz[0]), unit(p->xyz[1]), unit(p->xyz[2])};
}

static int e_steps(int value, int steps) {
	return value/Q5_SCALE*steps+value%Q5_SCALE*steps/Q5_SCALE;
}

static enum Q5Plan set_axes(Q5Travel *travel, const Q5Position *p, const Q5GCode *cmd, int reset,
		int extruder_ready) {
	Q5Position *n = &travel->next;
	for (unsigned i = 0; i < 3; ++i) {
		if (!(cmd->present & (Q5_ARG('X') << i)))
			continue;
		int32_t v;
		if (!scale(cmd->argument['X'-'A'+i], p->inches, &v))
			return Q5_LIMIT;
		// Keep the arithmetic wide until both offsets have been applied.
		int64_t value = v;
		if (reset) {
			value -= p->xyz[i];
			if (value < INT32_MIN || value > INT32_MAX)
				return Q5_LIMIT;
			n->origin[i] = value;
		} else {
			value = p->relative ? value+p->xyz[i] : value-p->origin[i];
			if (value < -105*Q5_SCALE || value > 230*Q5_SCALE)
				return Q5_LIMIT;
			n->xyz[i] = value;
		}
	}
	if (cmd->present & E) {
		int32_t v;
		if (!scale(cmd->argument['E'-'A'], p->inches, &v))
			return Q5_LIMIT;
		int64_t value = v;
		if (!reset && (p->relative || p->relative_e))
			value += p->e;
		if (value < INT32_MIN || value > INT32_MAX)
			return Q5_LIMIT;
		n->e = value;
		if (!reset && n->e != p->e) {
			if (!extruder_ready)
				return Q5_COLD;
			if (value-p->e < -2000*Q5_SCALE || value-p->e > 2000*Q5_SCALE)
				return Q5_LIMIT;
			travel->extrusion = e_steps(n->e, p->steps_e)-e_steps(p->e, p->steps_e);
		}
	}
	return Q5_MODAL;
}

#ifdef OPENQ5_ARCS
static enum Q5Plan curve(Q5Travel *travel, const Q5Position *p, const Q5GCode *cmd,
		const Q5Delta *d, const Q5Survey *survey, const Q5Line *line) {
	unsigned pair = cmd->present & (Q5_ARG('I') | Q5_ARG('J'));
	unsigned radial = cmd->present & Q5_ARG('R');
	if (!!pair == !!radial || p->xyz[2] != travel->next.xyz[2])
		return Q5_FORMAT;
	// A tiny move that rounded to the same point must not turn into
	// a complete revolution. Require equal unrounded coordinates.
	if (line->from.x == line->to.x && line->from.y == line->to.y &&
			(p->xyz[0] != travel->next.xyz[0] || p->xyz[1] != travel->next.xyz[1]))
		return Q5_LIMIT;
	Q5ArcSpec spec = {0, 0, 0, cmd->code == 2};
	if (((cmd->present & Q5_ARG('I')) && !scale(cmd->argument['I'-'A'], p->inches, &spec.i)) ||
			((cmd->present & Q5_ARG('J')) && !scale(cmd->argument['J'-'A'], p->inches, &spec.j)) ||
			(radial && !scale(cmd->argument['R'-'A'], p->inches, &spec.r)))
		return Q5_LIMIT;
	if (!q5_path_curve(&travel->path, d, survey, line, &spec))
		return Q5_LIMIT;
	travel->has_path = 1;
	return Q5_LINE;
}
#endif

static enum Q5Plan plan(Q5Travel *travel, const Q5Position *p, const Q5GCode *cmd, const Q5Delta *d,
		const Q5Survey *survey, int extruder_ready) {
	Q5Position *n = &travel->next;
	copy(n, p);
	if (cmd->group == 'M' && (cmd->code == 82 || cmd->code == 83)) {
		n->relative_e = cmd->code == 83;
		return cmd->present ? Q5_FORMAT : Q5_MODAL;
	}
	if (cmd->group != 'G')
		return Q5_UNSUPPORTED;
	switch (cmd->code) {
	case 20: case 21:
		n->inches = cmd->code == 20;
		return cmd->present ? Q5_FORMAT : Q5_MODAL;
	case 90: case 91:
		n->relative = cmd->code == 91;
		return cmd->present ? Q5_FORMAT : Q5_MODAL;
#ifdef OPENQ5_ARCS
	case 2: case 3:
#endif
	case 0: case 1: case 92:
		break;
	default:
		return Q5_UNSUPPORTED;
	}
#if OPENQ5_REVISION >= 14
	// An E datum does not depend on the tower position. Leave XYZ
	// unknown and reject all travel until homing establishes it.
	if (!p->located && cmd->code == 92 && cmd->present == E)
		return set_axes(travel, p, cmd, 1, extruder_ready);
#endif
	if (!p->located)
		return Q5_NOT_HOMED;
	int reset = cmd->code == 92;
	unsigned allowed = XYZ | E | F;
#ifdef OPENQ5_ARCS
	int arc = cmd->code == 2 || cmd->code == 3;
	if (arc)
		allowed |= Q5_ARG('I') | Q5_ARG('J') | Q5_ARG('R');
#endif
	if ((cmd->present & ~allowed) || (reset && (cmd->present & F)))
		return Q5_FORMAT;
	if (cmd->present & F) {
		int32_t rate;
		if (!scale(cmd->argument['F'-'A'], p->inches, &rate) || rate < Q5_SCALE || rate > 12000*Q5_SCALE)
			return Q5_LIMIT;
		n->feed = rate/Q5_SCALE;
	}
	enum Q5Plan result = set_axes(travel, p, cmd, reset, extruder_ready);
	if (result != Q5_MODAL || reset)
		return result;
	if (n->xyz[2] < 0 || n->xyz[2] > d->height*(Q5_SCALE/Q5_UNITS))
		return Q5_LIMIT;
	Q5Line line = {point(p), point(n), n->feed, n->acceleration};
#ifdef OPENQ5_ARCS
	if (arc)
		return curve(travel, p, cmd, d, survey, &line);
#endif
	if (line.from.x == line.to.x && line.from.y == line.to.y && line.from.z == line.to.z)
		return travel->extrusion ? Q5_LINE : Q5_MODAL;
	if (!q5_path_begin(&travel->path, d, survey, &line))
		return Q5_LIMIT;
	travel->has_path = 1;
	return Q5_LINE;
}

enum Q5Plan q5_travel(Q5Travel *travel, const Q5Position *p, const Q5GCode *cmd,
		const Q5Delta *d, const Q5Survey *survey, int extruder_ready) {
	travel->path.count = travel->path.index = 0;
	travel->extrusion = travel->has_path = travel->ready = 0;
	enum Q5Plan result = plan(travel, p, cmd, d, survey, extruder_ready);
	travel->ready = result == Q5_LINE || result == Q5_MODAL;
	if (!travel->ready)
		travel->extrusion = 0;
	return result;
}

int q5_commit_travel(Q5Position *p, Q5Travel *travel) {
	if (!travel->ready || (travel->has_path && (!travel->path.count || travel->path.index != travel->path.count)))
		return 0;
	copy(p, &travel->next);
	travel->ready = 0;
	return 1;
}

#if OPENQ5_REVISION >= 9
// M323 changes the logical height of a stationary tool. Carry the
// fractional remainder and G92 origin through both transitions. A later
// relative move must start at exactly the same three carriage heights.
int q5_change_correction(Q5Position *p, const Q5Delta *d, const Q5Survey *survey, int enable) {
	if (!p->located)
		return 1;
	Q5Point next = point(p);
	int height;
	if (!survey || survey->active > 1 || !q5_survey_correction(survey, next.x, next.y, &height))
		return 0;
	int shift = enable ? -height : height;
#if OPENQ5_REVISION >= 14
	// On enable the old Z is already the physical position. On
	// disable apply the old correction to get that same position.
	if (!enable)
		next.z += height;
#else
	next.z += shift;
#endif
	int32_t tower[3];
	if (!q5_delta_at(d, &next, tower))
		return 0;
	int z = p->xyz[2]+shift*(Q5_SCALE/Q5_UNITS);
#if OPENQ5_REVISION >= 14
	// Apply the same full-precision limit as the next travel command.
	// A rounded position at the last step can hide a fractional overshoot.
	if (z < 0 || z > d->height*(Q5_SCALE/Q5_UNITS))
		return 0;
#endif
	p->xyz[2] = z;
	return 1;
}

// A low point near the rim can put the opposite carriage more than
// one nominal machine height below its switch. At a known position
// the file model can lift straight up first, with normal path checks.
// Do not change the limit on the subsequent unreferenced approach.
enum Q5Plan q5_rehome_lift(Q5Travel *travel, const Q5Position *p, const Q5Delta *d,
		const Q5Survey *survey, unsigned speed) {
	travel->path.count = travel->path.index = 0;
	travel->extrusion = travel->has_path = travel->ready = 0;
	if (!p->located)
		return Q5_NOT_HOMED;
	Q5Point start = point(p), here = start;
	if (survey) {
		int correction;
		if (!q5_survey_correction(survey, here.x, here.y, &correction))
			return Q5_LIMIT;
		here.z += correction;
	}
	int32_t tower[3];
	if (!q5_delta_at(d, &here, tower))
		return Q5_LIMIT;
	int longest = 0;
	for (unsigned i = 0; i < 3; ++i) {
		int distance = d->ceiling[i]+d->trim[i]-tower[i];
		if (distance < 1)
			return Q5_LIMIT;
		if (distance > longest)
			longest = distance;
	}
	if (longest <= d->height+2*Q5_UNITS)
		return Q5_MODAL;
	int rise = longest-d->height;
	for (unsigned i = 0; i < 3; ++i)
		if (tower[i]+rise > d->ceiling[i]-2*Q5_UNITS)
			return Q5_LIMIT;
	Q5Line line = {start, start, speed, p->acceleration};
	line.to.z += rise;
	if (!q5_path_begin(&travel->path, d, survey, &line))
		return Q5_LIMIT;
	copy(&travel->next, p);
	travel->next.xyz[2] += rise*(Q5_SCALE/Q5_UNITS);
	travel->has_path = travel->ready = 1;
	return Q5_LINE;
}
#endif
