#ifndef OPENQ5_SINGLE_ANGLES_H
#define OPENQ5_SINGLE_ANGLES_H

float q5_atan_kernel(float ratio, unsigned flags);
float q5_atan2_single(float y, float x);
unsigned q5_reduce_angle_single(float *angle);
float q5_sine_phase_single(float angle, unsigned phase);

#endif
