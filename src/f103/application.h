#ifndef OPENQ5_APPLICATION_H
#define OPENQ5_APPLICATION_H

#include <stdint.h>

void q5_systick_init(uint32_t rate);
void q5_pulse_startup_pins(void);
int q5_main(void);

#endif
