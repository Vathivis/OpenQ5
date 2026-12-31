// Switch reference on the F103. Never use a virtual switch or a saved
// position here. The drive is disabled after the test, so position is lost.
#include "reference.h"
#include "bench.h"

#if OPENQ5_REVISION >= 18
#define REFERENCE_DELAY_US q5_bench_delay_us
#else
#define REFERENCE_DELAY_US diag_delay_us
#endif

enum { PERIOD = 5000 };
#if OPENQ5_REVISION < 10
enum { SKEW = Q5_UNITS };
#endif

int q5_reference_begin(Q5Reference *r, const Q5Delta *d, const Q5Machine *m) {
#if OPENQ5_REVISION >= 11
	// No starting position or relative carriage gap is known. This
	// initial range applies until a stable first contact is available.
	unsigned approach = d->height+2*Q5_UNITS;
#elif OPENQ5_REVISION == 10
	unsigned approach = Q5_SEEK_Y;
#else
	unsigned approach = 8*Q5_UNITS;
#endif
	if (m->home[2] != 30000 || !q5_home_begin(&r->home, d, m, approach))
		return 0;
	for (unsigned i = 0; i < 3; ++i) {
		if (r->home.trim[i] > Q5_UNITS/2)
			return 0;
		for (unsigned j = 0; j < Q5_PHASES; ++j)
			r->counts[j][i] = 0;
	}
#if OPENQ5_REVISION >= 13
	if (d->height < Q5_TRAVEL+2*Q5_UNITS)
		return 0;
	r->geometry = d;
	r->dda.left = r->travel_us = 0;
#endif
	r->contact = r->up = 0;
#if OPENQ5_REVISION >= 15
	q5_center_setup(&r->center, d, m);
#endif
#if OPENQ5_REVISION >= 16
	q5_grid_reset(&r->grid);
	r->direction_mask = r->interval_start = 0;
#endif
#if OPENQ5_REVISION >= 20
	// A normal home uses the saved height and trims. The extra travel
	// near the survey rim is available only on a matching frame.
	if (r->center.valid)
		q5_grid_home(&r->home, d, m);
#elif OPENQ5_REVISION >= 19
	if (!r->center.valid || !q5_grid_home(&r->home, d, m))
		return 0;
#endif
#if OPENQ5_REVISION >= 18
	r->home.back_us = r->home.fast_us = Q5_FAST_PERIOD_US;
	r->home.delay_us = r->home.slow_us = Q5_HOME_SLOW_US;
#else
	r->home.fast_us = PERIOD;
	r->home.delay_us = 3*PERIOD;
#endif
	return 1;
}

static unsigned inputs(void) {
	unsigned a = REG32(GPIOA+8), c = REG32(GPIOC+8);
	return (a & BIT(15) ? 1u : 0u) | (a & BIT(12) ? 2u : 0u) |
		(c & BIT(4) ? 4u : 0u) | (a & BIT(11) ? 0u : Q5_HOME_PROBE);
}

static int direction(unsigned up) {
	return q5_bench_pin(GPIOE, 2, up) && q5_bench_pin(GPIOB, 9, up) && q5_bench_pin(GPIOB, 4, up);
}

static int set_direction(Q5Reference *r, unsigned up, int first) {
	BSRR(GPIOE) = BIT(2) << (up ? 0 : 16);
	BSRR(GPIOB) = (BIT(9) | BIT(4)) << (up ? 0 : 16);
	if (first) {
		pin_mode(GPIOE, 2, 2);
		pin_mode(GPIOB, 9, 2);
		pin_mode(GPIOB, 4, 2);
	}
	REFERENCE_DELAY_US(10);
	r->up = up;
	return direction(up);
}

#if OPENQ5_REVISION >= 16
// A horizontal delta move can raise one tower and lower another.
// Change only directions required for this group, with all steps low.
static int grid_direction(unsigned mask) {
	return q5_bench_pin(GPIOE, 2, !!(mask & 1)) && q5_bench_pin(GPIOB, 9, !!(mask & 2)) &&
		q5_bench_pin(GPIOB, 4, !!(mask & 4));
}

