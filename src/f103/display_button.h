#ifndef OPENQ5_DISPLAY_BUTTON_H
#define OPENQ5_DISPLAY_BUTTON_H

#include "display_windows.h"

void q5_button_paint(uintptr_t object, int handle);
void q5_button_event(Q5Message *message);
void q5_caption_event(Q5Message *message);
void q5_key_store(int key);

#endif
