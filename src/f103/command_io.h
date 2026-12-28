#ifndef OPENQ5_COMMAND_IO_H
#define OPENQ5_COMMAND_IO_H

#include "command.h"

void q5_dispatch_g(Q5Command *command);
void q5_dispatch_m(Q5Command *command);
int q5_g32_level(Q5Command *command);

#endif
