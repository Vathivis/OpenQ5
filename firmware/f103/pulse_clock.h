#ifndef OPENQ5_NATIVE_PULSE_CLOCK_H
#define OPENQ5_NATIVE_PULSE_CLOCK_H

#include "pulse_queue.h"

// Compare times use the low 16 bits of the 1 MHz timer. The separate
// 24-bit elapsed clock detects missed wraps. Neither is wall clock time.
enum Q5ClockMode {
	Q5_CLOCK_OFF, Q5_CLOCK_WAIT, Q5_CLOCK_EVENT, Q5_CLOCK_DONE, Q5_CLOCK_FAULT
};

enum {
	Q5_CLOCK_MASK = 0xffffff,
	Q5_CLOCK_SLICE = 30000,
	Q5_CLOCK_LATE = 50,
	Q5_CLOCK_RESERVE = 40
};

typedef struct {
	unsigned mode, compare, due, remaining, step, positive;
	unsigned events, interrupts, worst_us, started;
	Q5PulseQueue *queue;
} Q5PulseClock;

// Start with a zeroed clock. The compare counter starts at zero at epoch. Supply elapsed-clock
// readings in microseconds on the same origin throughout a single move.
int q5_clock_begin(Q5PulseClock *c, Q5PulseQueue *q, unsigned epoch);
int q5_clock_abort(Q5PulseClock *c, enum Q5PulseFault cause);
enum Q5ClockMode q5_clock_at(Q5PulseClock *c, unsigned now, unsigned inputs, int warm);
enum Q5ClockMode q5_clock_ack(Q5PulseClock *c, unsigned now, unsigned actual, unsigned inputs);

#endif
