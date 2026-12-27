#ifndef OPENQ5_ANGLES_H
#define OPENQ5_ANGLES_H

int q5_truncate_double(double *value, int precision);
unsigned q5_reduce_angle(double *angle);
double q5_sine_phase(double angle, unsigned phase);

#endif
