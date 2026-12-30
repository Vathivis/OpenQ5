#ifndef OPENQ5_NATIVE_PULSE_QUEUE_H
#define OPENQ5_NATIVE_PULSE_QUEUE_H

#include "executor.h"

// A single previously checked G0 or G1. Only the producer evaluates the
// delta transform. The consumer sees complete, fixed-size events.
enum { Q5_PULSES = 256 };
enum Q5PulseFault {
	Q5_PULSE_OK, Q5_PULSE_EMPTY, Q5_PULSE_LATE, Q5_PULSE_LIMIT,
	Q5_PULSE_COLD, Q5_PULSE_STOP, Q5_PULSE_BAD_PLAN, Q5_PULSE_FAILED
};

typedef struct {
	uint32_t us;
	uint8_t step, positive, last, needs_heat;
} Q5Pulse;

typedef struct {
	Q5Executor *exec;
	unsigned head, tail, fault, complete;
	int sealed, pending;
	Q5Pulse event[Q5_PULSES];
} Q5PulseQueue;

// Foreground. Zero the queue before first use. While a queue owns a line,
// do not call q5_exec_tick or change the travel plan. Keep sampling heat.
int q5_pulses_begin(Q5PulseQueue *q, Q5Executor *x);
int q5_pulses_fill(Q5PulseQueue *q, unsigned budget, unsigned now);
unsigned q5_pulses_count(const Q5PulseQueue *q);

// One consumer. Prepare a direction from the front event. Check again at
// the edge. Acknowledge only after the step signal has returned low.
const Q5Pulse *q5_pulses_front(Q5PulseQueue *q);
int q5_pulses_allow(Q5PulseQueue *q, unsigned inputs, int warm);
int q5_pulses_ack(Q5PulseQueue *q);
int q5_pulses_fail(Q5PulseQueue *q, enum Q5PulseFault cause);

// Foreground after the timer stops. A failed or unfinished line loses
// the location. Only a fully acknowledged line can commit its endpoint.
int q5_pulses_end(Q5PulseQueue *q, unsigned now, unsigned inputs);

#endif
