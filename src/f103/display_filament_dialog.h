#ifndef OPENQ5_DISPLAY_FILAMENT_DIALOG_H
#define OPENQ5_DISPLAY_FILAMENT_DIALOG_H

#include "serial.h"

void q5_dialog_refresh(void);
void q5_queue_filament(Q5Serial *port);

#endif
