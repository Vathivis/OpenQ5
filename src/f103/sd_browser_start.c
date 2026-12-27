#include "sd_browser.h"
#include "sd_browser_start_io.h"
#include "runtime.h"

void q5_menu_02(void) {
	menu_push(2);
	q5_text_background(Q5_U32(Q5_UI + 4));
	q5_display_clear();
	q5_text_foreground(Q5_U32(Q5_UI + 8));
	q5_draw_text_at(q5_menu_title(), 0, 0);

	Q5_U16(Q5_BROWSER_WINDOW) = 0;
	Q5_U8(Q5_BROWSER_DEPTH) = 0;
	Q5_U32(Q5_BROWSER_LEVELS + 8) = 0;
	Q5_U32(Q5_BROWSER_CURSOR) = 0;
	Q5_U32(Q5_BROWSER_COUNT) = 0;
	q5_fill_bytes((void *)Q5_BROWSER_LEVELS, 120, 0);
	q5_fill_bytes((void *)Q5_BROWSER_PATH, 100, 0);
	_Alignas(4) static const char root[] = "1:";
	q5_copy_aligned((void *)Q5_BROWSER_PATH, root, sizeof(root));
	q5_browser_page();
}
