#include "display_focus.h"
#include "display_dirty.h"
#include "display_menu.h"
#include "display_lifecycle.h"

static void notify_parents(int handle, Q5Message *message, int16_t *change) {
	while ((handle = q5_window_parent(handle)) != 0) {
		message->id = 33;
		message->data = (uintptr_t)change;
		q5_window_send(handle, message);
	}
}

int q5_window_focus(int handle) {
	if (!handle || handle == Q5_HANDLE(Q5_FOCUS))
		return 1;
	int16_t change[] = {Q5_HANDLE(Q5_FOCUS), handle};
	Q5Message message = {.id = 31};
	if (change[0])
		q5_window_send(change[0], &message);
	message.data = 1;
	Q5_U16(Q5_FOCUS) = handle;
	q5_window_send(handle, &message);
	int response = message.data;
	if (!response) {
		notify_parents(handle, &message, change);
		if (q5_window_valid(change[0]))
			notify_parents(change[0], &message, change);
	}
	return response;
}

void q5_window_invalidate_child(int handle, uintptr_t context) {
	(void)context;
	q5_window_invalidate(handle);
}

void q5_window_visit_children(int handle, Q5ChildVisitor visit, uintptr_t context) {
	Q5Window *window = q5_gui_object(handle);
	for (int child = window->child; child;) {
		Q5Window *next = q5_gui_object(child);
		if ((uintptr_t)visit == Q5_CALLBACK(0x5f0b0))
			q5_window_invalidate_child(child, context);
		else
			visit(child, context);
		q5_window_for_each_child(child, visit, context);
		child = next->sibling;
	}
}

void q5_window_for_each_child(int handle, Q5ChildVisitor visit, uintptr_t context) {
	q5_window_visit_children(handle, visit, context);
}

void q5_window_to_front(int handle) {
	if (!handle)
		return;
	Q5Window *window = q5_gui_object(handle);
	if (!window->sibling)
		return;
	// A normal window stays below a sibling in the topmost group.
	if (!(window->flags & 8)) {
		Q5Window *next = q5_gui_object(window->sibling);
		if (next->flags & 8)
			return;
	}
	int parent = window->parent;
	q5_window_unlink_child(handle);
	q5_window_link_child(handle, parent);
	q5_window_invalidate(handle);
	q5_window_for_each_child(handle, q5_window_invalidate_child, 0);
}
