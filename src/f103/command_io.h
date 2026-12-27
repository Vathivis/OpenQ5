#ifndef OPENQ5_COMMAND_IO_H
#define OPENQ5_COMMAND_IO_H

#include "command.h"

void q5_dispatch_command(Q5Command *command);
void q5_idle_service(void);

#endif
