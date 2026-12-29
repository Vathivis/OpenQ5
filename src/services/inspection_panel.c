#include "inspection_panel.h"
#include "command_queue.h"
#include "display_dialog.h"
#include "display_menu.h"
#include "display_widgets.h"
#include "sd_print_state.h"
#ifdef OPENQ5_SIMULATED_PANEL
#include "display_actions.h"
#include "simulated_stop.h"
#endif

enum {
	PROGRESS = 0x2000c828 + 12,
	BUTTON = 0x2000c828 + 16,
	CONFIRM_LABEL = 0x2000ad38,
	CAPTION = 0x2000ae04
};

#ifdef OPENQ5_SIMULATED_PANEL
static const uint8_t reading[] = "PAUSE";
static const uint8_t paused[] = "RESUME";
#else
static const uint8_t reading[] = "READING";
static const uint8_t paused[] = "PAUSED";
#endif
// The caption slot records which part of the gesture we have seen.
// Each address shows the same text without adding a writable global.
enum { WAIT_RELEASE, READY, PRESSED };
static const uint8_t done[3][5] = {"DONE", "DONE", "DONE"};
static const uint8_t ok[3][5] = {"OK", "OK", "OK"};
static const uint8_t stopped[] = "STOPPED";

void openq5_panel_prompt(void) {
	// A contact that opened the dialog cannot also accept the file.
	Q5_U32(CONFIRM_LABEL) = (uintptr_t)ok[WAIT_RELEASE];
}

static int file_prompt(void) {
	return Q5_U8(Q5_MENU_ID) == 21 && Q5_U8(Q5_DIALOG) == 1;
}

void openq5_panel_begin(void) {
	// This slot belongs to the page 3 button. Reset it each time the
	// page is constructed, including the next job in the same boot.
	Q5_U32(CAPTION) = (uintptr_t)reading;
#ifdef OPENQ5_SIMULATED_PANEL
	OPENQ5_STOP->control_tap = WAIT_RELEASE;
	OPENQ5_STOP->stop_button = 0;
#endif
}

void openq5_panel_released(void) {
	// Contact can precede the button notification by two samples.
	// Require a sample with no contact after we announce completion.
	if (Q5_U8(Q5_MENU_ID) == 3 && Q5_U32(CAPTION) == (uintptr_t)done[WAIT_RELEASE])
		Q5_U32(CAPTION) = (uintptr_t)done[READY];
	if (file_prompt() && Q5_U32(CONFIRM_LABEL) == (uintptr_t)ok[WAIT_RELEASE])
		Q5_U32(CONFIRM_LABEL) = (uintptr_t)ok[READY];
#ifdef OPENQ5_SIMULATED_PANEL
	if (Q5_U8(Q5_MENU_ID) == 3 && OPENQ5_STOP->control_tap == WAIT_RELEASE)
		OPENQ5_STOP->control_tap = READY;
#endif
}

void openq5_panel_position(int x, int y) {
	// A slide into the button generates the same down event as a tap.
	// Check the mapped contact before the dispatcher delays it by a sample.
	if (file_prompt() && (x < 0 || q5_window_at(x, y) != Q5_HANDLE(Q5_CONFIRM)))
		Q5_U32(CONFIRM_LABEL) = (uintptr_t)ok[WAIT_RELEASE];
	if (Q5_U8(Q5_MENU_ID) != 3)
		return;
	uintptr_t caption = Q5_U32(CAPTION);
#ifdef OPENQ5_SIMULATED_PANEL
	if (x < 0 || q5_window_at(x, y) != Q5_HANDLE(BUTTON))
		OPENQ5_STOP->control_tap = WAIT_RELEASE;
#endif
	if ((caption == (uintptr_t)done[READY] || caption == (uintptr_t)done[PRESSED]) &&
			(x < 0 || q5_window_at(x, y) != Q5_HANDLE(BUTTON)))
		Q5_U32(CAPTION) = (uintptr_t)done[WAIT_RELEASE];
}

