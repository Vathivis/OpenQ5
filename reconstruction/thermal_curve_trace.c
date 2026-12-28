// Emulator fixture only. No heater variables, port pointers or flash alias.
// A load is an observation request, never a dereference. The caller supplies
// the number that completed. Both values are dead when the row length is zero.
#include <stdint.h>

typedef struct {
	uint8_t type;
	uint8_t channels;
	int16_t sample;
	uint16_t raw;
	uint8_t completed;
	uint8_t row;
	uint32_t temperature_bits;
} SensorTrace;

enum Result { FIRST_LOAD, SECOND_LOAD, AFTER_BOTH, OUTSIDE_CASE };
unsigned openq5_missing_curve_trace(SensorTrace *trace);

unsigned openq5_missing_curve_trace(SensorTrace *trace) {
	unsigned type = trace->type;
	int inverted = type >= 5 && type <= 7;
	if (!inverted && !(type >= 50 && type <= 52))
		return OUTSIDE_CASE;
	trace->row = inverted ? type - 1 : type - 46;
	if (trace->channels)
		trace->raw = inverted ? 4092 - trace->sample : trace->sample;
	if (trace->completed == 0)
		return FIRST_LOAD;  // signed halfword at address 0
	if (trace->completed == 1)
		return SECOND_LOAD; // signed halfword at address 2

	// File offsets 0x30404 and 0x3048e both use the zero-initialized
	// NEXT point after the empty loop. Record the resulting word only
	// for the hypothetical successful continuation in the test fixture.
	trace->temperature_bits = 0;
	return AFTER_BOTH;
}
