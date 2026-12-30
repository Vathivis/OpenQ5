// Test-only event trace. Compare timings, axis state, command boundaries
// and heater state in two separately linked versions of the interpreter.
#include "../firmware/f103/preview.h"

typedef struct {
	uint32_t at, command, flags, heat, power;
	int32_t tower[3];
} Frame;

unsigned q5_frames(Q5Preview *v, Frame *out, unsigned count);
unsigned q5_frame_status(Q5Preview *v, unsigned *out);

unsigned q5_frames(Q5Preview *v, Frame *out, unsigned count) {
	unsigned n = 0;
	for (unsigned i = 0; i < 8192 && n < count && v->state == Q5_RUNNING; ++i) {
		unsigned before = v->ticks, mode = v->exec.mode;
		q5_preview_step(v);
		if (v->ticks == before)
			continue;
		Frame *f = &out[n++];
		unsigned step = v->exec.step, positive = v->exec.positive;
#ifdef OPENQ5_BUFFERED
		if (mode == Q5_RUN_FEED && v->source == Q5_FILE) {
			const Q5Pulse *p = &v->queue.event[(v->queue.tail-1) & (Q5_PULSES-1)];
			step = p->step;
			positive = p->positive;
		}
#endif
		f->at = v->total_ms*1000u+v->sub_us;
		f->command = v->exec.commands;
		f->flags = mode << 16 | v->exec.mode << 8 | positive << 4 | step;
		f->heat = (unsigned)v->exec.heat.temperature[1] << 16 | (unsigned)v->exec.heat.temperature[0];
		f->power = v->exec.fan << 16 | v->exec.heat.duty[1] << 8 | v->exec.heat.duty[0];
		for (unsigned j = 0; j < 3; ++j)
			f->tower[j] = v->tower[j];
	}
	return n;
}

unsigned q5_frame_status(Q5Preview *v, unsigned *out) {
	out[0] = v->state;
	out[1] = v->exec.mode;
	out[2] = v->exec.fault;
	out[3] = v->exec.detail;
	out[4] = v->exec.position.located;
	out[5] = v->exec.heat.duty[0] | v->exec.heat.duty[1] | v->exec.fan;
	out[6] = v->cursor;
	out[7] = v->ticks;
#ifdef OPENQ5_BUFFERED
	out[8] = v->moves;
	out[9] = v->events;
	out[10] = v->compares;
	out[11] = v->fills;
	out[12] = v->queue.fault;
	out[13] = v->queue.exec != 0;
	out[14] = v->clock.mode;
	out[15] = v->queue.exec ? q5_pulses_count(&v->queue) : 0;
#endif
	return sizeof(*v);
}

#ifdef OPENQ5_BUFFERED
int q5_frame_fault(Q5Preview *v, unsigned which);
int q5_frame_pause(Q5Preview *v);

int q5_frame_pause(Q5Preview *v) {
	return q5_exec_pause(&v->exec, v->total_ms+v->sub_us/1000);
}

int q5_frame_fault(Q5Preview *v, unsigned which) {
	Q5PulseQueue *q = &v->queue;
	if (!q->exec || v->clock.mode != Q5_CLOCK_WAIT || v->state != Q5_RUNNING)
		return 0;
	switch (which) {
	case 0:
		// Exhaust look-ahead without marking the front event final.
		q->head = q->tail+1;
		q->sealed = 1;
		break;
	case 1:
		// A live upper switch must suppress the next pulse.
		v->tower[1] = v->exec.delta.ceiling[1]+v->exec.delta.trim[1];
		break;
	case 2:
		// The next compare was missed by more than a full slice.
		v->clock.due = (v->total_ms*1000u+v->sub_us-1) & Q5_CLOCK_MASK;
		break;
	case 3:
		// The actuator direction and queued intent no longer agree.
		v->clock.positive ^= 1;
		break;
	default:
		return 0;
	}
	return 1;
}
#endif
