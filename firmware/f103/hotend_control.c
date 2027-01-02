// The controller requests PC3 or PB1. Only the bench can drive the pins.
#include "hotend_control.h"
#include "bench_clock.h"

enum { LOW = 600, HIGH = 2150, HOLD_MS = 30000, COOL_MS = 20000 };

static int fail(Q5Hotend *h, const char *why) {
	h->on = h->fan = 0;
	h->stage = Q5_NOZ_FAULT;
	h->error = why;
	q5_heat_guard(&h->loop, h->ms, 1);
	return 0;
}

void q5_hotend_start(Q5Hotend *h, unsigned fan, unsigned counter) {
	// Q5 tool PID coefficients. Limit power separately for each approach.
	static const Q5HeatGain gain[2] = {{1, 128, 24000, 880, 80000}, {0, 255, 0, 0, 0}};
	for (unsigned i = 0; i < sizeof(*h); ++i)
		((volatile unsigned char *)h)[i] = 0;
	h->ticks = counter;
#if OPENQ5_REVISION >= 28
	h->stage = fan ? Q5_NOZ_FAN : Q5_NOZ_HIGH;
#else
	h->stage = fan ? Q5_NOZ_FAN : Q5_NOZ_LOW;
#endif
	if (!q5_heat_init(&h->loop, gain, 0))
		fail(h, "NOZ PROFILE");
#if OPENQ5_REVISION >= 28
	if (!fan)
		h->loop.loop[0].gain.maximum = 192;
#endif
}

// At each target, start the settling interval only after three readings
// within 1 C. Do not count the first crossing as the start of the hold.
static int settled(Q5Hotend *h, int target) {
	if (h->tool < target-50 || h->tool > target+50)
		h->stable = 0;
	if (!q5_heat_ready(&h->loop, 0, h->ms)) {
#if OPENQ5_REVISION >= 28
		h->stable = 0;
#elif OPENQ5_REVISION >= 27
		// FEED needs five continuous seconds in the same band as the
		// pulses. A brief return through the band cannot start E0.
		if (h->feeding && target == HIGH)
			h->stable = 0;
#endif
		return 0;
	}
	if (!h->stable)
		h->stable = h->ms;
#if OPENQ5_REVISION >= 29
	// On the Q5 the first 5 s plateau was followed by a 2 C dip.
	// Wait through that dip before a roughly 16 s continuous feed.
	if (h->feeding == 10)
		return h->ms-h->stable >= 12000;
#endif
	return h->ms-h->stable >= 5000;
}

#if OPENQ5_REVISION >= 28
static int direct_target(Q5Hotend *h) {
	enum { WARM = HIGH-50, PRELOAD = WARM-50, HOLD_DUTY = 90 };
	int t = h->tool;
	if (t < h->start_min)
		h->start_min = t;
	if (!h->loop.target[0]) {
		// Near the target, a stuck reading could pass the feed test
		// without a response. Check for 2 C of passive cooling first.
		if (h->loop.samples < 3)
			return 1;
		if (t > HIGH || (h->base > WARM && h->peak-t < 20)) {
			// While still above target, require a cumulative 2 C
			// drop per full 20 s. Do not apply heat during this wait.
			int required = (h->ms/COOL_MS)*20;
			return h->peak-t >= required || fail(h, "NOZ COOLING");
		}
		if (!q5_heat_set(&h->loop, 0, HIGH, h->ms))
			return fail(h, "NOZ TARGET");
		// A short approach from 205..210 C cannot build the usual
		// integral. Blend in the observed Q5 holding duty. This seeds
		// the regulator once and never drives the pin directly.
		if (t > PRELOAD) {
			int span = WARM-PRELOAD;
			int delta = t > WARM ? span : t-PRELOAD;
			h->loop.loop[0].integral = HOLD_DUTY*100000*delta/span;
		}
	}
	// A recently switched-off nozzle can keep cooling for several
	// seconds. Check sensor movement at 10 s. The regulator still
	// requires a rise from its original reading within 20 s.
	int response = h->base <= 320 ? t-h->base : h->peak-h->start_min;
	if (h->base <= WARM && h->ms >= 10000 && response < 20)
		return fail(h, "NOZ RESPONSE");
	return 1;
}
#endif

