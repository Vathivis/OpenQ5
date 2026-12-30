// Short approach on the F103. Never use a virtual switch or a saved
// position here. The drive is disabled after the test, so position is lost.
#include "reference.h"
#include "bench.h"

enum { APPROACH = 8*Q5_UNITS, SKEW = Q5_UNITS, PERIOD = 5000 };

int q5_reference_begin(Q5Reference *r, const Q5Delta *d, const Q5Machine *m) {
	if (m->home[2] != 30000 || !q5_home_begin(&r->home, d, m, APPROACH))
		return 0;
	for (unsigned i = 0; i < 3; ++i) {
		if (r->home.trim[i] > Q5_UNITS/2)
			return 0;
		for (unsigned j = 0; j < 4; ++j)
			r->counts[j][i] = 0;
	}
	r->contact = r->up = 0;
	r->home.fast_us = PERIOD;
	r->home.delay_us = 3*PERIOD;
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
	diag_delay_us(10);
	r->up = up;
	return direction(up);
}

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
	diag_delay_us(10);
	return q5_reference_poll(r);
}

// Latch first contact even between scheduled ticks. During an upward
// approach a tower cannot step again while that contact is debounced.
const char *q5_reference_poll(Q5Reference *r) {
	if (!direction(r->up))
		return "DIRECTION";
	if (!q5_bench_pins(1))
		return "ACTIVE PINS";
	if (!input_modes())
		return "INPUT MODE";
	unsigned now = inputs();
	if (now & Q5_HOME_PROBE)
		return "PROBE";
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

static const char *pulse(Q5Reference *r, unsigned mask, unsigned *pulses) {
	unsigned e = (mask & 1 ? BIT(3) : 0) | (mask & 2 ? BIT(0) : 0);
	unsigned b = mask & 4 ? BIT(5) : 0;
	// Recheck after computing the step mask, before the first rising edge.
	const char *error = q5_reference_poll(r);
	if (error)
		return error;
	if (r->up && (mask & r->contact))
		return "NEW CONTACT";
	// Keep the port order and spacing independent of the selected axes.
	// Zero bits in BSRR leave the corresponding latch unchanged.
	BSRR(GPIOE) = e;
	BSRR(GPIOB) = b;
	diag_delay_us(5);
	int high = q5_bench_pin(GPIOE, 3, !!(mask & 1)) && q5_bench_pin(GPIOE, 0, !!(mask & 2)) &&
		q5_bench_pin(GPIOB, 5, !!(mask & 4));
	BSRR(GPIOE) = e << 16;
	BSRR(GPIOB) = b << 16;
	diag_delay_us(5);
	++*pulses;
	for (unsigned i = 0; i < 3; ++i)
		r->counts[r->home.phase-Q5_HOME_SEEK][i] += (mask >> i) & 1u;
	if (!high)
		return "STEP HIGH";
	if (!q5_bench_pins(1))
		return "STEP LOW";
	return q5_reference_poll(r);
}

const char *q5_reference_tick(Q5Reference *r, unsigned elapsed_us, unsigned *pulses) {
	Q5Home *h = &r->home;
	unsigned prior = h->phase, raw = inputs();
	if (raw & Q5_HOME_PROBE)
		return "PROBE";
	if (r->up && (h->stable & ~raw))
		return "LOST CONTACT";
	// A latched contact prevents motion. Only a fresh input may count
	// toward the three successive confirmations.
	if (r->up && (r->contact & ~raw))
		return "UNSTABLE";
	r->contact = 0;
	if (q5_home_tick(h, raw, elapsed_us) == Q5_HOME_FAILED)
		return fault(h->fault);
	if (h->phase == Q5_HOME_DONE)
		return inputs() ? "FINAL INPUT" : 0;
	if (prior != h->phase) {
		if (h->step)
			return "PHASE";
		if (r->up != h->positive && !set_direction(r, h->positive, 0))
			return "DIRECTION";
		return q5_reference_poll(r);
	}
	if (!h->step)
		return 0;
	if (h->phase < Q5_HOME_SEEK || h->phase > Q5_HOME_ALIGN || h->step > 7 || r->up != h->positive)
		return "STEP PLAN";
	if (skew(h->moved))
		return "TOWER SPREAD";
	return pulse(r, h->step, pulses);
}

void q5_reference_report(const Q5Reference *r) {
	static const char *const phases[] = {"SEEK", "BACK", "REPEAT", "ALIGN"};
	for (unsigned i = 0; i < 4; ++i) {
		char text[56];
		char *p = number(append(append(text, phases[i]), " X:"), r->counts[i][0]);
		p = number(append(p, " Y:"), r->counts[i][1]);
		number(append(p, " Z:"), r->counts[i][2]);
		q5_line(text);
	}
}
