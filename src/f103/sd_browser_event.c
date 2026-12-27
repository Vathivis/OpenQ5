#include "sd_browser_event.h"
#include "sd_browser_event_io.h"
#include "sd_browser_page.h"
#include "sd_reopen_io.h"
#include "display_grid.h"
#include "report.h"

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

// 0x46b9c. The two pagination branches stop before the external scan.
void q5_browser_event(Q5Message *message) {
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
	} else if (handle == Q5_HANDLE(Q5_BROWSER_EXIT)) {
		leave_directory();
	} else {
		select_item(handle);
	}
}

// Private mapped continuations for supplied page records. Neither is a
// separate firmware entry. Stop again if a further scan would be needed.
static void finish_page(unsigned reverse) {
	unsigned status = Q5_U8(Q5_BROWSER_STATUS);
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
		return;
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
}

__attribute__((used)) static void browser_next_continue(void) {
	finish_page(0);
}

__attribute__((used)) static void browser_previous_continue(void) {
	finish_page(1);
}
