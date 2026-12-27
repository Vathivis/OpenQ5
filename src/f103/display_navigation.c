#include "display_navigation.h"
#include "display_navigation_io.h"
#include "display_actions_io.h"
#include "display_menu.h"
#include "display_text_io.h"
#include "display_draw.h"
#include "display_pointer.h"

// 0x39404. Clear through the active clip using reversed foreground and background.
void q5_display_clear(void) {
	q5_text_position(0, 0);
	uint8_t mode = q5_draw_mode(4);
	int x = Q5_I32(Q5_DRAW + 0x40), y = Q5_I32(Q5_DRAW + 0x44);
	int16_t bounds[4] = {x - 4095, y - 4095, x + 4095, y + 4095};
	if (q5_visible_first(bounds)) {
		do {
			q5_draw_fill(x - 4095, y - 4095, x + 4095, y + 4095);
		} while (q5_visible_next());
	}
	q5_draw_mode(mode);
}

static void remove_menu(uintptr_t slot) {
	q5_text_background(Q5_U32(Q5_UI + 4));
	if (q5_window_valid(Q5_HANDLE(slot)))
		q5_window_delete(Q5_HANDLE(slot));
}

// Each entry owns a separate handle. Only 27, 29 and 31 drain pending events.
void q5_menu_close_01(void) { remove_menu(0x2000c9c8); }
void q5_menu_close_02(void) { remove_menu(0x2000221e); q5_display_clear(); }
void q5_menu_close_03(void) { remove_menu(0x2000c832); }
void q5_menu_close_04(void) { remove_menu(0x2000c62a); }
void q5_menu_close_05(void) { remove_menu(0x2000c4f8); }
void q5_menu_close_06(void) { remove_menu(0x2000c3c6); }
void q5_menu_close_07(void) { remove_menu(0x2000c328); }
void q5_menu_close_08(void) { remove_menu(0x2000c460); }
void q5_menu_close_09(void) { remove_menu(0x2000c590); }
void q5_menu_close_10(void) { remove_menu(0x2000c6ae); }
void q5_menu_close_12(void) { remove_menu(0x2000c038); }
void q5_menu_close_13(void) { remove_menu(0x2000c7ac); q5_display_clear(); }
void q5_menu_close_14(void) { remove_menu(0x2000cac8); }
void q5_menu_close_15(void) { remove_menu(0x2000ca7c); }
void q5_menu_close_16(void) { remove_menu(0x2000bf74); }
void q5_menu_close_17(void) { remove_menu(0x2000cd50); }
void q5_menu_close_18(void) { remove_menu(0x2000c900); }
void q5_menu_close_21(void) { remove_menu(0x2000cd70); }
void q5_menu_close_22(void) { remove_menu(0x2000cc5c); }
void q5_menu_close_23(void) { remove_menu(0x2000ccec); }
void q5_menu_close_24(void) { remove_menu(0x20002518); }
void q5_menu_close_27(void) { menu_close(0x2000bdac); }
void q5_menu_close_29(void) { menu_close(0x20002304); }
void q5_menu_close_30(void) { remove_menu(0x2000274c); }
void q5_menu_close_31(void) { menu_close(0x2000c0fc); }
void q5_menu_close_32(void) { remove_menu(0x2000ca2c); }
void q5_menu_close_33(void) { remove_menu(0x2000c27c); }
void q5_menu_close_34(void) { remove_menu(0x2000c72e); }

