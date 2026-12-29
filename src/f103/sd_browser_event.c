#include "sd_browser_event.h"
#include "boundaries.h"
#include "sd_print_state.h"
#include "sd_browser_event_io.h"
#include "sd_browser_page.h"
#include "sd_reopen_io.h"
#include "display_grid.h"
#include "report.h"
#ifdef OPENQ5_INSPECTION_PANEL
#include "card_browser.h"
#include "command_queue.h"
#endif
#ifdef OPENQ5_PANEL_GUARDS
#include "card_job.h"
#endif

static void leave_directory(void) {
	if (Q5_U8(Q5_BROWSER_DEPTH)) {
		if (browser_parent())
			q5_browser_page();
		return;
	}
	q5_text_encoding_default();
	int back = Q5_U8(Q5_UI + 0x1d8) == 1;
	if (back)
		Q5_U8(Q5_UI + 0x1d8) = 0;
	Q5_U8(Q5_MENU_FROM) = back ? 12 : 2;
	browser_clear();
	Q5_U32(Q5_BROWSER_CURSOR) = 0;
	Q5_U32(Q5_BROWSER_COUNT) = 0;
	if (back)
		q5_menu_back();
	else
		q5_menu_01();
}

static void select_item(int handle) {
	unsigned reverse = Q5_U8(Q5_BROWSER_REVERSE) == 1;
	for (unsigned i = 0; i < 5; ++i) {
		unsigned slot = reverse ? 4 - i : i;
		const char *path = (const char *)(Q5_BROWSER_NAMES + 200 * slot);
		if (handle != Q5_HANDLE(Q5_BROWSER + 24 * i) || !*path)
			continue;
		int folder = Q5_U8(Q5_BROWSER_TYPES + slot) == 1;
#ifdef OPENQ5_PANEL_GUARDS
		// The selection service runs after the caller has already
		// overwritten the name used to reopen the active file.
		if (!folder && openq5_job_busy(Q5_PRINT_STATE))
			return;
#endif
#ifdef OPENQ5_GUARD_SELECTION
		if (!folder && !openq5_clear_selection(Q5_PRINT_STATE)) {
			q5_error_line("SD request failed");
			return;
		}
#endif
		char *dest = (char *)(folder ? Q5_BROWSER_PATH : Q5_BROWSER + 0x13c);
		q5_fill_bytes(dest, folder ? 100 : 150, 0);
		q5_string_copy(dest, path);
		browser_clear();
		if (folder) {
			++Q5_U8(Q5_BROWSER_DEPTH);
			q5_browser_page();
		} else {
			q5_dialog_screen(1);
		}
		return;
	}
}

static int finish_page(unsigned reverse);

// 0x46b9c. The two scan requests share a provider. Their cursor changes
// and the order in which the caller draws the five slots differ.
void q5_browser_event(Q5Message *message) {
#ifdef OPENQ5_INSPECTION_PANEL
	if (Q5_COMMAND_QUEUE->fatal)
		return;
#endif
	if (!grid_release(message))
		return;
	int handle = message->source;
	if (handle == Q5_HANDLE(Q5_BROWSER_NEXT)) {
		q5_text_encoding_default();
		uintptr_t level = browser_level();
		if (Q5_I32(level + 4) < 1)
			return;
		Q5_U32(Q5_BROWSER_COUNT) = 0;
		Q5_U8(Q5_BROWSER_ROWS) = 0;
		Q5_U32(Q5_BROWSER_CURSOR) = Q5_U32(level + 4) + 1;
		// 0x46c02
		while (openq5_resume(OPENQ5_BROWSER_NEXT, Q5_PRINT_STATE)) {
			if (!finish_page(0))
				break;
		}
	} else if (handle == Q5_HANDLE(Q5_BROWSER_PREVIOUS)) {
		q5_text_encoding_default();
		uintptr_t level = browser_level();
		if (Q5_I32(level + 8) < 1)
			return;
		Q5_U32(Q5_BROWSER_COUNT) = 0;
		Q5_U8(Q5_BROWSER_ROWS) = 0;
		if (Q5_I32(level) >= 4)
			Q5_U32(Q5_BROWSER_CURSOR) = Q5_U32(level) - 1;
		// 0x4711c
		while (openq5_resume(OPENQ5_BROWSER_PREVIOUS, Q5_PRINT_STATE)) {
			if (!finish_page(1))
				break;
		}
	} else if (handle == Q5_HANDLE(Q5_BROWSER_EXIT)) {
		leave_directory();
	} else {
		select_item(handle);
	}
}

// A nonzero result requests another scan with the updated cursor.
static int finish_page(unsigned reverse) {
	unsigned status = Q5_U8(Q5_BROWSER_STATUS);
#ifdef OPENQ5_INSPECTION_PANEL
	if (status == OPENQ5_DIRECTORY_ERROR) {
		openq5_cancel_browser();
		return 0;
	}
#endif
	unsigned rows = Q5_U8(Q5_BROWSER_ROWS);
	uintptr_t level = browser_level();
	uint32_t cursor = Q5_U32(Q5_BROWSER_CURSOR);
	if (rows == 1 && status == 1)
		Q5_U32(level + (reverse ? 4 : 0)) = cursor;
	if (rows >= 5)
		Q5_U32(level + (reverse ? 0 : 4)) = cursor;
	if (!reverse || cursor)
		Q5_U32(Q5_BROWSER_CURSOR) = reverse ? cursor - 1 : cursor + 1;
	if (rows < 5 && status != 2)
		return 1;
	if (rows) {
		browser_clear();
		browser_draw(reverse);
		if (reverse)
			--Q5_U32(browser_level() + 8);
		else
			++Q5_U32(browser_level() + 8);
	}
	if (!reverse && Q5_U8(Q5_BROWSER_STATUS) == 2)
		Q5_U32(browser_level() + 4) = 0;
	return 0;
}

__attribute__((used)) static void browser_next_continue(void) {
	finish_page(0);
}

__attribute__((used)) static void browser_previous_continue(void) {
	finish_page(1);
}
