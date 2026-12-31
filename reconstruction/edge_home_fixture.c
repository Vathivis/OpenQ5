// Count simulated first-pass pulses independently of the ARM planner.
// Inputs are synthesized from the emitted masks. No board I/O is linked.
#include "../firmware/f103/grid_cycle.h"

typedef struct {
	unsigned contact[3], lose_at, lose_mask;
	unsigned sent[3], absolute[3], spread[3], phase, fault, stable;
} EdgeTrace;

int q5_fixture_edge(Q5Home *h, EdgeTrace *trace, unsigned repeat);

int q5_fixture_edge(Q5Home *h, EdgeTrace *trace, unsigned repeat) {
	for (unsigned i = 0; i < 3; ++i) {
		trace->absolute[i] = h->absolute[i];
		trace->spread[i] = h->spread[i];
		trace->sent[i] = 0;
	}
	h->fast_us = Q5_FAST_PERIOD_US;
	h->slow_us = Q5_HOME_SLOW_US;
	for (unsigned n = 0; n < 3; ++n)
		q5_home_tick(h, 0, h->delay_us);
	if (h->phase != Q5_HOME_SEEK || h->step)
		return 0;
	// Exercise the second seek in isolation with the same caps installed.
	if (repeat) {
		h->phase = Q5_HOME_REPEAT;
		h->delay_us = h->slow_us;
	}
	for (unsigned tick = 0; tick < 26000; ++tick) {
		unsigned inputs = 0;
		for (unsigned i = 0; i < 3; ++i)
			if (trace->sent[i] >= trace->contact[i])
				inputs |= 1u << i;
		if (trace->lose_at && tick >= trace->lose_at)
			inputs &= ~trace->lose_mask;
		q5_home_tick(h, inputs, h->delay_us);
		if (h->step & inputs)
			return 0;
		if (h->phase != (repeat ? Q5_HOME_REPEAT : Q5_HOME_SEEK)) {
			trace->phase = h->phase;
			trace->fault = h->fault;
			trace->stable = h->stable;
			return !h->step;
		}
		for (unsigned i = 0; i < 3; ++i) {
			trace->sent[i] += (h->step >> i) & 1;
			if (trace->sent[i] != h->moved[i] || trace->sent[i] > trace->contact[i])
				return 0;
		}
	}
	return 0;
}
