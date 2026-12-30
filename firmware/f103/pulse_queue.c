#include "pulse_queue.h"

_Static_assert((Q5_PULSES & (Q5_PULSES-1)) == 0, "Power-of-two ring required");
_Static_assert(__atomic_always_lock_free(sizeof(unsigned), 0), "Word access must be lock free");

static unsigned read_word(const unsigned *p) {
	return __atomic_load_n(p, __ATOMIC_ACQUIRE);
}

static void publish(unsigned *p, unsigned value) {
	__atomic_store_n(p, value, __ATOMIC_RELEASE);
}

int q5_pulses_fail(Q5PulseQueue *q, enum Q5PulseFault cause) {
	unsigned idle = 0;
	__atomic_compare_exchange_n(&q->fault, &idle, cause ? cause : Q5_PULSE_FAILED,
		0, __ATOMIC_RELEASE, __ATOMIC_RELAXED);
	return 0;
}

int q5_pulses_begin(Q5PulseQueue *q, Q5Executor *x) {
	if (q->exec || x->mode != Q5_RUN_FEED || !x->position.located ||
			x->feed.travel != &x->travel || !x->feed.issued || !x->feed.segments ||
			x->feed.delay_us != x->delay_us)
		return 0;
	q->exec = x;
	q->head = q->tail = q->fault = q->complete = q->pending = q->sealed = 0;
	return 1;
}

unsigned q5_pulses_count(const Q5PulseQueue *q) {
	unsigned tail = read_word(&q->tail);
	return read_word(&q->head)-tail;
}

int q5_pulses_fill(Q5PulseQueue *q, unsigned budget, unsigned now) {
	Q5Executor *x = q->exec;
	if (!x || x->mode != Q5_RUN_FEED || !x->position.located || x->feed.travel != &x->travel)
		return q5_pulses_fail(q, Q5_PULSE_BAD_PLAN);
	if (read_word(&q->fault))
		return 0;
	int need = x->travel.extrusion != 0;
	if (!q5_heat_guard(&x->heat, now, 0) || (need && !q5_extrusion_ready(&x->heat, now)))
		return q5_pulses_fail(q, Q5_PULSE_COLD);
	Q5Feed *f = &x->feed;
	while (budget-- && !q->sealed && q5_pulses_count(q) < Q5_PULSES) {
		unsigned head = q->head;
		// The interpreter has already prepared the first event. Advance
		// only the planner here. Leave its final commit for pulses_end.
		if (head && q5_feed_next(f, &x->position, 0, 1) != 1)
			return q5_pulses_fail(q, Q5_PULSE_BAD_PLAN);
		if (f->delay_us < Q5_MIN_TICK_US || (f->step | f->positive) > 15 ||
				(!need && (f->step & 8)) || f->issued > f->segments)
			return q5_pulses_fail(q, Q5_PULSE_BAD_PLAN);
		x->delay_us = f->delay_us;
		q->sealed = f->issued == f->segments && !f->dda.left;
		Q5Pulse *p = &q->event[head & (Q5_PULSES-1)];
		p->us = f->delay_us;
		p->step = f->step;
		p->positive = f->positive;
		p->needs_heat = need;
		p->last = q->sealed;
		publish(&q->head, head+1);
		if (read_word(&q->fault))
			return 0;
	}
	return 1;
}

const Q5Pulse *q5_pulses_front(Q5PulseQueue *q) {
	if (!q->exec || read_word(&q->fault) || read_word(&q->complete))
		return 0;
	if (read_word(&q->exec->mode) != Q5_RUN_FEED) {
		q5_pulses_fail(q, Q5_PULSE_STOP);
		return 0;
	}
	unsigned tail = q->tail;
	if (read_word(&q->head) == tail) {
		q5_pulses_fail(q, Q5_PULSE_EMPTY);
		return 0;
	}
	return &q->event[tail & (Q5_PULSES-1)];
}

int q5_pulses_allow(Q5PulseQueue *q, unsigned inputs, int warm) {
	const Q5Pulse *p = q5_pulses_front(q);
	if (!p)
		return 0;
	if (q->pending)
		return q5_pulses_fail(q, Q5_PULSE_FAILED);
	if (inputs)
		return q5_pulses_fail(q, inputs & Q5_HOME_CANCEL ? Q5_PULSE_STOP : Q5_PULSE_LIMIT);
	if (p->needs_heat && !warm)
		return q5_pulses_fail(q, Q5_PULSE_COLD);
	// Leave at least one look-ahead event unless this really is the end.
	if (!p->last && q5_pulses_count(q) < 2)
		return q5_pulses_fail(q, Q5_PULSE_EMPTY);
	q->pending = 1;
	return 1;
}

int q5_pulses_ack(Q5PulseQueue *q) {
	const Q5Pulse *p = q5_pulses_front(q);
	if (!p)
		return 0;
	if (!q->pending)
		return q5_pulses_fail(q, Q5_PULSE_FAILED);
	q->pending = 0;
	unsigned last = p->last;
	publish(&q->tail, q->tail+1);
	if (last)
		publish(&q->complete, 1);
	return 1;
}

int q5_pulses_end(Q5PulseQueue *q, unsigned now, unsigned inputs) {
	Q5Executor *x = q->exec;
	if (!x)
		return 0;
	q->exec = 0;
	unsigned fault = read_word(&q->fault);
	if (inputs & Q5_HOME_CANCEL || fault == Q5_PULSE_STOP)
		return q5_exec_stop(x, Q5_RUN_CANCEL, inputs);
	if (inputs || fault == Q5_PULSE_LIMIT)
		return q5_exec_stop(x, Q5_RUN_SWITCH, inputs);
	if (fault == Q5_PULSE_COLD)
		return q5_exec_stop(x, Q5_RUN_TEMPERATURE, x->heat.fault);
	if (fault || !q->sealed || !read_word(&q->complete) || q5_pulses_count(q) ||
			x->mode != Q5_RUN_FEED || x->feed.dda.left || x->feed.issued != x->feed.segments)
		return q5_exec_stop(x, Q5_RUN_TIMING, fault);
	int ok = q5_exec_tick(x, now, 0, x->delay_us);
	// The consumer already sent this last event. Do not send it again.
	x->step = x->positive = 0;
	return ok;
}
