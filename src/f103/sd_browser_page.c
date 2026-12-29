#include "sd_browser_page.h"
#include "boundaries.h"
#include "sd_print_state.h"
#include "sd_reopen_io.h"
#include "interrupts.h"
#ifdef OPENQ5_INSPECTION_PANEL
#include "card_browser.h"
#endif

// 0x592c0. A search for zero returns the terminator itself.
uint8_t *q5_string_last(const uint8_t *text, int ch) {
	uint8_t *last = 0;
	do {
		if (*text == (uint8_t)ch)
			last = (uint8_t *)text;
	} while (*text++);
	return last;
}

static int browser_page_continue(void);

// 0x47888. A scan supplies one result at a time at 0x4794c.
void q5_browser_page(void) {
	q5_text_encoding_default();
	q5_text_foreground(Q5_U32(Q5_UI + 8));
	q5_draw_text_at(q5_menu_title(), 0, 0);
	q5_draw_text_at(Q5_STRING(Q5_BROWSER_LABELS + 16), 80, 100);
	q5_text_encoding_file();
	q5_tick_count();
	Q5_U32(Q5_BROWSER_COUNT) = 0;
	Q5_U8(Q5_BROWSER_STATUS) = 0;
	Q5_U8(Q5_BROWSER_ROWS) = 0;
	q5_fill_bytes((void *)Q5_BROWSER_TYPES, 5, 0);
	q5_fill_bytes((void *)Q5_BROWSER_NAMES, 1000, 0);
	Q5_U32(Q5_BROWSER_CURSOR) = Q5_U32(browser_level());
	while (openq5_resume(OPENQ5_BROWSER_SCAN, Q5_PRINT_STATE)) {
		if (!browser_page_continue())
			break;
	}
}

static void empty_directory(void) {
	q5_text_encoding_default();
	q5_clear_area(80, 100, 300, 150);
	if (!Q5_U8(Q5_BROWSER_DEPTH)) {
		const uintptr_t normal = Q5_RESOURCE(0x691b4);
		int language = (int8_t)Q5_U8(Q5_UI + 0x84);
		int x = 40;
		switch (language) {
		case 6: x = 104; break;
		case 7: x = 80; break;
		case 10: x = 54; break;
		case 12: x = 90; break;
		}
		q5_font_select(language == 6 || language == 7 ? normal : Q5_RESOURCE(0x6d53c));
		q5_draw_text_at(Q5_STRING(Q5_BROWSER_LABELS + 24), x, 100);
		q5_font_select(normal);
	} else {
		q5_draw_text_at(Q5_STRING(Q5_BROWSER_LABELS + 20), 100, 100);
	}
	uint32_t start = q5_tick_count();
	while (q5_tick_difference(q5_tick_count(), start) < 3000) {
	}
	if (Q5_U8(Q5_BROWSER_DEPTH)) {
		if (browser_parent())
			q5_browser_page();
	} else if (Q5_U8(Q5_UI + 0x1d8) == 1) {
		Q5_U8(Q5_UI + 0x1d8) = 0;
		Q5_U8(Q5_MENU_FROM) = 12;
		browser_clear();
		q5_menu_back();
	} else {
		Q5_U8(Q5_MENU_FROM) = 2;
		browser_clear();
		q5_menu_01();
	}
}

// 0x47950 is internal to 0x47888. Keep this continuation available for a
// separate comparison with a supplied page. No external scan is performed.
__attribute__((used)) static int browser_page_continue(void) {
	unsigned status = Q5_U8(Q5_BROWSER_STATUS);
#ifdef OPENQ5_INSPECTION_PANEL
	if (status == OPENQ5_DIRECTORY_ERROR) {
		openq5_cancel_browser();
		return 0;
	}
#endif
	unsigned rows = Q5_U8(Q5_BROWSER_ROWS);
	if (rows < 5) {
		if (status == 1 && rows == 1)
			Q5_U32(browser_level()) = Q5_U32(Q5_BROWSER_CURSOR);
		++Q5_U32(Q5_BROWSER_CURSOR);
		q5_watchdog_reload();
		if (Q5_U8(Q5_BROWSER_STATUS) != 2)
			return 1;
		if (!Q5_U8(Q5_BROWSER_ROWS)) {
			empty_directory();
			return 0;
		}
	} else {
		Q5_U32(browser_level() + 4) = Q5_U32(Q5_BROWSER_CURSOR);
		++Q5_U32(Q5_BROWSER_CURSOR);
	}
	q5_clear_area(80, 100, 300, 150);
	browser_draw(0);
	return 0;
}
