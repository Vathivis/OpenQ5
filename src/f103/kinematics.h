#ifndef OPENQ5_KINEMATICS_H
#define OPENQ5_KINEMATICS_H

#include <stdint.h>

int q5_delta_towers(const int32_t cartesian[3], int32_t towers[3]);
void q5_plan_ramps(uintptr_t move);
void q5_update_kinematics(void);

#endif
