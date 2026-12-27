/* Interfaces to functions outside the current reconstruction. */
#ifndef OPENQ5_SERVICES_H
#define OPENQ5_SERVICES_H

#include <stdint.h>

void q5_nv_write(uint16_t offset, const void *data, unsigned count);
void q5_nv_read(uint16_t offset, void *data, unsigned count);
void q5_buffer_write(unsigned channel, const void *data, unsigned count);
void q5_stepper_timer(void);
void q5_pwm_and_adc(void);
void q5_systick_service(void);
void q5_update_kinematics(void);
void q5_select_extruder(unsigned index);

#endif
