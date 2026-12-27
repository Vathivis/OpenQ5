#ifndef OPENQ5_SD_LOOP_QUEUE_H
#define OPENQ5_SD_LOOP_QUEUE_H

#include "serial.h"

void q5_queue_script(Q5Serial *port);
void q5_queue_level_point(Q5Serial *port);
void q5_g333_service(Q5Serial *port);

#endif
