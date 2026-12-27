#ifndef OPENQ5_PLATFORM_H
#define OPENQ5_PLATFORM_H

#include <stdint.h>

void q5_clock_startup(void);
int q5_runtime_required(void);
_Noreturn void q5_application_start(const uint8_t *initial_data);
_Noreturn void q5_reset_handler(const uint8_t *initial_data);

#endif
