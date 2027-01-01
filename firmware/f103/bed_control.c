// Bed-only supervision shared by the stationary response check and the
// heated survey. The bench owns the pin and must shut down on any error.
#include "bed_control.h"
#include "bench_clock.h"

static const char *fail(Q5Bed *b, const char *error) {
	b->on = 0;
	b->stage = Q5_BED_FAULT;
	q5_heat_guard(&b->loop, b->ms, 1);
	return error;
}

const char *q5_bed_begin(Q5Bed *b, unsigned ticks, int tool, int bed, int check) {
	// Use the portable controller's on/off mode with 0.3 C hysteresis.
	// The tool channel is monitored, but never receives a positive target.
	static const Q5HeatGain gain[2] = {{0, 255, 0, 0, 0}, {0, 255, 0, 0, 0}};
	// This freestanding target has no C runtime memory helpers.
	for (unsigned i = 0; i < sizeof(*b); ++i)
		((volatile unsigned char *)b)[i] = 0;
	b->check = check;
	b->ticks = ticks;
	b->cold_tool = tool;
	b->cold_bed = bed;
	if (!q5_heat_init(&b->loop, gain, 0) || tool < 120 || tool > 320 ||
			bed < 120 || bed > (check ? 260 : 320))
		return fail(b, "BED START");
	b->stage = Q5_BED_WARM;
	return 0;
}

static const char *control(Q5Bed *b) {
	unsigned now = b->ms;
	int t = (b->tool_sum+b->windows/2)/b->windows;
	int v = (b->bed_sum+b->windows/2)/b->windows;
	b->windows = b->tool_sum = b->bed_sum = 0;
	if (!b->loop.samples) {
		if (t-b->cold_tool > 50 || b->cold_tool-t > 50 || v-b->cold_bed > 50 || b->cold_bed-v > 50)
			return fail(b, "BED BASELINE");
		b->cold_tool = t;
		b->cold_bed = v;
	} else if (t-b->tool > 40 || b->tool-t > 40 || v-b->bed > 40 || b->bed-v > 40) {
		return fail(b, "BED SENSOR CHANGE");
	}
	b->tool = t;
	b->bed = v;
	if (v > b->peak)
		b->peak = v;
	if (!q5_heat_sample(&b->loop, now, t, v, 0)) {
		switch (b->loop.fault) {
		case Q5_HEAT_OFF_RISE: return fail(b, "PASSIVE RISE");
		case Q5_HEAT_SLOW: return fail(b, "BED SLOW");
		case Q5_HEAT_LOST: return fail(b, "BED LOST");
		default: return fail(b, "BED REGULATOR");
		}
	}
	// Three qualified samples precede the first request. The next fresh
	// pair is required before the controller can return any positive duty.
	if (b->loop.samples == 3 && !b->loop.target[1] && now < 1000 &&
			!q5_heat_set(&b->loop, 1, b->check ? 300 : Q5_BED_TARGET, now))
		return fail(b, "BED TARGET");
	if (b->loop.target[0] || b->loop.duty[0])
		return fail(b, "TOOL DUTY");
	if (now <= 20000 && t-b->cold_tool >= 30)
		return fail(b, "TOOL RESPONSE");
	if (now >= 20000 && !b->start && v < b->cold_bed+20)
		return fail(b, "BED RESPONSE");
	if (b->check) {
		if (now >= 10000 && !q5_heat_set(&b->loop, 1, 0, now))
			return fail(b, "BED OFF");
		if (now >= 20000) {
			if (!b->fired || b->fired > 10000 || v < b->cold_bed+20)
				return fail(b, "BED RESPONSE");
			b->stage = Q5_BED_COMPLETE;
		}
	} else if (b->stage == Q5_BED_WARM) {
		if (now >= Q5_BED_WARM_LIMIT)
			return fail(b, "BED WARM TIME");
		if (v < Q5_BED_TARGET-20 || v > Q5_BED_TARGET+20)
			b->stable = 0;
		else if (!b->stable && q5_heat_ready(&b->loop, 1, now)) {
			b->stable = now;
			b->continuous = 0;
		}
		if (b->stable && now-b->stable >= Q5_BED_SOAK_MS && q5_heat_ready(&b->loop, 1, now)) {
			b->start = now;
			b->low = b->high = v;
			b->stage = Q5_BED_RUN;
		}
	}
	if (b->stage == Q5_BED_RUN) {
		if (v < Q5_BED_TARGET-20 || v > Q5_BED_TARGET+20)
			return fail(b, "BED BAND");
		if (v < b->low)
			b->low = v;
		if (v > b->high)
			b->high = v;
		b->sum += v;
		++b->count;
	}
	b->on = b->loop.duty[1] != 0;
	return 0;
}

const char *q5_bed_update(Q5Bed *b, unsigned ticks, int tool, int bed) {
	if (b->stage != Q5_BED_WARM && b->stage != Q5_BED_RUN)
		return fail(b, "BED STATE");
	// SysTick counts down at 9 MHz. Keep the fractional ms across the
	// short intervals and across wraps, also while running the route.
	unsigned elapsed = b->fraction+((b->ticks-ticks) & Q5_COUNTER_MASK);
	unsigned step = elapsed/(1000*Q5_FAST_TICKS);
	b->fraction = elapsed%(1000*Q5_FAST_TICKS);
	b->ticks = ticks;
	b->ms += step;
	if (b->on) {
		b->fired += step;
		b->continuous += step;
	} else {
		b->continuous = 0;
	}
	if (b->stable && b->continuous >= 30000)
		return fail(b, "BED ON TIME");
	if (!q5_heat_guard(&b->loop, b->ms, 0))
		return fail(b, "BED CLOCK");
	if (tool < 50 || tool >= 420 || bed < 50 || bed >= (b->check ? 350 : 700))
		return fail(b, "BED LIMIT");
	// Each input is already a fresh 16-pair DMA mean. Supervise these
	// windows immediately, then regulate on their combined 100 ms mean.
	b->tool_sum += tool;
	b->bed_sum += bed;
	++b->windows;
	unsigned gap = b->ms-b->loop.at;
	if (gap < 100)
		return 0;
	if (gap > b->gap)
		b->gap = gap;
	return control(b);
}
