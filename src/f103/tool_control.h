#ifndef OPENQ5_TOOL_CONTROL_H
#define OPENQ5_TOOL_CONTROL_H

#include <stdint.h>

void q5_set_fan(int speed, int force);
void q5_set_case_light(int enable);
void q5_report_case_light(void);
void q5_firmware_retract(uintptr_t tool, int retract, int switching);

#endif
