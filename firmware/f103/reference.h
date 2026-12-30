#ifndef OPENQ5_REFERENCE_H
#define OPENQ5_REFERENCE_H

#include "homing.h"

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
