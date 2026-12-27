#ifndef OPENQ5_THERMAL_EXTRUDERS_H
#define OPENQ5_THERMAL_EXTRUDERS_H

void q5_init_extruders(void);
void q5_set_extruder_step(void);
void q5_clear_extruder_step(void);
void q5_extruder_direction(int forward);
void q5_enable_extruder(void);
void q5_disable_extruders(void);
void q5_suspend_extruders(void);

#endif