static int control(Q5Hotend *h) {
	unsigned now = h->ms;
	int t = (h->tool_sum+h->windows/2)/h->windows;
	int b = (h->bed_sum+h->windows/2)/h->windows;
	h->windows = h->tool_sum = h->bed_sum = 0;
	if (!h->loop.samples) {
#if OPENQ5_REVISION >= 28
		if (h->stage != Q5_NOZ_FAN ? !q5_nozzle_inputs(t, b) :
				(t < 120 || t > 320 || b < 120 || b > 320))
#else
		if (t < 120 || t > 320 || b < 120 || b > 320)
#endif
			return fail(h, "NOZ BASELINE");
		h->base = t;
		h->cold_bed = b;
#if OPENQ5_REVISION >= 28
		h->start_min = t;
#endif
	} else if (t-h->tool > 40 || h->tool-t > 40 || b-h->bed > 40 || h->bed-b > 40) {
		return fail(h, "NOZ SENSOR CHANGE");
	}
	h->tool = t;
	h->bed = b;
	if (t > h->peak)
		h->peak = t;
	if (!q5_heat_sample(&h->loop, now, t, b, 0)) {
		switch (h->loop.fault) {
		case Q5_HEAT_OFF_RISE: return fail(h, "PASSIVE RISE");
		case Q5_HEAT_SLOW: return fail(h, "NOZ SLOW");
		case Q5_HEAT_LOST: return fail(h, "NOZ LOST");
		default: return fail(h, "NOZ REGULATOR");
		}
	}
	if (h->loop.target[1] || h->loop.duty[1] || (now <= 20000 && b-h->cold_bed >= 30))
		return fail(h, "BED RESPONSE");
	if (h->stage == Q5_NOZ_FAN) {
		if (h->loop.target[0] || h->loop.duty[0] || t-h->base >= 30)
			return fail(h, "FAN HEAT");
		if (now >= 8000) {
			h->fan = 0;
			h->stage = Q5_NOZ_DONE;
		}
		return 1;
	}
#if OPENQ5_REVISION >= 28
	if (h->stage == Q5_NOZ_HIGH && !direct_target(h))
		return 0;
	// Starting on the edge of the ready band can interrupt the feed
	// during the first temperature dip.
	if (h->stage == Q5_NOZ_HIGH && settled(h, HIGH) &&
			(!h->feeding || (t >= HIGH-5 && t <= HIGH+5))) {
#else
	if (h->stage == Q5_NOZ_LOW) {
		if (h->loop.samples == 3 && !h->loop.target[0] && !q5_heat_set(&h->loop, 0, LOW, now))
			return fail(h, "NOZ TARGET");
		if (now >= 10000 && t-h->base < 20)
			return fail(h, "NOZ RESPONSE");
		if (now >= 90000)
			return fail(h, "NOZ LOW TIME");
		if (settled(h, LOW)) {
			if (!h->fired || !q5_heat_set(&h->loop, 0, HIGH, now))
				return fail(h, "NOZ TARGET");
			h->loop.loop[0].gain.maximum = 192;
			h->stable = 0;
			h->stage = Q5_NOZ_HIGH;
		}
	} else if (h->stage == Q5_NOZ_HIGH && settled(h, HIGH)) {
#endif
		h->stage = Q5_NOZ_HOLD;
		h->hold = now;
		h->low = h->high = t;
	}
	if (h->stage == Q5_NOZ_HOLD) {
		if (t < HIGH-50 || t > HIGH+50)
			return fail(h, "NOZ BAND");
		if (t < h->low)
			h->low = t;
		if (t > h->high)
			h->high = t;
		h->sum += t;
		++h->count;
		if (now-h->hold >= HOLD_MS) {
			if (!q5_heat_set(&h->loop, 0, 0, now))
				return fail(h, "NOZ OFF");
			h->stage = Q5_NOZ_COOL;
			h->off = now;
			h->at_off = t;
		}
	}
	if (h->stage == Q5_NOZ_COOL && now-h->off >= COOL_MS) {
		if (t > HIGH-50 || h->at_off-t < 50)
			return fail(h, "NOZ COOLING");
		h->stage = Q5_NOZ_DONE;
	}
	return 1;
}

int q5_hotend_tick(Q5Hotend *h, unsigned counter, unsigned fresh, int tool, int bed) {
	if (h->stage < Q5_NOZ_FAN || h->stage > Q5_NOZ_COOL)
		return fail(h, "NOZ STATE");
	unsigned elapsed = h->fraction+((h->ticks-counter) & Q5_COUNTER_MASK);
	unsigned step = elapsed/(1000*Q5_FAST_TICKS);
	h->fraction = elapsed%(1000*Q5_FAST_TICKS);
	h->ticks = counter;
	h->ms += step;
	if (h->on)
		h->fired += step;
	if (h->fan)
		h->blown += step;
	if (!fresh || !q5_heat_guard(&h->loop, h->ms, 0))
		return fail(h, "NOZ CLOCK");
	if (h->ms > 300000)
		return fail(h, "NOZ TIME");
#if OPENQ5_REVISION >= 28
	if (!q5_nozzle_inputs(tool, bed) || (h->stage == Q5_NOZ_FAN && (tool >= 400 || bed >= 400)))
#else
	int limit = h->stage == Q5_NOZ_FAN ? 400 : h->stage == Q5_NOZ_LOW ? 700 : 2250;
	if (tool < 50 || tool >= limit || bed < 50 || bed >= 400)
#endif
		return fail(h, "NOZ LIMIT");
	h->tool_sum += tool;
	h->bed_sum += bed;
	++h->windows;
	unsigned gap = h->ms-h->loop.at;
	if (gap >= 100) {
		if (gap > h->gap)
			h->gap = gap;
		if (!control(h))
			return 0;
	}
	// The driver gets at most one pulse in each 100 ms control period.
	// Round down to whole 4 ms windows and never extend a late period.
	unsigned duty = h->loop.duty[0];
	unsigned cap = h->stage == Q5_NOZ_LOW ? 128 :
		(h->stage == Q5_NOZ_HIGH || h->stage == Q5_NOZ_HOLD) ? 192 : 0;
	if (duty > cap || h->loop.duty[1])
		return fail(h, "NOZ DUTY");
	h->fan = h->stage == Q5_NOZ_FAN;
	// An acquisition can end a fraction of a ms earlier than the last.
	// Limit by both window count and elapsed time so a shorter DMA
	// transfer cannot add a pulse window at the cutoff.
	unsigned width = duty*25/255;
	h->on = h->windows < width && h->ms-h->loop.at < 4*width;
	return h->stage == Q5_NOZ_DONE ? 2 : 1;
}
