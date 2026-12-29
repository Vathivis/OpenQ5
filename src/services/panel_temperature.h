#ifndef OPENQ5_PANEL_TEMPERATURE_H
#define OPENQ5_PANEL_TEMPERATURE_H

#include "numbers.h"
#include "single.h"

// Keep the panel's rounding rule local to the display. Adding 0.5 before
// truncation can change the result at a floating-point boundary.
static inline int openq5_panel_degrees(float measured) {
	int whole = q5_float_to_int(measured);
	if (q5_float_subtract(measured, q5_int_to_float(whole)) >= 0.5f)
		return q5_float_to_int(q5_float_add(measured, 1));
	return whole;
}

#endif