static int tap(uintptr_t slot, const uint8_t labels[3][5], unsigned event) {
	if (event == 1 && Q5_U32(slot) == (uintptr_t)labels[READY])
		Q5_U32(slot) = (uintptr_t)labels[PRESSED];
	if (event == 3 && Q5_U32(slot) == (uintptr_t)labels[PRESSED])
		Q5_U32(slot) = (uintptr_t)labels[WAIT_RELEASE];
	if (event != 2 || Q5_U32(slot) != (uintptr_t)labels[PRESSED])
		return 0;
	Q5_U32(slot) = (uintptr_t)labels[READY];
	return 1;
}

int openq5_panel_confirm(unsigned event) {
	return file_prompt() && tap(CONFIRM_LABEL, ok, event);
}

int openq5_panel_dismiss(unsigned event) {
#ifdef OPENQ5_SIMULATED_PANEL
	if (openq5_stopped())
		return 0;
#endif
	if (Q5_U8(Q5_MENU_ID) != 3 || Q5_COMMAND_QUEUE->fatal ||
			Q5_PRINT_STATE->active || Q5_PRINT_STATE->file.volume)
		return 0;
	return tap(CAPTION, done, event);
}

#ifdef OPENQ5_SIMULATED_PANEL
void openq5_panel_control(unsigned event) {
	if (openq5_stopped() || !Q5_PRINT_STATE->file.volume)
		return;
	// Follow the ordinary UI queue. The next print poll owns the
	// reader position and changes the label after the transition.
	if (event == 1 && OPENQ5_STOP->control_tap == READY)
		OPENQ5_STOP->control_tap = PRESSED;
	if (event == 3)
		OPENQ5_STOP->control_tap = WAIT_RELEASE;
	if (event != 2 || OPENQ5_STOP->control_tap != PRESSED)
		return;
	OPENQ5_STOP->control_tap = READY;
	if (Q5_PRINT_STATE->active)
		q5_menu_enqueue(1014);
	else if (Q5_PRINT_STATUS == 2)
		q5_menu_enqueue(1015);
}
#endif

void openq5_panel_pause(int pause) {
	if (Q5_U8(Q5_MENU_ID) != 3 || Q5_COMMAND_QUEUE->fatal)
		return;
	const uint8_t *label = pause ? paused : reading;
#ifdef OPENQ5_SIMULATED_PANEL
	if (openq5_stopped())
		return;
	// A serial transition can arrive during a touch. That contact
	// cannot also confirm the newly displayed action.
	if (OPENQ5_STOP->control_tap == PRESSED)
		OPENQ5_STOP->control_tap = WAIT_RELEASE;
#endif
	Q5_U32(CAPTION) = (uintptr_t)label;
	if (Q5_U8(Q5_LABELS))
		q5_set_label(Q5_HANDLE(BUTTON), label);
}

void openq5_panel_finish(int success) {
	// Normal EOF can follow the last byte by a poll. A stop can also
	// consume the last byte, so only the service reports success.
	if (Q5_U8(Q5_MENU_ID) != 3)
		return;
	success = success && !Q5_COMMAND_QUEUE->fatal;
#ifdef OPENQ5_SIMULATED_PANEL
	if (OPENQ5_STOP->stop_button)
		q5_set_label(OPENQ5_STOP->stop_button, (const uint8_t *)"");
#endif
	const uint8_t *label = success ? done[WAIT_RELEASE] : stopped;
	Q5_U32(CAPTION) = (uintptr_t)label;
	if (success)
		q5_progress_value(Q5_HANDLE(PROGRESS), 100);
	int button = Q5_HANDLE(BUTTON);
	q5_button_image(button, Q5_RESOURCE(success ? 0x2eacc : 0x2ea3c), 0);
	menu_bitmap(button);
	if (Q5_U8(Q5_LABELS))
		q5_set_label(button, label);
}

const uint8_t *openq5_panel_activity(const uint8_t *normal) {
	if (Q5_U8(Q5_MENU_ID) == 3 && Q5_U32(CAPTION) == (uintptr_t)stopped)
		return (const uint8_t *)"RESET REQUIRED";
	return normal;
}
