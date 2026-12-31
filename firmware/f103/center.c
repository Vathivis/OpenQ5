// Measure without changing the saved offset or applying compensation.
// A switch contact alone cannot establish the nozzle clearance.
#include "center.h"

enum {
	HEIGHT = 17482, TOP = HEIGHT-10*Q5_UNITS, NOMINAL = 1480,
	EARLIEST = NOMINAL+Q5_HEIGHT_LIMIT, FLOOR = NOMINAL-Q5_UNITS/2,
	RELEASE = 2*Q5_UNITS, STABLE = 3, OBSERVATIONS = 8
};

void q5_center_setup(Q5Center *c, const Q5Delta *d, const Q5Machine *m) {
	c->requested = c->phase = c->down = c->up = c->z = 0;
	c->latched = c->age = c->same = 0;
#if OPENQ5_REVISION >= 17
	c->origin = c->first = c->repeat = 0;
#endif
	// Retain the measured Z and probe profile for this check.
	c->valid = d->height == HEIGHT && m->length[2] == 218529 && !m->lift &&
#if OPENQ5_REVISION >= 20
		q5_home_measurement_trims(d, m) &&
#else
		d->trim[0] == 26 && d->trim[1] == 18 && !d->trim[2] &&
#endif
		!m->probe_high && !m->probe[0] && !m->probe[1] && m->probe[2] == 18500;
}

const char *q5_center_start(Q5Center *c, const Q5Point *from) {
	if (!c->valid || !c->requested || c->phase != Q5_CENTER_IDLE ||
			from->x || from->y || from->z != TOP)
		return "CENTER ORIGIN";
#if OPENQ5_REVISION >= 17
	q5_probe_begin(c, TOP);
#else
	c->phase = Q5_CENTER_DOWN;
#endif
	return 0;
}

#if OPENQ5_REVISION >= 17
void q5_probe_begin(Q5ProbeStroke *s, unsigned origin) {
	s->origin = origin;
	s->phase = Q5_CENTER_DOWN;
	s->down = s->up = s->first = s->repeat = s->z = 0;
	s->latched = s->age = s->same = 0;
}

unsigned q5_probe_period(const Q5ProbeStroke *s) {
#if OPENQ5_REVISION >= 18
	const unsigned confirm = 4000;
	if (s->phase == Q5_CENTER_DOWN) {
		if (s->repeat)
			return Q5_PROBE_SLOW_US;
		// Only a scheduled sample changes the next period. An input
		// latched between ticks must leave the current interval intact.
		return s->age ? confirm : q5_fast_step_period(s->down, 0);
	}
	if (s->phase == Q5_CENTER_UP) {
		unsigned end = s->repeat ? s->down : Q5_PROBE_BACK;
		unsigned taken = s->repeat ? Q5_PROBE_BACK : 0;
		if (s->up < taken || end <= s->up)
			return confirm;
		return q5_fast_step_period(s->up-taken, end-taken);
	}
	return 0;
#else
	return s->repeat && s->phase == Q5_CENTER_DOWN ? Q5_PROBE_SLOW_US : Q5_PROBE_FAST_US;
#endif
}

static unsigned height(const Q5ProbeStroke *s) {
	return s->origin-(s->down-s->up);
}

enum Q5ProbeFault q5_probe_poll(Q5ProbeStroke *s, unsigned inputs) {
	if (inputs & ~Q5_HOME_PROBE)
		return Q5_PROBE_SWITCH;
	if (s->origin <= Q5_PROBE_HIGH || s->origin > TOP || s->down < s->up ||
			s->down-s->up > s->origin-Q5_PROBE_LOW)
		return Q5_PROBE_STATE;
	if (!(inputs & Q5_HOME_PROBE))
		return Q5_PROBE_OK;
	if (s->phase == Q5_CENTER_DOWN) {
		// Once seen, even a short closure suppresses every subsequent
		// downward pulse in this approach. Confirm it at rest.
		s->latched = 1;
		if (height(s) > Q5_PROBE_HIGH)
			return Q5_PROBE_EARLY;
		if (s->repeat && height(s) > s->first+Q5_PROBE_TOLERANCE)
			return Q5_PROBE_DISAGREE;
		return Q5_PROBE_OK;
	}
	if (s->phase != Q5_CENTER_UP || s->same >= STABLE)
		return Q5_PROBE_RECONTACT;
	unsigned lifted = s->up-(s->repeat ? Q5_PROBE_BACK : 0);
	return lifted >= RELEASE ? Q5_PROBE_STUCK : Q5_PROBE_OK;
}