static int grid_set_direction(Q5Reference *r) {
	const Q5GridCycle *g = &r->grid;
	unsigned old = r->direction_mask;
	unsigned next = (old & ~g->mask) | (g->positive & g->mask);
	if (next == old)
		return 1;
	if (!q5_bench_pins(1) || !grid_direction(old))
		return 0;
	BSRR(GPIOE) = BIT(2) << (next & 1 ? 0 : 16);
	BSRR(GPIOB) = (BIT(9) << (next & 2 ? 0 : 16)) | (BIT(4) << (next & 4 ? 0 : 16));
	REFERENCE_DELAY_US(10);
	r->direction_mask = next;
	return grid_direction(next);
}
#endif

static int input_modes(void) {
	unsigned a = REG32(GPIOA+4), c = REG32(GPIOC);
	// PA15, PA12, PA11 and PC4 must still be floating inputs.
	return (a & 0xf00ff000) == 0x40044000 && (c & 0xf0000) == 0x40000;
}

const char *q5_reference_start(Q5Reference *r) {
	if (!input_modes())
		return "INPUT MODE";
	if (r->home.phase != Q5_HOME_CHECK || !set_direction(r, 1, 1))
		return "DIRECTION";
	if (!q5_open_inputs() || !q5_bench_pins(0))
		return "START PINS";
	BSRR(GPIOE) = BIT(4+16) | BIT(1+16);
	BSRR(GPIOB) = BIT(8+16);
	REFERENCE_DELAY_US(10);
	return q5_reference_poll(r);
}

// Latch first contact even between scheduled ticks. During an upward
// approach a tower cannot step again while that contact is debounced.
const char *q5_reference_poll(Q5Reference *r) {
#if OPENQ5_REVISION >= 16
	if (r->grid.stage) {
		if (!grid_direction(r->direction_mask))
			return "GRID DIRECTION";
	} else
#endif
		if (!direction(r->up))
			return "DIRECTION";
	if (!q5_bench_pins(1))
		return "ACTIVE PINS";
	if (!input_modes())
		return "INPUT MODE";
	unsigned now = inputs();
#if OPENQ5_REVISION >= 16
	if (r->grid.stage)
		return r->grid.mask ? q5_grid_recheck(&r->grid, now) : q5_grid_poll(&r->grid, now);
#endif
#if OPENQ5_REVISION >= 15
	if (r->center.phase != Q5_CENTER_IDLE)
		return q5_center_poll(&r->center, now);
#endif
	if (now & Q5_HOME_PROBE)
		return "PROBE";
#if OPENQ5_REVISION >= 13
	if (r->home.phase == Q5_HOME_DONE && now)
		return "RECONTACT";
#endif
	if (r->home.phase == Q5_HOME_CHECK && now)
		return "BLOCKED";
	if (r->up) {
		if (r->home.stable & ~now)
			return "LOST CONTACT";
		r->contact |= now;
	} else if (r->home.stable & now) {
		return "RECONTACT";
	}
	return 0;
}

static const char *fault(unsigned code) {
	switch (code) {
	case Q5_HOME_BLOCKED: return "BLOCKED";
	case Q5_HOME_RANGE: return "NO CONTACT";
	case Q5_HOME_UNSTABLE: return "UNSTABLE";
	case Q5_HOME_RELEASE: return "NO RELEASE";
	case Q5_HOME_DISAGREE: return "REPEAT ERROR";
	case Q5_HOME_TIME: return "TICK TIME";
	default: return "HOME FAULT";
	}
}

#if OPENQ5_REVISION < 10
static int skew(const unsigned moved[3]) {
	unsigned low = moved[0], high = low;
	for (unsigned i = 1; i < 3; ++i) {
		if (moved[i] < low)
			low = moved[i];
		if (moved[i] > high)
			high = moved[i];
	}
	return high-low > SKEW;
}
#endif

