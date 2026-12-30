// The same interpreter that consumes FAT32 files also handles the two
// built-in examples. All three sources use simulated feedback only.
#include "preview.h"

static const char demo[] =
	"G21\nG90\nM83\nT0\nG28 X Y Z\nG92 E0\nM140 S60\nM104 T0 S200\n"
	"M190 S60\nM109 S200\nG1 Z5 F1800\nG4 P300\nM106 P0 S128\n"
	"M117 Offline sample\nG1 X5 Y2 E.3 F900\nM25\nG1 X0 Y0 E.7 F1200\n"
	"G1 E-.25 F600\nM400\nM107\nG4 S.2\nM104 S0\nM140 S0\nM84";
static const char grid_scan[] = "G28\nG33\n";

static unsigned now(const Q5Preview *v) {
	return v->total_ms+v->sub_us/1000;
}

#ifdef OPENQ5_BUFFERED
static void discard(Q5Preview *v, enum Q5PulseFault cause) {
	if (v->queue.exec) {
		q5_pulses_fail(&v->queue, cause);
		q5_clock_abort(&v->clock, cause);
		q5_pulses_end(&v->queue, now(v), cause == Q5_PULSE_STOP ? Q5_HOME_CANCEL : 0);
	}
	v->pending_us = 0;
}
#endif

static void reject(Q5Preview *v) {
#ifdef OPENQ5_BUFFERED
	discard(v, v->exec.fault == Q5_RUN_TEMPERATURE ? Q5_PULSE_COLD : Q5_PULSE_FAILED);
#endif
	q5_exec_stop(&v->exec, Q5_RUN_SOURCE, v->cursor);
	v->state = Q5_REJECTED;
}

void q5_preview_cancel(Q5Preview *v) {
	if (v->state == Q5_RUNNING || v->state == Q5_HELD) {
#ifdef OPENQ5_BUFFERED
		discard(v, Q5_PULSE_STOP);
#endif
		q5_exec_stop(&v->exec, Q5_RUN_CANCEL, 0);
		v->state = Q5_CANCELLED;
	}
}

void q5_preview_pause(Q5Preview *v) {
	// Freeze simulation time. A file M25 has its own interpreter pause.
	if (v->state == Q5_RUNNING)
		v->state = Q5_HELD;
}

int q5_preview_continue(Q5Preview *v) {
	if (v->state != Q5_HELD)
		return 0;
	if (v->exec.mode == Q5_RUN_PAUSED && !q5_exec_resume(&v->exec, now(v))) {
		reject(v);
		return 0;
	}
	v->state = Q5_RUNNING;
	return 1;
}

// Fixed numerical model, independent of the two physical sensors.
// Units are 0.001 C. Each channel has thermal mass, loss and lag.
// Keep the remainders between samples for low powers and small changes.
static int portion(int *rest, int amount, int divisor) {
	int sum = *rest+amount;
	*rest = sum%divisor;
	return sum/divisor;
}

static int sample(Q5Preview *v) {
	for (unsigned i = 0; i < 2; ++i) {
		int duty = v->exec.heat.duty[i];
		int gain = portion(&v->power[i], duty*(i ? 65 : 320), 255);
		int loss = portion(&v->loss[i], (v->mass[i]-20000)*(i ? 35 : 80), 100000);
		v->mass[i] += gain-loss;
		v->sensor[i] += portion(&v->lag[i], v->mass[i]-v->sensor[i], i ? 25 : 11);
	}
	return q5_exec_sample(&v->exec, v->total_ms, (v->sensor[0]+50)/100, (v->sensor[1]+50)/100, 0);
}

int q5_preview_begin(Q5Preview *v, const Q5Machine *m, enum Q5PreviewSource source,
		unsigned grid, unsigned rim, Q5Stream *file) {
	static const Q5HeatGain simulated[2] = {{1, 255, 14529, 557, 94802}, {0, 255, 196000, 33020, 290000}};
#if OPENQ5_REVISION >= 9
	return q5_preview_with_heat(v, m, source, grid, rim, file, simulated);
}

