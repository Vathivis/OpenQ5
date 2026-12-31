// The first physical contact is a measurement only. Do not write a map,
// change the saved offset or infer nozzle clearance from this result.
#include "center.h"

enum {
	HEIGHT = 17482, TOP = HEIGHT-10*Q5_UNITS, NOMINAL = 1480,
	EARLIEST = NOMINAL+Q5_HEIGHT_LIMIT, FLOOR = NOMINAL-Q5_UNITS/2,
	RELEASE = 2*Q5_UNITS, STABLE = 3, OBSERVATIONS = 8
};

void q5_center_setup(Q5Center *c, const Q5Delta *d, const Q5Machine *m) {
	c->requested = c->phase = c->down = c->up = c->z = 0;
	c->latched = c->age = c->same = 0;
	// Only the saved profile of the measured Q5 is qualified for this check.
	c->valid = d->height == HEIGHT && m->length[2] == 218529 && !m->lift &&
		d->trim[0] == 26 && d->trim[1] == 18 && !d->trim[2] &&
		!m->probe_high && !m->probe[0] && !m->probe[1] && m->probe[2] == 18500;
}

const char *q5_center_start(Q5Center *c, const Q5Point *from) {
	if (!c->valid || !c->requested || c->phase != Q5_CENTER_IDLE ||
			from->x || from->y || from->z != TOP)
		return "CENTER ORIGIN";
	c->phase = Q5_CENTER_DOWN;
	return 0;
}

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