static const char *pulse(Q5Reference *r, unsigned mask, unsigned *pulses) {
#if OPENQ5_REVISION >= 18
	unsigned interval = r->travel_us ? r->travel_us : r->home.delay_us;
	enum Q5FastGroup group = Q5_OTHER;
	if (interval == Q5_FAST_PERIOD_US) {
		if (r->home.phase == Q5_HOME_SEEK)
			group = Q5_FIRST_HOME;
		else if (r->grid.stage || r->center.phase != Q5_CENTER_IDLE)
			group = Q5_LEVELING;
	}
	while (!q5_bench_can_step()) {
		const char *error = q5_reference_poll(r);
		if (error)
			return error;
		unsigned waiting = q5_bench_elapsed(r->interval_start);
		if (waiting > interval+Q5_STEP_SLACK_US) {
#if OPENQ5_REVISION >= 20
			r->lag_us = waiting-interval;
#endif
			return "STEP TIME";
		}
	}
#endif
#if OPENQ5_REVISION >= 12
	// A switch can close while the planner calculates this group.
	// Undo only the reservations that have not reached the step pins.
	// Each pass removes at least one tower or leaves the loop.
	for (;;) {
		const char *error = q5_reference_poll(r);
		if (error)
			return error;
#if OPENQ5_REVISION >= 16
		if (r->grid.stage) {
			if (!r->grid.mask)
				return 0;
			if (mask != r->grid.mask)
				return "GRID MASK";
			break;
		}
#endif
#if OPENQ5_REVISION >= 15
		if (r->center.phase != Q5_CENTER_IDLE) {
			// A contact can arrive after the tick chose to step. Keep
			// the scheduled hold. No reservation or edge to undo here.
			if (!r->up && r->center.latched)
				return 0;
			break;
		}
#endif
		unsigned contact = r->up ? mask & r->contact : 0;
		if (!contact)
			break;
#if OPENQ5_REVISION >= 13
		unsigned pass = r->home.phase-Q5_HOME_SEEK;
#else
		unsigned pass = 0;
#endif
		for (unsigned i = 0; i < 3; ++i) {
			if (!(contact & (1u << i)))
				continue;
			if (!r->counts[pass][i])
				return "BLOCKED";
			r->home.moved[i] = r->counts[pass][i];
			// This poll is the first of three actual contact samples.
			r->home.age[i] = r->home.same[i] = 1;
		}
		mask &= ~contact;
		r->home.step = mask;
		if (!mask)
			return 0;
	}
#endif
	unsigned e = (mask & 1 ? BIT(3) : 0) | (mask & 2 ? BIT(0) : 0);
	unsigned b = mask & 4 ? BIT(5) : 0;
#if OPENQ5_REVISION < 12
	// Recheck after computing the step mask, before the first rising edge.
	const char *error = q5_reference_poll(r);
	if (error)
		return error;
	if (r->up && (mask & r->contact))
		return "NEW CONTACT";
#endif
	// Keep the port order and spacing independent of the selected axes.
	// Zero bits in BSRR leave the corresponding latch unchanged.
#if OPENQ5_REVISION >= 16
	// The planning and direction work is part of the deadline too.
#if OPENQ5_REVISION >= 18
	unsigned elapsed = q5_bench_elapsed(r->interval_start);
#if OPENQ5_REVISION >= 20
	if (elapsed >= interval)
		r->lag_us = elapsed-interval;
#endif
	if (!interval || elapsed < interval || elapsed-interval > Q5_STEP_SLACK_US) {
		if (r->grid.stage)
			return "GRID DEADLINE";
		if (r->center.phase != Q5_CENTER_IDLE)
			return "CENTER DEADLINE";
		return r->travel_us ? "PATH DEADLINE" : "HOME DEADLINE";
	}
#elif OPENQ5_REVISION >= 17
	if ((r->grid.stage || r->center.phase != Q5_CENTER_IDLE) &&
			((r->interval_start-REG32(0xe000e018)) & 0xffffff) > r->travel_us+1000)
		return r->grid.stage ? "GRID DEADLINE" : "CENTER DEADLINE";
#else
	if (r->grid.stage && ((r->interval_start-REG32(0xe000e018)) & 0xffffff) > Q5_GRID_PERIOD+1000)
		return "GRID DEADLINE";
#endif
#endif
	BSRR(GPIOE) = e;
	BSRR(GPIOB) = b;
#if OPENQ5_REVISION >= 18
	q5_bench_did_step(group);
#endif
	REFERENCE_DELAY_US(5);
	int high = q5_bench_pin(GPIOE, 3, !!(mask & 1)) && q5_bench_pin(GPIOE, 0, !!(mask & 2)) &&
		q5_bench_pin(GPIOB, 5, !!(mask & 4));
	BSRR(GPIOE) = e << 16;
	BSRR(GPIOB) = b << 16;
	REFERENCE_DELAY_US(5);
	++*pulses;
#if OPENQ5_REVISION >= 16
	if (r->grid.stage) {
		if (!high || !q5_bench_pins(1))
			return "GRID STEP";
		const char *error = q5_grid_sent(&r->grid);
		return error ? error : q5_reference_poll(r);
	}
#endif
#if OPENQ5_REVISION >= 15
	if (r->center.phase == Q5_CENTER_DOWN)
		++r->center.down;
	else if (r->center.phase == Q5_CENTER_UP)
		++r->center.up;
	else
#endif
		for (unsigned i = 0; i < 3; ++i)
			r->counts[r->home.phase-Q5_HOME_SEEK][i] += (mask >> i) & 1u;
	if (!high)
		return "STEP HIGH";
	if (!q5_bench_pins(1))
		return "STEP LOW";
	return q5_reference_poll(r);
}

