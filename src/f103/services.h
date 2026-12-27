/* Interfaces to functions outside the current reconstruction. */
#ifndef OPENQ5_SERVICES_H
#define OPENQ5_SERVICES_H

#include "nv.h"

int q5_main(void);
void q5_spi_init(void);
void q5_config_init(void);
void q5_printer_setup(void);
void q5_home_delta(void);
void q5_main_loop(void);
void q5_buffer_write(unsigned channel, const void *data, unsigned count);
void q5_stepper_timer(void);
void q5_systick_service(void);
void q5_wait_motion(void);
int q5_delta_queue(int check_endstops, int optimize, int soft_limit);
void q5_survey_move(int check_endstops, int optimize);

#endif
