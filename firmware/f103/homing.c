// Native delta referencing. See src/f103/sd_home_delta.c and config.c.
// Use actual switch samples, never substitute a successful contact mask.
#include "homing.h"

enum {
	ALL = 7, RELEASE_STEPS = 2*Q5_UNITS, REPEAT_ERROR = Q5_UNITS/4,
	STABLE = 3
};

#if OPENQ5_REVISION >= 20
int q5_home_measurement_trims(const Q5Delta *d, const Q5Machine *m) {
	unsigned reference = 0;
	for (unsigned i = 0; i < 3; ++i) {
		int trim = d->trim[i];
		if (trim < 0 || trim > Q5_UNITS/2 || trim != m->offset[i])
			return 0;
		reference |= !trim;
	}
	return reference;
}
#endif

#if OPENQ5_REVISION >= 18
static unsigned fast_rate(unsigned at, unsigned length) {
	if (length && at > length-at)
		at = length-at;
	const unsigned speed = Q5_FAST_MM_S*Q5_UNITS;
	const unsigned slope = 2*Q5_FAST_ACCEL*Q5_UNITS;
	if (at >= (speed*speed+slope-1)/slope)
		return speed;
	return q5_isqrt(slope*at);
}

unsigned q5_fast_step_period(unsigned sent, unsigned length) {
	if (length && sent >= length)
		return 0;
	unsigned sum = fast_rate(sent, length)+fast_rate(sent+1, length);
	if (!sum)
		sum = q5_isqrt(Q5_FAST_ACCEL*Q5_UNITS);
	return (2000000+sum-1)/sum;
}
#endif

static enum Q5HomePhase fail(Q5Home *h, enum Q5HomeFault cause) {
	h->phase = Q5_HOME_FAILED;
	h->fault = cause;
	h->step = h->positive = h->delay_us = 0;
	return Q5_HOME_FAILED;
}

static enum Q5HomePhase enter(Q5Home *h, enum Q5HomePhase phase) {
	h->phase = phase;
	h->step = h->stable = h->settle = 0;
	for (unsigned i = 0; i < 3; ++i)
		h->moved[i] = h->age[i] = h->same[i] = 0;
	h->positive = phase == Q5_HOME_SEEK || phase == Q5_HOME_REPEAT;
#if OPENQ5_REVISION >= 18
	for (unsigned i = 0; i < 3; ++i)
		h->contact_us[i] = 0;
	if (phase == Q5_HOME_BACK || phase == Q5_HOME_ALIGN)
		h->delay_us = h->back_us;
	else
		h->delay_us = phase == Q5_HOME_DONE ? 0 : phase == Q5_HOME_SEEK ? h->fast_us : h->slow_us;
#else
	h->delay_us = phase == Q5_HOME_DONE ? 0 : phase == Q5_HOME_SEEK ? h->fast_us : 3*h->fast_us;
#endif
	return phase;
}

int q5_home_begin(Q5Home *h, const Q5Delta *d, const Q5Machine *m, unsigned first_limit) {
	fail(h, Q5_HOME_PROFILE);
	if (d->height <= RELEASE_STEPS || d->height > 230*Q5_UNITS || !first_limit ||
			first_limit > (unsigned)d->height+RELEASE_STEPS || m->drive != 3 ||
			m->home[2] < 1000 || m->home[2] > 30000)
		return 0;
	unsigned reference = 0;
	for (unsigned i = 0; i < 3; ++i) {
		if (m->direction[i] != 1 || m->dual[i] || m->invert[i] || m->enable[i] ||
				m->steps[i] != 1000*Q5_UNITS || d->trim[i] != m->offset[i] ||
				d->trim[i] < 0 || d->trim[i] > RELEASE_STEPS)
			return 0;
		h->trim[i] = d->trim[i];
		reference |= !d->trim[i];
	}
	if (!reference)
		return 0;
	h->height = d->height;
	h->first_limit = first_limit;
#if OPENQ5_REVISION >= 19
	for (unsigned i = 0; i < 3; ++i)
		h->absolute[i] = h->spread[i] = 0;
#endif
	unsigned rate = Q5_UNITS*m->home[2];
	h->fast_us = (1000000000u+rate-1)/rate;
#if OPENQ5_REVISION >= 18
	h->back_us = h->slow_us = 3*h->fast_us;
#endif
	h->fault = Q5_HOME_OK;
	enter(h, Q5_HOME_CHECK);
	return 1;
}

#if OPENQ5_REVISION >= 19
// A switch must already be stable to extend another tower's first pass.
// The earliest confirmed contact bounds the remaining height difference.
// The common first_limit still applies to every unqualified approach.
static int within_grid(const Q5Home *h, unsigned i) {
	if (!h->stable || h->moved[i] >= h->absolute[i])
		return 0;
	unsigned first = h->moved[i];
	for (unsigned j = 0; j < 3; ++j)
		if ((h->stable & (1u << j)) && h->moved[j] < first)
			first = h->moved[j];
	return h->moved[i]-first < h->spread[i];
}
#endif

