#include "thermal_control.h"

// 0x4f5e4 consists of a return. Preserve the call and its arguments.
void q5_temperature_reached(uint8_t code, int repeats) {
	(void)code;
	(void)repeats;
}
