#ifndef OPENQ5_DISPLAY_WINDOWS_H
#define OPENQ5_DISPLAY_WINDOWS_H

#include <stdint.h>

typedef struct {
	int32_t id;
	int16_t target, source;
	uintptr_t data;
} Q5Message;

typedef struct Q5Watch {
	struct Q5Watch *next;
	int16_t handle;
} Q5Watch;

typedef struct {
	int16_t bounds[4], dirty[4];
	void (*callback)(Q5Message *);
	int16_t next, parent, child, sibling;
	uint16_t flags;
} Q5Window;

void *q5_gui_object(int handle);
int q5_window_parent(int handle);
int q5_window_first_sibling(int handle);
int q5_window_listed(int handle);
int q5_window_valid(int handle);
int q5_window_find(int handle, int stop, int x, int y);
int q5_window_at(int x, int y);
int q5_window_descendant(int handle, int ancestor);
int q5_window_enabled(int handle);
void q5_window_send(int handle, Q5Message *message);
void q5_window_signal(int handle, int id);
void q5_window_send_parent(int handle, Q5Message *message);
void q5_window_watch(Q5Watch *watch);
void q5_window_unwatch(Q5Watch *watch);
void q5_window_deliver(int handle, Q5Message *message);
void q5_window_input(int handle, Q5Message *message);
void q5_window_release(void);
int q5_pointer_dispatch(void);

#endif