int q5_preview_with_heat(Q5Preview *v, const Q5Machine *m, enum Q5PreviewSource source,
		unsigned grid, unsigned rim, Q5Stream *file, const Q5HeatGain simulated[2]) {
#endif
	unsigned char *bytes = (unsigned char *)v;
	for (unsigned i = 0; i < sizeof(*v); ++i)
		bytes[i] = 0;
	v->state = Q5_REJECTED;
	v->source = source;
	v->grid = grid;
	v->rim = rim;
	v->file = file;
#if OPENQ5_REVISION >= 9
	if (!simulated)
		return 0;
#endif
	Q5Node test;
	Q5Executor *x = &v->exec;
	Q5Delta d;
	if (!q5_delta_setup(&d, m) || !q5_exec_init(x, m, simulated, 0, d.height+2*Q5_UNITS, 0))
		return 0;
	if ((source != Q5_GRID && source != Q5_DEMO && source != Q5_FILE) ||
			(source == Q5_FILE && !file) ||
			(source == Q5_GRID && !q5_grid_point(grid, rim, 0, &test))) {
		reject(v);
		return 0;
	}
	for (unsigned i = 0; i < 3; ++i)
		v->tower[i] = d.ceiling[i]-300;
	v->mass[0] = v->sensor[0] = 21000;
	v->mass[1] = v->sensor[1] = 20000;
	for (unsigned i = 0; i < 3; ++i) {
		v->total_ms = 100*i;
		if (!sample(v)) {
			reject(v);
			return 0;
		}
	}
#if OPENQ5_REVISION >= 9
	x->model_lift = source == Q5_FILE;
#endif
	v->state = Q5_RUNNING;
	return 1;
}

static unsigned switches(const Q5Preview *v) {
	const Q5Executor *x = &v->exec;
	unsigned inputs = 0;
	for (unsigned i = 0; i < 3; ++i)
		if (v->tower[i] >= x->delta.ceiling[i]+x->delta.trim[i])
			inputs |= 1u << i;
	if (x->mode == Q5_RUN_LEVEL &&
			(x->level.phase == Q5_LEVEL_DOWN || x->level.phase == Q5_LEVEL_UP)) {
		// Inclined virtual plate. Do not copy these values to the real map.
		const Q5Point *p = &x->level.position;
		if (p->z <= x->level.nominal+(p->x-p->y)/800)
			inputs |= 8;
	}
	return inputs;
}

static int read_source(Q5Preview *v) {
	Q5Executor *x = &v->exec;
	if (v->source == Q5_FILE) {
		enum Q5FileMode status = q5_stream_pump(v->file, x, now(v));
		v->cursor = v->file->consumed;
		return status != Q5_STREAM_ERROR;
	}
	const char *program = v->source == Q5_GRID ? grid_scan : demo;
	if (v->source == Q5_GRID && v->cursor == 4 &&
			!q5_exec_attach(x, &v->map, v->grid, v->rim, now(v)))
		return 0;
	for (;;) {
		unsigned char c = program[v->cursor];
		if (c)
			++v->cursor;
		if (!q5_exec_byte(x, now(v), c ? c : -1))
			return 0;
		if (!c || c == '\n')
			return 1;
	}
}

#ifdef OPENQ5_BUFFERED
// Use the same queue and compare scheduler as TIM2. Only the time base
// and the feedback are simulated. No timer or motor pin is configured.
static unsigned micros(const Q5Preview *v) {
	return (v->total_ms*1000u+v->sub_us) & Q5_CLOCK_MASK;
}