enum Q5ProbeFault q5_probe_tick(Q5ProbeStroke *s, unsigned inputs, unsigned *step) {
	*step = 0;
	enum Q5ProbeFault fault = q5_probe_poll(s, inputs);
	if (fault)
		return fault;
	if (s->phase == Q5_CENTER_DOWN) {
		if (s->latched) {
			if (++s->age > OBSERVATIONS)
				return Q5_PROBE_BOUNCE;
			s->same = inputs ? s->same+1 : 0;
			if (s->same == STABLE) {
				if (s->repeat)
					s->z = height(s);
				else
					s->first = height(s);
				s->phase = Q5_CENTER_UP;
				s->age = s->same = s->latched = 0;
			}
			return Q5_PROBE_OK;
		}
		if (height(s) <= Q5_PROBE_LOW)
			return Q5_PROBE_MISS;
		if (s->repeat && height(s)+Q5_PROBE_TOLERANCE <= s->first)
			return Q5_PROBE_DISAGREE;
	} else if (s->phase == Q5_CENTER_UP) {
		s->same = inputs ? 0 : s->same+1;
		// Confirm release even if the switch opened on the last step
		// of the backoff. Do not extend the backoff to get a reading.
		if (!s->repeat && s->up == Q5_PROBE_BACK) {
			if (s->same >= STABLE) {
				s->repeat = 1;
				s->phase = Q5_CENTER_DOWN;
				s->age = s->same = s->latched = 0;
			}
			return Q5_PROBE_OK;
		}
		if (s->up == s->down) {
			if (!s->repeat || !s->z || s->same < STABLE)
				return Q5_PROBE_STUCK;
			s->phase = Q5_CENTER_DONE;
			return Q5_PROBE_OK;
		}
	} else {
		return Q5_PROBE_STATE;
	}
	*step = 7;
	return Q5_PROBE_OK;
}

static const char *center_error(enum Q5ProbeFault fault) {
	switch (fault) {
	case Q5_PROBE_OK: return 0;
	case Q5_PROBE_EARLY: return "CENTER EARLY";
	case Q5_PROBE_MISS: return "CENTER MISS";
	case Q5_PROBE_BOUNCE: return "CENTER BOUNCE";
	case Q5_PROBE_STUCK: return "CENTER STUCK";
	case Q5_PROBE_RECONTACT: return "CENTER RECONTACT";
	case Q5_PROBE_SWITCH: return "CENTER SWITCH";
	case Q5_PROBE_DISAGREE: return "CENTER REPEAT";
	default: return "CENTER STATE";
	}
}

const char *q5_center_poll(Q5Center *c, unsigned inputs) {
	return center_error(q5_probe_poll(c, inputs));
}

const char *q5_center_tick(Q5Center *c, unsigned inputs, unsigned *step) {
	return center_error(q5_probe_tick(c, inputs, step));
}
#else
const char *q5_center_poll(Q5Center *c, unsigned inputs) {
	if (inputs & ~Q5_HOME_PROBE)
		return "CENTER SWITCH";
	if (!(inputs & Q5_HOME_PROBE))
		return 0;
	if (c->phase == Q5_CENTER_DOWN) {
		// Freeze the descent at the first observation including a signal
		// between scheduled reads. A subsequent open input cannot resume it.
		c->latched = 1;
		return c->down < TOP-EARLIEST ? "CENTER EARLY" : 0;
	}
	if (c->phase != Q5_CENTER_UP || c->same >= STABLE)
		return "CENTER RECONTACT";
	return c->up >= RELEASE ? "CENTER STUCK" : 0;
}

const char *q5_center_tick(Q5Center *c, unsigned inputs, unsigned *step) {
	*step = 0;
	const char *error = q5_center_poll(c, inputs);
	if (error)
		return error;
	if (c->phase == Q5_CENTER_DOWN) {
		if (c->latched) {
			if (++c->age > OBSERVATIONS)
				return "CENTER BOUNCE";
			c->same = inputs ? c->same+1 : 0;
			if (c->same == STABLE) {
				c->z = TOP-c->down;
				c->same = 0;
				c->phase = Q5_CENTER_UP;
			}
			return 0;
		}
		if (c->down >= TOP-FLOOR)
			return "CENTER MISS";
	} else if (c->phase == Q5_CENTER_UP) {
		c->same = inputs ? 0 : c->same+1;
		if (c->up == c->down) {
			if (c->same < STABLE)
				return "CENTER STUCK";
			c->phase = Q5_CENTER_DONE;
			return 0;
		}
	} else {
		return "CENTER STATE";
	}
	*step = 7;
	return 0;
}
#endif
