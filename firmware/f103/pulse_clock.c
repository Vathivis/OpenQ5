// Absolute deadlines for the four-axis queue. The caller owns the timer,
// interlocks and any outputs. The clock cannot itself drive a pin.
#include "pulse_clock.h"

static unsigned elapsed(unsigned now, unsigned before) {
	return (now-before) & Q5_CLOCK_MASK;
}

int q5_clock_abort(Q5PulseClock *c, enum Q5PulseFault cause) {
	c->mode = Q5_CLOCK_FAULT;
	c->step = c->positive = 0;
	return c->queue ? q5_pulses_fail(c->queue, cause) : 0;
}

static int schedule(Q5PulseClock *c, unsigned now) {
	// Split long waits without leaving a sub-tick tail. Keep the sum
	// exact. Even a late interrupt must not shift subsequent deadlines.
	unsigned span = c->remaining;
	if (span > Q5_CLOCK_SLICE) {
		span = Q5_CLOCK_SLICE;
		if (c->remaining-span < Q5_MIN_TICK_US)
			span = c->remaining-Q5_MIN_TICK_US;
	}
	if (span < Q5_MIN_TICK_US)
		return q5_clock_abort(c, Q5_PULSE_BAD_PLAN);
	if (elapsed(now, c->due) > span-Q5_CLOCK_RESERVE)
		return q5_clock_abort(c, Q5_PULSE_LATE);
	c->remaining -= span;
	c->due = (c->due+span) & Q5_CLOCK_MASK;
	c->compare = (c->compare+span) & 65535;
	c->mode = Q5_CLOCK_WAIT;
	return 1;
}

#if OPENQ5_REVISION >= 6
// Single TIM2 consumer. A successful allow has acquired both the current
// event and, unless last, its successor. The producer can add events but
// cannot release either slot. Only the consumer advances tail on ack.
static const Q5Pulse *acquired(const Q5PulseQueue *q) {
	return &q->event[q->tail & (Q5_PULSES-1)];
}
#endif

static int prepare(Q5PulseClock *c, unsigned now) {
#if OPENQ5_REVISION >= 6
	// After an ack, tail points at that acquired successor. The next
	// interrupt checks the live interlocks again before using the event.
	const Q5Pulse *p = c->events ? acquired(c->queue) : q5_pulses_front(c->queue);
#else
	const Q5Pulse *p = q5_pulses_front(c->queue);
#endif
	if (!p)
		return q5_clock_abort(c, Q5_PULSE_EMPTY);
	c->positive = p->positive;
	c->remaining = p->us;
	return schedule(c, now);
}

int q5_clock_begin(Q5PulseClock *c, Q5PulseQueue *q, unsigned epoch) {
	if (c->mode == Q5_CLOCK_WAIT || c->mode == Q5_CLOCK_EVENT)
		return 0;
	c->queue = q;
	c->compare = c->step = c->events = c->interrupts = c->worst_us = 0;
	c->due = epoch & Q5_CLOCK_MASK;
	return prepare(c, epoch);
}

static enum Q5ClockMode fail(Q5PulseClock *c, enum Q5PulseFault cause) {
	q5_clock_abort(c, cause);
	return Q5_CLOCK_FAULT;
}

enum Q5ClockMode q5_clock_at(Q5PulseClock *c, unsigned now, unsigned inputs, int warm) {
	if (c->mode != Q5_CLOCK_WAIT)
		return fail(c, Q5_PULSE_FAILED);
	++c->interrupts;
	unsigned late = elapsed(now, c->due);
	if (late > c->worst_us)
		c->worst_us = late;
	if (late > Q5_CLOCK_LATE)
		return fail(c, Q5_PULSE_LATE);
	if (inputs)
		return fail(c, inputs & Q5_HOME_CANCEL ? Q5_PULSE_STOP : Q5_PULSE_LIMIT);
#if OPENQ5_REVISION >= 6
	// A split delay must not reserve an event until its final compare.
	const Q5Pulse *p;
	if (c->remaining)
		p = q5_pulses_front(c->queue);
	else {
		if (!q5_pulses_allow(c->queue, inputs, warm))
			return fail(c, Q5_PULSE_FAILED);
		p = acquired(c->queue);
	}
#else
	const Q5Pulse *p = q5_pulses_front(c->queue);
#endif
	if (!p || c->positive != p->positive)
		return fail(c, Q5_PULSE_FAILED);
	if (p->needs_heat && !warm)
		return fail(c, Q5_PULSE_COLD);
	if (c->remaining) {
		schedule(c, now);
		return c->mode;
	}
#if OPENQ5_REVISION < 6
	if (!q5_pulses_allow(c->queue, inputs, warm))
		return fail(c, Q5_PULSE_FAILED);
#endif
	c->step = p->step;
	c->started = now;
	c->mode = Q5_CLOCK_EVENT;
	return c->mode;
}

enum Q5ClockMode q5_clock_ack(Q5PulseClock *c, unsigned now, unsigned actual, unsigned inputs) {
	if (c->mode != Q5_CLOCK_EVENT || actual != c->step)
		return fail(c, Q5_PULSE_FAILED);
	c->step = 0;
	if (inputs)
		return fail(c, inputs & Q5_HOME_CANCEL ? Q5_PULSE_STOP : Q5_PULSE_LIMIT);
	if (elapsed(now, c->started) > Q5_MIN_TICK_US-Q5_CLOCK_RESERVE)
		return fail(c, Q5_PULSE_LATE);
	if (!q5_pulses_ack(c->queue))
		return fail(c, Q5_PULSE_FAILED);
	++c->events;
	if (c->queue->complete) {
		c->mode = Q5_CLOCK_DONE;
		c->positive = 0;
	} else {
		prepare(c, now);
	}
	return c->mode;
}