#ifdef Q5_SINGLE_PASS
// The three towers now have a common reference. Count the same number
// of downward edges from each switch. Do not apply calibration offsets
// or start the second seek used by the normal calibrated home cycle.
static const char *park(Q5Reference *r, unsigned raw, unsigned *pulses) {
	Q5Home *h = &r->home;
	unsigned down = r->counts[Q5_HOME_BACK-Q5_HOME_SEEK][0];
	if (r->up || h->positive)
		return "DIRECTION";
	for (unsigned i = 0; i < 3; ++i) {
		unsigned bit = 1u << i;
		if (raw & bit) {
			if (h->stable & bit)
				return "RECONTACT";
			h->same[i] = 0;
		} else if (++h->same[i] >= 3) {
			h->stable |= bit;
		}
	}
	if (down >= 2*Q5_UNITS && h->stable != 7)
		return "NO RELEASE";
	if (down == Q5_PARK) {
		h->phase = Q5_HOME_DONE;
		h->delay_us = 0;
		return 0;
	}
	return pulse(r, 7, pulses);
}
#endif

#if OPENQ5_REVISION >= 15
// Require the previously completed center line and its actual pulse counts.
// The position cannot be supplied by a USB request or by the simulator.
static const char *begin_center(Q5Reference *r) {
	if (r->up || r->home.phase != Q5_HOME_DONE || r->home.fault)
		return "CENTER ORIGIN";
	for (unsigned i = 0; i < 3; ++i) {
		int32_t aligned = r->counts[Q5_HOME_ALIGN-Q5_HOME_SEEK][i];
		int32_t sent = r->counts[Q5_HOME_DONE-Q5_HOME_SEEK][i];
		int32_t contact = r->geometry->ceiling[i]+r->geometry->trim[i];
		if (sent != Q5_TRAVEL || contact-aligned-sent != r->path.last[i])
			return "CENTER STEPS";
	}
#if OPENQ5_REVISION >= 18
	if (r->grid.requested) {
		const char *error = q5_grid_start(&r->grid, &r->path.line.to, r->path.last);
		if (!error)
			r->travel_us = q5_grid_period(&r->grid);
		return error;
	}
	const char *error = q5_center_start(&r->center, &r->path.line.to);
	if (!error)
		r->travel_us = q5_probe_period(&r->center);
	return error;
#else
#if OPENQ5_REVISION >= 17
	r->travel_us = Q5_PROBE_FAST_US;
#else
	r->travel_us = PERIOD;
#endif
#if OPENQ5_REVISION >= 16
	if (r->grid.requested)
		return q5_grid_start(&r->grid, &r->path.line.to, r->path.last);
#endif
	return q5_center_start(&r->center, &r->path.line.to);
#endif
}

