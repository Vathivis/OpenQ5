#ifndef OPENQ5_NATIVE_PREVIEW_H
#define OPENQ5_NATIVE_PREVIEW_H

#include "program_file.h"
#ifdef OPENQ5_BUFFERED
#include "pulse_clock.h"
#endif

// The simulation owns every virtual quantity, including the map. No
// member is a real temperature reading, machine position or pin number.
enum Q5PreviewSource { Q5_DEMO, Q5_GRID, Q5_FILE };
enum Q5PreviewState { Q5_UNUSED, Q5_RUNNING, Q5_HELD, Q5_FINISHED, Q5_REJECTED, Q5_CANCELLED };

typedef struct {
	unsigned state, source, ticks, total_ms, sub_us, pending_us, cursor;
	unsigned steps[4], grid, rim, contacts;
	int32_t tower[3], mass[2], sensor[2], loss[2], lag[2], power[2];
	Q5Executor exec;
	Q5Survey map;
	Q5Stream *file;
#ifdef OPENQ5_BUFFERED
	Q5PulseQueue queue;
	Q5PulseClock clock;
	unsigned moves, fills, compares, events;
#endif
} Q5Preview;

int q5_preview_begin(Q5Preview *v, const Q5Machine *m, enum Q5PreviewSource source,
	unsigned grid, unsigned rim, Q5Stream *file);
#if OPENQ5_REVISION >= 9
int q5_preview_with_heat(Q5Preview *v, const Q5Machine *m, enum Q5PreviewSource source,
	unsigned grid, unsigned rim, Q5Stream *file, const Q5HeatGain gain[2]);
#endif
void q5_preview_step(Q5Preview *v);
void q5_preview_cancel(Q5Preview *v);
void q5_preview_pause(Q5Preview *v);
int q5_preview_continue(Q5Preview *v);

#endif
