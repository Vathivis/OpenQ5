/* Interfaces to functions outside the current reconstruction. */
#ifndef OPENQ5_SERVICES_H
#define OPENQ5_SERVICES_H

#include "nv.h"

void q5_buffer_write(unsigned channel, const void *data, unsigned count);
void q5_stepper_timer(void);
void q5_pwm_and_adc(void);
void q5_systick_service(void);
void q5_wait_motion(void);
void q5_ascii_command(const char *text);
int q5_delta_queue(int check_endstops, int optimize, int soft_limit);
void q5_survey_move(int check_endstops, int optimize);

#endif
