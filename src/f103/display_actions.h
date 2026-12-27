#ifndef OPENQ5_DISPLAY_ACTIONS_H
#define OPENQ5_DISPLAY_ACTIONS_H

#include "display_windows.h"

void q5_queue_home_and_zero(uintptr_t queue);
void q5_queue_home(uintptr_t queue);
void q5_menu_enqueue(int action);
void q5_menu_request_restart(void);
int q5_dialog_event(Q5Message *message);

#endif