static const char *center_tick(Q5Reference *r, unsigned raw, unsigned elapsed_us, unsigned *pulses) {
#if OPENQ5_REVISION >= 17
	unsigned period = q5_probe_period(&r->center);
#if OPENQ5_REVISION >= 20
	if (period != r->travel_us || elapsed_us < period || elapsed_us-period > Q5_STEP_SLACK_US)
#else
	if (period != r->travel_us || elapsed_us < period || elapsed_us > period+1000)
#endif
#else
	if (elapsed_us < PERIOD || elapsed_us > PERIOD+1000)
#endif
		return "CENTER TIME";
	unsigned step;
	const char *error = q5_center_tick(&r->center, raw, &step);
	if (error)
		return error;
	if (r->center.phase == Q5_CENTER_DONE) {
		r->travel_us = 0;
		return q5_reference_poll(r);
	}
#if OPENQ5_REVISION >= 17
	unsigned up = r->center.phase == Q5_CENTER_UP;
	if (r->up != up) {
		if (step || !set_direction(r, up, 0))
			return "DIRECTION";
		r->travel_us = q5_probe_period(&r->center);
		return q5_reference_poll(r);
	}
#else
	if (r->center.phase == Q5_CENTER_UP && !r->up) {
		if (step || !set_direction(r, 1, 0))
			return "DIRECTION";
		return q5_reference_poll(r);
	}
	if (r->up != (r->center.phase == Q5_CENTER_UP))
		return "DIRECTION";
#endif
#if OPENQ5_REVISION >= 18
	error = step ? pulse(r, step, pulses) : 0;
	if (!error)
		r->travel_us = q5_probe_period(&r->center);
	return error;
#else
	return step ? pulse(r, step, pulses) : 0;
#endif
}
#endif

#if OPENQ5_REVISION >= 13
// The example after homing is one fixed vertical line. Keep all drives
// enabled. Each event must lower all three towers by exactly one step.
static const char *next_travel(Q5Reference *r) {
	unsigned sent = r->counts[Q5_HOME_DONE-Q5_HOME_SEEK][0];
	if (!r->dda.left) {
		Q5Segment segment;
		int next = q5_path_next(&r->path, &segment);
		if (!next) {
			r->travel_us = 0;
#if OPENQ5_REVISION >= 15
			if (r->center.requested
#if OPENQ5_REVISION >= 16
					|| r->grid.requested
#endif
				)
				return begin_center(r);
#endif
			return sent == Q5_TRAVEL ? 0 : "SHORT PATH";
		}
		if (next < 0 || !q5_dda_begin(&r->dda, &segment) || r->dda.direction ||
				sent+r->dda.count > Q5_TRAVEL)
			return "PATH PLAN";
	}
	unsigned mask;
	r->travel_us = q5_dda_next(&r->dda, &mask);
#if OPENQ5_REVISION >= 18
	if (mask != 7 || r->travel_us < Q5_FAST_PERIOD_US || r->travel_us > 2*PERIOD)
#else
	if (mask != 7 || r->travel_us < PERIOD || r->travel_us > 2*PERIOD)
#endif
		return "PATH PULSE";
	return 0;
}

static const char *begin_travel(Q5Reference *r) {
	Q5Line line;
	if (r->up || !q5_home_position(&r->home, &line.from))
		return "NO ORIGIN";
	// The second contact establishes the switch datum. Compare actual
	// alignment edges with the planner's starting tower coordinates.
	int32_t tower[3];
	if (!q5_delta_at(r->geometry, &line.from, tower))
		return "ORIGIN LIMIT";
	for (unsigned i = 0; i < 3; ++i) {
		int32_t aligned = r->counts[Q5_HOME_ALIGN-Q5_HOME_SEEK][i];
		if (r->geometry->ceiling[i]+r->geometry->trim[i]-aligned != tower[i])
			return "ORIGIN STEPS";
	}
	line.to = line.from;
	line.to.z -= Q5_TRAVEL;
#if OPENQ5_REVISION >= 18
	line.feed = Q5_FAST_FEED;
	line.acceleration = Q5_FAST_ACCEL;
#else
	line.feed = 150;
	line.acceleration = 300;
#endif
	if (!q5_path_begin(&r->path, r->geometry, 0, &line))
		return "PATH LIMIT";
	return next_travel(r);
}
#endif

