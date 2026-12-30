#ifndef OPENQ5_REFERENCE_H
#define OPENQ5_REFERENCE_H

#include "homing.h"

#if OPENQ5_REVISION == 10
// One supervised setup. First-pass limits are independent because the
// three unreferenced carriages can start at different heights.
enum { Q5_SEEK_X = 8*Q5_UNITS, Q5_SEEK_Y = 16*Q5_UNITS, Q5_SEEK_Z = 4*Q5_UNITS };
#endif
#if OPENQ5_REVISION >= 10
enum { Q5_PARK = 10*Q5_UNITS };
#endif

// One short cold reference cycle. The caller owns the watchdog, link,
// power checks, ADC, touch and unconditional stop on return.
typedef struct {
	Q5Home home;
	unsigned counts[4][3], contact, up;
} Q5Reference;

int q5_reference_begin(Q5Reference *r, const Q5Delta *d, const Q5Machine *m);
const char *q5_reference_start(Q5Reference *r);
const char *q5_reference_poll(Q5Reference *r);
const char *q5_reference_tick(Q5Reference *r, unsigned elapsed_us, unsigned *pulses);
void q5_reference_report(const Q5Reference *r);

#endif