// Do not step past a raw contact while waiting for stable confirmation.
// Other towers keep their individual limits. A lost contact never results
// in another upward pulse on that tower in this approach.
static enum Q5HomePhase seek(Q5Home *h, unsigned switches) {
	int repeat = h->phase == Q5_HOME_REPEAT;
	unsigned limit = repeat ? RELEASE_STEPS+REPEAT_ERROR : h->first_limit;
	for (unsigned i = 0; i < 3; ++i) {
		unsigned bit = 1u << i;
		if (h->stable & bit) {
			if (!(switches & bit))
				return fail(h, Q5_HOME_UNSTABLE);
		} else if (h->age[i] || (switches & bit)) {
			if (!h->moved[i])
				return fail(h, Q5_HOME_BLOCKED);
#if OPENQ5_REVISION >= 18
			// A raw contact inhibits this tower immediately. Preserve the
			// 5 ms confirmation spacing while the other towers keep moving.
			if (!repeat && h->age[i] && h->contact_us[i] < 5000) {
				if (!(switches & bit))
					h->same[i] = 0;
				continue;
			}
			h->contact_us[i] = 0;
#endif
			if (++h->age[i] > Q5_HOME_SAMPLES)
				return fail(h, Q5_HOME_UNSTABLE);
			h->same[i] = switches & bit ? h->same[i]+1 : 0;
			if (h->same[i] == STABLE) {
				if (repeat && h->moved[i] < RELEASE_STEPS-REPEAT_ERROR)
					return fail(h, Q5_HOME_DISAGREE);
				h->stable |= bit;
			}
		} else {
#if OPENQ5_REVISION >= 19
			if (h->moved[i] >= limit && (repeat || !within_grid(h, i)))
#else
			if (h->moved[i] >= limit)
#endif
				return fail(h, Q5_HOME_RANGE);
			h->step |= bit;
		}
	}
	if (h->stable == ALL)
		return enter(h, repeat ? Q5_HOME_ALIGN : Q5_HOME_BACK);
	return h->phase;
}

// Require all three releases. The second descent applies each saved trim
// plus a common 2 mm pull-off so the final position has clearance.
static enum Q5HomePhase back(Q5Home *h, unsigned switches) {
	int align = h->phase == Q5_HOME_ALIGN;
	for (unsigned i = 0; i < 3; ++i) {
		unsigned bit = 1u << i;
		if (switches & bit) {
			if ((h->stable & bit) || h->moved[i] >= RELEASE_STEPS)
				return fail(h, Q5_HOME_RELEASE);
			h->same[i] = 0;
		} else if (++h->same[i] >= STABLE) {
			h->stable |= bit;
		}
		if (h->moved[i] < RELEASE_STEPS+(align ? h->trim[i] : 0))
			h->step |= bit;
	}
	if (!h->step && ++h->settle >= STABLE) {
		if (h->stable != ALL)
			return fail(h, Q5_HOME_RELEASE);
		return enter(h, align ? Q5_HOME_DONE : Q5_HOME_REPEAT);
	}
	return h->phase;
}

enum Q5HomePhase q5_home_tick(Q5Home *h, unsigned inputs, unsigned elapsed_us) {
	h->step = 0;
	if (h->phase == Q5_HOME_FAILED)
		return Q5_HOME_FAILED;
	if (inputs & ~ALL)
		return fail(h, Q5_HOME_STOP);
	if (h->phase == Q5_HOME_DONE)
		return inputs ? fail(h, Q5_HOME_BLOCKED) : Q5_HOME_DONE;
#if OPENQ5_REVISION >= 20
	if (!h->delay_us || elapsed_us < h->delay_us || elapsed_us-h->delay_us > Q5_STEP_SLACK_US)
#else
	if (!h->delay_us || elapsed_us < h->delay_us || elapsed_us > 2*h->delay_us)
#endif
		return fail(h, Q5_HOME_TIME);
	switch (h->phase) {
	case Q5_HOME_CHECK:
		if (inputs)
			return fail(h, Q5_HOME_BLOCKED);
		if (++h->settle == STABLE)
			return enter(h, Q5_HOME_SEEK);
		break;
	case Q5_HOME_SEEK: case Q5_HOME_REPEAT:
#if OPENQ5_REVISION >= 18
		for (unsigned i = 0; i < 3; ++i)
			if (h->age[i] && !(h->stable & (1u << i)))
				h->contact_us[i] += elapsed_us;
#endif
		seek(h, inputs);
		break;
	case Q5_HOME_BACK: case Q5_HOME_ALIGN:
		back(h, inputs);
		break;
	default:
		return fail(h, Q5_HOME_PROFILE);
	}
	for (unsigned i = 0; i < 3; ++i)
		if (h->step & (1u << i))
			++h->moved[i];
	return h->phase;
}

int q5_home_position(const Q5Home *h, Q5Point *p) {
	if (h->phase != Q5_HOME_DONE || h->fault != Q5_HOME_OK)
		return 0;
	p->x = p->y = 0;
	p->z = h->height-RELEASE_STEPS;
	return 1;
}