#if OPENQ5_REVISION >= 18
static void schedule_home(Q5Reference *r) {
	Q5Home *h = &r->home;
	unsigned phase = h->phase;
	if (phase != Q5_HOME_SEEK && phase != Q5_HOME_BACK && phase != Q5_HOME_ALIGN)
		return;
	unsigned sent = 0, stopped = h->stable | r->contact;
	for (unsigned i = 0; i < 3; ++i) {
		unsigned count = r->counts[phase-Q5_HOME_SEEK][i];
		if (sent < count)
			sent = count;
		if (h->age[i])
			stopped |= 1u << i;
	}
	if (phase == Q5_HOME_SEEK) {
		h->delay_us = stopped == 7 ? PERIOD : q5_fast_step_period(sent, 0);
	} else {
		// Stop all three at the end of the common 2 mm. Apply each
		// remaining trim at the slow rate, so no tower stops mid-ramp.
		unsigned interval = q5_fast_step_period(sent, 2*Q5_UNITS);
		h->delay_us = interval ? interval : Q5_HOME_SLOW_US;
	}
}
#endif

const char *q5_reference_tick(Q5Reference *r, unsigned elapsed_us, unsigned *pulses) {
	Q5Home *h = &r->home;
	unsigned prior = h->phase, raw = inputs();
#if OPENQ5_REVISION >= 16
	if (r->grid.stage) {
		Q5GridCycle *g = &r->grid;
		const char *error = q5_grid_tick(g, raw, elapsed_us);
		if (error)
			return error;
		if (!g->mask) {
#if OPENQ5_REVISION >= 17
			r->travel_us = q5_grid_period(g);
#endif
			return q5_reference_poll(r);
		}
		if (!grid_set_direction(r))
			return "GRID DIRECTION";
		error = pulse(r, g->mask, pulses);
#if OPENQ5_REVISION >= 17
		r->travel_us = q5_grid_period(g);
#endif
		if (!error && g->stage == Q5_GRID_PARKED) {
			if (!q5_grid_complete(g))
				return "GRID COUNTS";
			r->travel_us = 0;
		}
		return error;
	}
#endif
#if OPENQ5_REVISION >= 15
	if (r->center.phase != Q5_CENTER_IDLE)
		return center_tick(r, raw, elapsed_us, pulses);
#endif
	if (raw & Q5_HOME_PROBE)
		return "PROBE";
#if OPENQ5_REVISION >= 13
	if (prior == Q5_HOME_DONE) {
		if (raw)
			return "RECONTACT";
#if OPENQ5_REVISION >= 20
		if (!r->travel_us || r->up || elapsed_us < r->travel_us || elapsed_us-r->travel_us > Q5_STEP_SLACK_US)
#else
		if (!r->travel_us || r->up || elapsed_us < r->travel_us || elapsed_us > r->travel_us+1000)
#endif
			return "PATH TIME";
		const char *error = pulse(r, 7, pulses);
		return error ? error : next_travel(r);
	}
#endif

#if OPENQ5_REVISION >= 18
	if (elapsed_us < h->delay_us || elapsed_us-h->delay_us > Q5_STEP_SLACK_US)
		return "TICK TIME";
#endif
	if (r->up && (h->stable & ~raw))
		return "LOST CONTACT";
	// A latched contact prevents motion. Only a fresh input may count
	// toward the three successive confirmations.
#if OPENQ5_REVISION >= 12
	if (r->up && (r->contact & ~raw)) {
		// If a switch bounces between ticks, keep that tower stopped.
		// Only three consecutive closed samples can qualify a contact.
		for (unsigned i = 0; i < 3; ++i)
			if ((r->contact & ~raw & (1u << i)) && !h->age[i])
				h->age[i] = 1;
	}
#else
	if (r->up && (r->contact & ~raw))
		return "UNSTABLE";
#endif
#ifdef Q5_SINGLE_PASS
	if (prior == Q5_HOME_BACK)
		return park(r, raw, pulses);
#endif
#if OPENQ5_REVISION == 10
	// Permit contact on the last allowed edge. Stop the whole group
	// before issuing an extra edge on any tower with no contact.
	if (h->phase == Q5_HOME_SEEK) {
		if (!(raw & 1) && h->moved[0] >= Q5_SEEK_X)
			return "X LIMIT";
		if (!(raw & 2) && h->moved[1] >= Q5_SEEK_Y)
			return "Y LIMIT";
		if (!(raw & 4) && h->moved[2] >= Q5_SEEK_Z)
			return "Z LIMIT";
	}
#endif
	r->contact = 0;
	if (q5_home_tick(h, raw, elapsed_us) == Q5_HOME_FAILED) {
#if OPENQ5_REVISION >= 15
		if (h->fault == Q5_HOME_UNSTABLE) {
			if (h->age[0] > Q5_HOME_SAMPLES)
				return "UNSTABLE X";
			if (h->age[1] > Q5_HOME_SAMPLES)
				return "UNSTABLE Y";
			if (h->age[2] > Q5_HOME_SAMPLES)
				return "UNSTABLE Z";
		}
#endif
		return fault(h->fault);
	}
	if (h->phase == Q5_HOME_DONE) {
		if (inputs())
			return "FINAL INPUT";
#if OPENQ5_REVISION >= 13
		return begin_travel(r);
#else
		return 0;
#endif
	}
	if (prior != h->phase) {
#ifdef Q5_SINGLE_PASS
		if (h->phase == Q5_HOME_BACK)
			h->delay_us = PERIOD;
		else if (h->phase != Q5_HOME_SEEK)
			return "PHASE";
#endif
		if (h->step)
			return "PHASE";
		if (r->up != h->positive && !set_direction(r, h->positive, 0))
			return "DIRECTION";
#if OPENQ5_REVISION >= 18
		schedule_home(r);
#endif
		return q5_reference_poll(r);
	}
	if (!h->step) {
#if OPENQ5_REVISION >= 18
		schedule_home(r);
#endif
		return 0;
	}
	if (h->phase < Q5_HOME_SEEK || h->phase > Q5_HOME_ALIGN || h->step > 7 || r->up != h->positive)
		return "STEP PLAN";
#if OPENQ5_REVISION < 10
	if (skew(h->moved))
		return "TOWER SPREAD";
#endif
#if OPENQ5_REVISION >= 18
	const char *error = pulse(r, h->step, pulses);
	if (!error)
		schedule_home(r);
	return error;
#else
	return pulse(r, h->step, pulses);
#endif
}

void q5_reference_report(const Q5Reference *r) {
	static const char *const phases[Q5_PHASES] = {
		"SEEK", "BACK", "REPEAT", "ALIGN",
#if OPENQ5_REVISION >= 13
		"TRAVEL",
#endif
	};
	for (unsigned i = 0; i < Q5_PHASES; ++i) {
		char text[56];
		char *p = number(append(append(text, phases[i]), " X:"), r->counts[i][0]);
		p = number(append(p, " Y:"), r->counts[i][1]);
		number(append(p, " Z:"), r->counts[i][2]);
		q5_line(text);
	}
#if OPENQ5_REVISION >= 15
	if (r->center.requested) {
		char text[60];
		char *p = number(append(text, "CENTER DOWN:"), r->center.down);
		p = number(append(p, " UP:"), r->center.up);
#if OPENQ5_REVISION >= 17
		p = number(append(p, " FIRST:"), r->center.first);
#endif
		number(append(p, " Z:"), r->center.z);
		q5_line(text);
	}
#endif
}
