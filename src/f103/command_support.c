#include "command_support.h"
#include "display_menu.h"
#include "display_navigation.h"
#include "display_text.h"

// 0x09678. G0 and G1 save the byte offset of the next print command.
// The 20 records and the write pointer follow the open file state.
void q5_record_position(Q5PrintState *state) {
	if (!state->active)
		return;
	uintptr_t slot = state->next_position;
	Q5_U32(slot) = state->position;
	slot += sizeof(uint32_t);
	if (slot > (uintptr_t)&state->history[Q5_PRINT_HISTORY-1])
		slot = (uintptr_t)state->history;
	state->next_position = slot;
}

// 0x22618. M81 leaves a single line of text in the center of the display.
void q5_power_off_screen(void) {
	q5_menu_clear();
	Q5_U8(Q5_MENU_ID) = 1;
	q5_text_background(Q5_U32(Q5_UI + 4));
	q5_text_foreground(Q5_U32(Q5_UI + 8));
	q5_display_clear();
	q5_draw_text_at(Q5_STRING(0x2000aab4), 80, 120);
}

// 0x110ec. The hook called during printer setup returns immediately.
void q5_setup_callback(void) {}