static int schedule(Q5Preview *v) {
	Q5PulseQueue *q = &v->queue;
	Q5PulseClock *c = &v->clock;
	unsigned at = micros(v);
	int first = !q->exec;
	if (first && !q5_pulses_begin(q, &v->exec))
		return q5_exec_stop(&v->exec, Q5_RUN_TIMING, Q5_PULSE_BAD_PLAN);
	// Bound the foreground work even when every event needs a new chord.
	if (!q->sealed && q5_pulses_count(q) <= 16) {
		if (!q5_pulses_fill(q, 16, now(v)))
			return 0;
		++v->fills;
	}
	if (first) {
		if (!q5_clock_begin(c, q, at))
			return 0;
		++v->moves;
	}
	v->pending_us = (c->due-at) & Q5_CLOCK_MASK;
	if (c->mode != Q5_CLOCK_WAIT || !v->pending_us || v->pending_us > Q5_CLOCK_SLICE)
		return q5_clock_abort(c, Q5_PULSE_LATE);
	return 1;
}

static int acknowledge(Q5Preview *v) {
	unsigned inputs = switches(v);
	enum Q5ClockMode mode = q5_clock_ack(&v->clock, micros(v), v->exec.step, inputs);
	if (mode == Q5_CLOCK_WAIT)
		return 1;
	if (mode != Q5_CLOCK_DONE)
		return 0;
	return q5_pulses_end(&v->queue, now(v), inputs);
}
#endif

static int advance(Q5Preview *v) {
	Q5Executor *x = &v->exec;
#ifdef OPENQ5_BUFFERED
	int buffered = v->source == Q5_FILE && x->mode == Q5_RUN_FEED;
	if (buffered) {
		x->step = x->positive = 0;
		if (!v->pending_us && !schedule(v))
			return 0;
	}
#endif
	if (!v->pending_us)
		v->pending_us = x->delay_us ? x->delay_us : 10000;
	unsigned span = 100000-v->sub_us;
	if (span > v->pending_us)
		span = v->pending_us;
	v->pending_us -= span;
	v->sub_us += span;
	if (v->sub_us == 100000) {
		v->sub_us = 0;
		v->total_ms += 100;
		if (!sample(v))
			return 0;
	}
	if (v->pending_us)
		return 1;
#ifdef OPENQ5_BUFFERED
	if (buffered) {
		int warm = q5_extrusion_ready(&x->heat, now(v));
		enum Q5ClockMode mode = q5_clock_at(&v->clock, micros(v), switches(v), warm);
		++v->compares;
		// A slow move can need several 16-bit compares per event.
		if (mode == Q5_CLOCK_WAIT)
			return 1;
		if (mode != Q5_CLOCK_EVENT)
			return 0;
		x->step = v->clock.step;
		x->positive = v->clock.positive;
		++v->events;
	} else
#endif
	if (!q5_exec_tick(x, now(v), switches(v), x->delay_us))
		return 0;
	++v->ticks;
	for (unsigned i = 0; i < 4; ++i) {
		if (x->step & (1u << i)) {
			++v->steps[i];
			if (i < 3)
				v->tower[i] += x->positive & (1u << i) ? 1 : -1;
		}
	}
	v->contacts = x->level.count;
#ifdef OPENQ5_BUFFERED
	if (buffered)
		return acknowledge(v);
#endif
	return 1;
}

void q5_preview_step(Q5Preview *v) {
	if (v->state != Q5_RUNNING)
		return;
	Q5Executor *x = &v->exec;
	int ok;
#if OPENQ5_REVISION >= 14
	// Resuming a final pause can complete the interpreter. Finish
	// inside the service loop so the normal owner closes the file.
	if (x->mode == Q5_RUN_DONE) {
		v->state = Q5_FINISHED;
		return;
	}
#endif
	if (x->mode == Q5_RUN_IDLE)
		ok = read_source(v);
	else if (x->mode == Q5_RUN_REMOVE)
		ok = v->source == Q5_GRID && q5_exec_detach(x, switches(v), now(v));
	else
		ok = advance(v);
	if (!ok)
		reject(v);
	else if (x->mode == Q5_RUN_PAUSED)
		v->state = Q5_HELD;
	else if (x->mode == Q5_RUN_DONE)
		v->state = Q5_FINISHED;
}
