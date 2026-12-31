#ifndef OPENQ5_REFERENCE_H
#define OPENQ5_REFERENCE_H

#include "homing.h"
#if OPENQ5_REVISION >= 15
#include "center.h"
#endif
#if OPENQ5_REVISION >= 16
#include "grid_cycle.h"
#endif

#if OPENQ5_REVISION == 10
// One supervised setup. First-pass limits are independent because the
// three unreferenced carriages can start at different heights.
enum { Q5_SEEK_X = 8*Q5_UNITS, Q5_SEEK_Y = 16*Q5_UNITS, Q5_SEEK_Z = 4*Q5_UNITS };
#endif
#if OPENQ5_REVISION >= 10 && OPENQ5_REVISION <= 12
#define Q5_SINGLE_PASS
enum { Q5_PARK = 10*Q5_UNITS };
#endif
#if OPENQ5_REVISION >= 13
#include "path.h"
enum { Q5_TRAVEL = 8*Q5_UNITS, Q5_PHASES = 5 };
#else
enum { Q5_PHASES = 4 };
#endif

// One cold reference cycle. The caller owns the watchdog, link,
// power checks, ADC, touch and unconditional stop on return.
typedef struct {
	Q5Home home;
	unsigned counts[Q5_PHASES][3], contact, up;
#if OPENQ5_REVISION >= 13
	const Q5Delta *geometry;
	Q5Path path;
	Q5DDA dda;
	unsigned travel_us;
#endif
#if OPENQ5_REVISION >= 15
	Q5Center center;
#endif
#if OPENQ5_REVISION >= 16
	Q5GridCycle grid;
	unsigned direction_mask, interval_start;
#endif
#if OPENQ5_REVISION >= 20
	unsigned lag_us;
#endif
} Q5Reference;

// Keep d unchanged until the last planned step or a stop.
int q5_reference_begin(Q5Reference *r, const Q5Delta *d, const Q5Machine *m);
const char *q5_reference_start(Q5Reference *r);
const char *q5_reference_poll(Q5Reference *r);
const char *q5_reference_tick(Q5Reference *r, unsigned elapsed_us, unsigned *pulses);
void q5_reference_report(const Q5Reference *r);

#endif
