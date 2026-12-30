#ifndef OPENQ5_NATIVE_TIMING_H
#define OPENQ5_NATIVE_TIMING_H

#include "firmware.h"

// Timing proof only. There is no step pin, heater driver or G-code input.
void q5_tim2_irq(void);
int q5_timing_busy(void);
void q5_timing_cancel(void);
void q5_timing_service(Q5State *app);
#if OPENQ5_REVISION >= 7
void q5_timing_io(Q5State *app);
#endif
int q5_timing_command(Q5State *app, const char *line);

#endif
