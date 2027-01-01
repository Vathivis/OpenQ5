// Portable controller for the two Q5 temperature channels. Compare with
// src/f103/thermal_control.c. This module has no physical output driver.
#include "temperature.h"

enum { OFF, RISING, HOLDING, COOLING };
enum { TOOL, BED, BOTH, SAMPLE_MS = 100, MAX_MS = 125, LOCK_SAMPLES = 3 };

// General model limits. The supervised bed bench sets tighter limits.
static const int cutoff[] = {2500, 1100};
static const int set_limit[] = {2400, 1000};
static const unsigned rise_ms[] = {20000, 60000};

static int shutdown(Q5Thermal *t, enum Q5HeatFault reason, unsigned channel) {
	t->duty[TOOL] = t->duty[BED] = 0;
	t->target[TOOL] = t->target[BED] = 0;
	if (!t->fault) {
		t->fault = reason;
		t->which = channel;
	}
	return 0;
}

static void stage(Q5Regulator *r, unsigned state, int value, unsigned now) {
	r->stage = state;
	r->started = now;
	r->base = value;
	r->stable = r->away = 0;
}

static void reset(Q5Regulator *r, int value) {
	r->integral = 0;
	r->cursor = 0;
	for (unsigned j = 0; j < 3; ++j)
		r->history[j] = value;
}

int q5_heat_init(Q5Thermal *t, const Q5HeatGain gain[2], unsigned now) {
	t->fault = t->samples = 0;
	t->at = now;
	t->which = BOTH;
	for (unsigned i = 0; i < 2; ++i) {
		Q5Regulator *r = &t->loop[i];
		const Q5HeatGain *g = &gain[i];
		if (g->mode > 1 || !g->maximum || g->maximum > 255 ||
				g->kp < 0 || g->kp > 500000 || (g->mode && !g->kp) ||
				g->ki < 0 || g->ki > 100000 || g->kd < 0 || g->kd > 600000)
			return shutdown(t, Q5_HEAT_PROFILE, i);
		r->gain = *g;
#if OPENQ5_REVISION >= 14
		r->observed_target = 0;
		r->requested_at = now;
#endif
		t->temperature[i] = t->target[i] = t->duty[i] = 0;
		stage(r, OFF, 0, now);
		reset(r, 0);
	}
	return 1;
}

int q5_heat_guard(Q5Thermal *t, unsigned now, unsigned stop) {
	if (stop || t->fault)
		return shutdown(t, Q5_HEAT_STOP, BOTH);
	if (now-t->at > MAX_MS)
		return shutdown(t, Q5_HEAT_CLOCK, BOTH);
	return 1;
}

int q5_heat_set(Q5Thermal *t, unsigned i, int target, unsigned now) {
	if (!q5_heat_guard(t, now, 0))
		return 0;
	if (i >= BOTH || (target && (target < 300 || target > set_limit[i] || t->samples < LOCK_SAMPLES)))
		return shutdown(t, Q5_HEAT_LIMIT, i);
	if (t->target[i] == target)
		return 1;
	Q5Regulator *r = &t->loop[i];
	int value = t->temperature[i];
	t->target[i] = target;
	t->duty[i] = 0;
	reset(r, value);
#if OPENQ5_REVISION >= 14
	// A command changes the request immediately. Only an observed
	// temperature pair can end an existing supervision interval.
	r->stable = 0;
	r->requested_at = now;
#else
	if (!target)
		stage(r, OFF, value, now);
	else if (value > target+10)
		stage(r, COOLING, value, now);
	else if (value >= target-10)
		stage(r, HOLDING, value, now);
	else if (r->stage != RISING)
		stage(r, RISING, value, now);
	// A repeated or increased target must not extend an existing rise test.
#endif
	return 1;
}

#if OPENQ5_REVISION >= 14
static void apply_request(Q5Regulator *r, int previous, int value, int target) {
	if (target == r->observed_target)
		return;
	if (r->stage == HOLDING) {
		// Raising the target during an overshoot is not a request
		// to cool. Keep the active high and loss checks in force.
		// A previous reading inside the new band is not a recovery
		// if the next pair is still more than 5 C high.
		int still_high = r->away && previous > r->observed_target+50 && value > target+50;
		if (target >= r->observed_target && (previous > target+10 || still_high)) {
			r->observed_target = target;
			return;
		}
		// Preserve the old loss deadline while both targets are
		// missed, or until a new in-band target actually settles.
		int error = target-value;
		if (r->away && r->observed_target-value > 50 &&
				(error > 50 || (error >= -10 && error <= 10)))
			return;
	}
	r->observed_target = target;
	if (!target || previous > target+10) {
		// OFF and COOLING share the low point until heating resumes.
		int low = previous;
		if ((r->stage == OFF || r->stage == COOLING) && r->base < low)
			low = r->base;
		stage(r, target ? COOLING : OFF, low, r->requested_at);
	} else if (previous >= target-10) {
		stage(r, HOLDING, previous, r->requested_at);
	} else if (r->stage != RISING) {
		stage(r, RISING, previous, r->requested_at);
	}
}
#endif

