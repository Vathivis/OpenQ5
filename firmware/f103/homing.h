#ifndef OPENQ5_NATIVE_HOMING_H
#define OPENQ5_NATIVE_HOMING_H

#include "delta.h"

// The low three bits are raw positive switches X, Y, Z. The probe,
// cancellation and any other nonzero input above them forbid all steps.
enum { Q5_HOME_PROBE = 8, Q5_HOME_CANCEL = 16 };

enum Q5HomePhase {
	Q5_HOME_IDLE, Q5_HOME_CHECK, Q5_HOME_SEEK, Q5_HOME_BACK,
	Q5_HOME_REPEAT, Q5_HOME_ALIGN, Q5_HOME_DONE, Q5_HOME_FAILED
};

enum Q5HomeFault {
	Q5_HOME_OK, Q5_HOME_PROFILE, Q5_HOME_STOP, Q5_HOME_BLOCKED, Q5_HOME_RANGE,
	Q5_HOME_UNSTABLE, Q5_HOME_RELEASE, Q5_HOME_DISAGREE, Q5_HOME_TIME
};

typedef struct {
	unsigned phase, fault;
	unsigned step, positive, delay_us;
	unsigned first_limit, fast_us, moved[3], trim[3];
	unsigned age[3], same[3], stable, settle;
	int32_t height;
} Q5Home;

// Supply a separately checked bound on the first ascent, in tower steps.
// The caller owns the interlocks and must preserve every scheduled pulse.
// Call once per delay_us with new raw inputs. A zero step mask means wait.
// Never emit a step after a stop or use the position after disabling drives.
int q5_home_begin(Q5Home *h, const Q5Delta *d, const Q5Machine *m, unsigned first_limit);
enum Q5HomePhase q5_home_tick(Q5Home *h, unsigned inputs, unsigned elapsed_us);
int q5_home_position(const Q5Home *h, Q5Point *p);

#endif
