#ifndef OPENQ5_STARTUP_H
#define OPENQ5_STARTUP_H

#include <stdint.h>

typedef void (*Q5ElementInit)(void *element);

void q5_init_timer_objects(void);
void q5_init_motion_objects(void);
void q5_clear_halfword(void *element);
void *q5_construct_array(void *first, Q5ElementInit init, unsigned stride, unsigned count);
void q5_run_constructors(const uint32_t *begin, const uint32_t *end);
const uint32_t *q5_startup_constructors(const uint32_t *next_record);

#endif
