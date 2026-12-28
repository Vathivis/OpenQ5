#ifndef OPENQ5_DISPLAY_FOCUS_H
#define OPENQ5_DISPLAY_FOCUS_H

#include "display_windows.h"

typedef void (*Q5ChildVisitor)(int handle, uintptr_t context);

int q5_window_focus(int handle);
void q5_window_invalidate_child(int handle, uintptr_t context);
void q5_window_to_front(int handle);
void q5_window_for_each_child(int handle, Q5ChildVisitor visit, uintptr_t context);
void q5_window_visit_children(int handle, Q5ChildVisitor visit, uintptr_t context);

#endif