void q5_menu_clear(void) {
	int depth = (int8_t)Q5_U8(Q5_MENU_DEPTH);
	unsigned id = Q5_U8(Q5_MENU_STACK + depth);
	Q5_U8(Q5_MENU_FROM) = id;
	switch (id) {
	case 1: q5_menu_close_01(); break;
	case 2: q5_menu_close_02(); break;
	case 3: q5_menu_close_03(); break;
	case 4: q5_menu_close_04(); break;
	case 5: q5_menu_close_05(); break;
	case 6: q5_menu_close_06(); break;
	case 7: q5_menu_close_07(); break;
	case 8: q5_menu_close_08(); break;
	case 9: q5_menu_close_09(); break;
	case 10: q5_menu_close_10(); break;
	case 12: q5_menu_close_12(); break;
	case 13: q5_menu_close_13(); break;
	case 14: q5_menu_close_14(); break;
	case 15: q5_menu_close_15(); break;
	case 16: q5_menu_close_16(); break;
	case 17: q5_menu_close_17(); break;
	case 18: q5_menu_close_18(); break;
	case 21: q5_menu_close_21(); break;
	case 22: q5_menu_close_22(); break;
	case 23: q5_menu_close_23(); break;
	case 24: q5_menu_close_24(); break;
	case 27: q5_menu_close_27(); break;
	case 29: q5_menu_close_29(); break;
	case 30: q5_menu_close_30(); break;
	case 31: q5_menu_close_31(); break;
	case 32: q5_menu_close_32(); break;
	case 33: q5_menu_close_33(); break;
	case 34: q5_menu_close_34(); break;
	}
	q5_display_clear();
}

void q5_menu_back(void) {
	int depth = (int8_t)Q5_U8(Q5_MENU_DEPTH);
	if (depth < 1)
		return;
	Q5_U8(Q5_MENU_DEPTH) = --depth;
	switch (Q5_U8(Q5_MENU_STACK + depth)) {
	case 1: q5_menu_01(); break;
	case 2: q5_menu_02(); break;
	case 3: q5_menu_03(); break;
	case 4: q5_menu_04(); break;
	case 5: q5_menu_05(); break;
	case 6: q5_menu_06(); break;
	case 7: q5_menu_07(); break;
	case 8: q5_menu_08(); break;
	case 9: q5_menu_09(); break;
	case 10: q5_menu_10(); break;
	case 12: q5_menu_12(); break;
	case 13: q5_menu_13(); break;
	case 14: q5_menu_14(); break;
	case 15: q5_menu_15(); break;
	case 16: q5_menu_16(); break;
	case 17: q5_menu_17(); break;
	case 18: q5_menu_18(); break;
	case 22: q5_menu_22(); break;
	case 23: q5_menu_23(); break;
	case 24: q5_menu_24(); break;
	case 27: q5_menu_27(); break;
	case 28: q5_menu_28(); break;
	case 29: q5_level_screen(); break;
	case 30: q5_menu_30(); break;
	case 31: q5_menu_31(); break;
	case 32: q5_menu_32(); break;
	case 33: q5_menu_33(); break;
	case 34: q5_menu_34(); break;
	}
}

int q5_desktop_handle(void) {
	return Q5_HANDLE(0x2000cc06);
}

int q5_key_send(int key, int pressed) {
	int handle = Q5_HANDLE(0x2000cc0c);
	if (!handle)
		return 0;
	int data[2] = {key, pressed};
	Q5Message message = {.id = 14, .data = (uintptr_t)data};
	q5_window_deliver(handle, &message);
	return 1;
}

int q5_key_dispatch(void) {
	const uintptr_t keys = 0x2000cdac;
	if (!Q5_U32(keys + 8))
		return 0;
	--Q5_U32(keys + 8);
	int key = Q5_I32(keys);
	q5_key_send(key, Q5_I32(keys + 4));
	if (Q5_I32(keys + 4) == 1 && !Q5_I32(keys + 12))
		Q5_I32(keys + 12) = key;
	return 1;
}

typedef int (*Poll)(void);
typedef void (*Update)(void);

int q5_gui_dispatch(void) {
	int active = 0;
	for (;;) {
		Update update = *(Update volatile *)0x2000cc1c;
		if (update)
			update();
		uintptr_t input = Q5_U32(0x2000ce44);
		int handled = input == Q5_CALLBACK(0x71eec) ? q5_pointer_dispatch() : input && ((Poll)input)();
		if (!handled && !q5_key_dispatch()) {
			if (!Q5_U8(0x2000cbfc) || !Q5_U16(0x2000cc02))
				return active;
			q5_paint_pending();
		}
		active = 1;
	}
}

int q5_gui_pump(void) {
	int active = 0;
	for (;;) {
		Poll poll = *(Poll volatile *)0x2000ce40;
		int handled = poll && poll();
		if (!q5_gui_dispatch() && !handled)
			return active;
		active = 1;
	}
}
