#ifndef OPENQ5_NATIVE_RINGS_H
#define OPENQ5_NATIVE_RINGS_H

#include "survey.h"

#if OPENQ5_REVISION >= 22
enum { Q5_RINGS_COUNT = 208, Q5_RINGS_XY = 191217 };

// Travel order follows the serpentine square, then the three rings.
// The first 100 indexes are row-major. The rest equal their travel order.
int q5_rings_point(unsigned order, Q5Node *out);
#endif

#endif
