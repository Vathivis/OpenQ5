#ifndef OPENQ5_STOP_H
#define OPENQ5_STOP_H

void q5_stop_machine(int motors_only);
void q5_fatal_stop(const char *message);
void q5_fatal_report(void);

#endif
