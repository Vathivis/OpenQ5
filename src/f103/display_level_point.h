#ifndef OPENQ5_DISPLAY_LEVEL_POINT_H
#define OPENQ5_DISPLAY_LEVEL_POINT_H

#include <stdint.h>
#include "display_dispatch_io.h"

void q5_level_visit(uintptr_t grid, unsigned point, const Q5LevelInputs *inputs);

#endif
