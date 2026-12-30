#ifndef OPENQ5_NATIVE_EXECUTOR_H
#define OPENQ5_NATIVE_EXECUTOR_H

#include "feed.h"
#include "homing.h"
#include "level.h"
#include "temperature.h"
#ifdef OPENQ5_OVERRIDES
#include "override.h"
#endif

// A program consumes one bounded stream. It has no USB, SD or GPIO access.
// All movement, fan and heat results here are requests for the simulator.
enum Q5RunMode {
	Q5_RUN_IDLE, Q5_RUN_HOME, Q5_RUN_FEED, Q5_RUN_HEAT, Q5_RUN_DWELL,
	Q5_RUN_PAUSED, Q5_RUN_DONE, Q5_RUN_STOP, Q5_RUN_LEVEL, Q5_RUN_REMOVE
};

enum Q5RunFault {
	Q5_RUN_OK, Q5_RUN_MACHINE, Q5_RUN_SYNTAX, Q5_RUN_UNKNOWN, Q5_RUN_PARAMETER,
	Q5_RUN_POSITION, Q5_RUN_TEMPERATURE, Q5_RUN_SWITCH, Q5_RUN_TIMING,
	Q5_RUN_CANCEL, Q5_RUN_SOURCE, Q5_RUN_PROBE
};

typedef struct {
	unsigned mode, fault, detail;
	unsigned delay_us, step, positive;
	unsigned commands, fan, started, duration, waiting, home_limit;
	unsigned eof, pause;
	Q5Position position;
	Q5Thermal heat;
	Q5Delta delta;
	Q5Reader reader;
	Q5Home home;
	Q5Travel travel;
	Q5Feed feed;
	const Q5Machine *machine;
	const Q5Survey *survey;
	char message[Q5_LINE_BYTES];
	Q5Level level;
	Q5Survey *probe;
	unsigned grid, rim;
#ifdef OPENQ5_OVERRIDES
	Q5Override adjustment;
#endif
#if OPENQ5_REVISION >= 9
	unsigned idle_ms, activity, model_lift, lifting;
	const Q5Survey *available;
#endif
} Q5Executor;

// The owner keeps the machine and any completed survey immutable. Time
// is a wrapping millisecond counter. Supply a sensor pair each 100 ms.
int q5_exec_init(Q5Executor *x, const Q5Machine *m, const Q5HeatGain gain[2],
	const Q5Survey *survey, unsigned limit, unsigned now);
#if OPENQ5_REVISION >= 9
// Bind an immutable grid before the first byte of a new job.
int q5_exec_map(Q5Executor *x, const Q5Survey *survey, unsigned enabled);
#endif
int q5_exec_sample(Q5Executor *x, unsigned now, int tool, int bed, unsigned bad);
// Submit bytes only when idle. -1 ends the stream, including its last line.
int q5_exec_byte(Q5Executor *x, unsigned now, int byte);
// Poll while waiting. During motion call on the next delay_us boundary.
// On return, step is the current event and delay_us is the next interval.
int q5_exec_tick(Q5Executor *x, unsigned now, unsigned inputs, unsigned elapsed_us);
// The accessory interface is separate from the byte stream. It arms one
// G33 on a cold machine. After completion wait for explicit removal.
int q5_exec_attach(Q5Executor *x, Q5Survey *memory, unsigned grid, unsigned rim, unsigned now);
int q5_exec_detach(Q5Executor *x, unsigned inputs, unsigned now);
int q5_exec_pause(Q5Executor *x, unsigned now);
int q5_exec_resume(Q5Executor *x, unsigned now);
int q5_exec_stop(Q5Executor *x, enum Q5RunFault fault, unsigned detail);

#endif