static enum Q5HeatFault monitor(Q5Regulator *r, unsigned i, int value, int target, unsigned now) {
	int error = target-value;
	if (r->stage == OFF || r->stage == COOLING) {
		if (value < r->base)
			r->base = value;
		if (value-r->base >= 100)
			return Q5_HEAT_OFF_RISE;
		if (!target || error < -10)
			return Q5_HEAT_OK;
		stage(r, error > 10 ? RISING : HOLDING, value, now);
	}
	if (error <= -100)
		return Q5_HEAT_HIGH;
	if (r->stage == RISING) {
		if (error <= 10)
			stage(r, HOLDING, value, now);
		else if (value-r->base >= 20)
			stage(r, RISING, value, now);
		else if (now-r->started >= rise_ms[i])
			return Q5_HEAT_SLOW;
	}
	if (r->stage == HOLDING) {
		if (error >= -10 && error <= 10) {
			if (r->stable < LOCK_SAMPLES)
				++r->stable;
		} else {
			r->stable = 0;
		}
#if OPENQ5_REVISION >= 14
		if (r->stable && r->observed_target != target) {
			if (r->stable < LOCK_SAMPLES)
				return Q5_HEAT_OK;
			r->observed_target = target;
		}
#endif
		if (error > 50 || error < -50) {
			if (!r->away)
				r->started = now;
			r->away = 1;
			if (now-r->started >= 5000)
				return Q5_HEAT_LOST;
		} else {
			r->away = 0;
		}
	}
	return Q5_HEAT_OK;
}

// The recovered PID uses a 100 ms integral and a three-sample derivative.
// Store the integral as 100000ths of one unit of duty. Use the actual
// power cap and do not accumulate a positive error while saturated.
static unsigned regulate(Q5Regulator *r, int value, int target, unsigned old) {
	int change = r->history[r->cursor]-value;
	r->history[r->cursor] = value;
	r->cursor = (r->cursor+1)%3;
	if (r->stage == OFF || r->stage == COOLING)
		return 0;
	int error = target-value, cap = r->gain.maximum;
	if (!r->gain.mode)
		return error > 3 ? (unsigned)cap : error < -3 ? 0 : old;
	if (error > 200)
		return cap;
	if (error < -50)
		return 0;
	int sum = r->integral + r->gain.ki*error;
	if (sum < 0)
		sum = 0;
	if (sum > cap*100000)
		sum = cap*100000;
	int result = r->gain.kp*error/10000 + sum/100000 + r->gain.kd*change/3000;
	if (result < cap || error <= 0)
		r->integral = sum;
	return result < 0 ? 0 : result > cap ? cap : result;
}

int q5_heat_sample(Q5Thermal *t, unsigned now, int tool, int bed, unsigned bad) {
	if (!q5_heat_guard(t, now, 0))
		return 0;
	if (t->samples && now-t->at < SAMPLE_MS-25)
		return shutdown(t, Q5_HEAT_CLOCK, BOTH);
	if (bad)
		return shutdown(t, Q5_HEAT_INPUT, bad == 1 ? TOOL : bad == 2 ? BED : BOTH);
	int pair[] = {tool, bed};
	for (unsigned i = 0; i < 2; ++i) {
		int value = pair[i];
		if (value < 50 || value >= cutoff[i])
			return shutdown(t, Q5_HEAT_LIMIT, i);
		Q5Regulator *r = &t->loop[i];
		if (!t->samples) {
			stage(r, OFF, value, now);
			reset(r, value);
		}
#if OPENQ5_REVISION >= 14
		// The reading still belongs to the interval before the new
		// request. Check passive rise before allowing active duty.
		if ((r->stage == OFF || r->stage == COOLING) && value-r->base >= 100)
			return shutdown(t, Q5_HEAT_OFF_RISE, i);
		apply_request(r, t->temperature[i], value, t->target[i]);
#endif
		enum Q5HeatFault reason = monitor(r, i, value, t->target[i], now);
		if (reason)
			return shutdown(t, reason, i);
	}
	for (unsigned i = 0; i < 2; ++i) {
		t->temperature[i] = pair[i];
		t->duty[i] = regulate(&t->loop[i], pair[i], t->target[i], t->duty[i]);
	}
	t->at = now;
	if (t->samples < LOCK_SAMPLES)
		++t->samples;
	return 1;
}

int q5_heat_ready(const Q5Thermal *t, unsigned i, unsigned now) {
	return i < BOTH && !t->fault && now-t->at <= MAX_MS && t->samples >= LOCK_SAMPLES &&
		t->target[i] && t->loop[i].stage == HOLDING && t->loop[i].stable == LOCK_SAMPLES;
}

int q5_extrusion_ready(const Q5Thermal *t, unsigned now) {
	return q5_heat_ready(t, TOOL, now) && t->target[TOOL] >= Q5_FEED_MIN &&
		t->temperature[TOOL] >= Q5_FEED_MIN;
}
