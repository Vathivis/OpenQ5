#include "sd_print_inputs.h"
#include "display_menu.h"
#include "display_navigation.h"
#include "gpio.h"
#include "sd_print_state.h"

enum { GPIO_A = 0x40010800, GPIO_C = 0x40011000, CLOCKS = 0x2000cba4 };

#define FLAG(i) Q5_U8(CLOCKS + (i))
#define TIME(i) Q5_U32(CLOCKS + 0x10 + 4*(i))
#define PRINT_STATE Q5_U8(0x20009a24)

static void reset(unsigned i) {
	FLAG(i) = 0;
	TIME(i) = 0;
}

static void request_pause(void) {
	q5_gpio_set(GPIO_C, 0x20);
	FLAG(1) = 1;
	TIME(1) = 0;
	Q5_U8(0x20001cd8) = 1;
}

static void stop_screen(void) {
	Q5_PRINT_STATE->active = 0;
	q5_menu_clear();
	Q5_U8(Q5_MENU_ID) = 1;
	q5_text_background(Q5_U32(Q5_UI + 4));
	q5_text_foreground(Q5_U32(Q5_UI + 8));
	q5_display_clear();
	q5_draw_text_at(Q5_STRING(0x2000aab4), 80, 120);
}

// PA2 uses either a one-second low level or two 80-tick checks.
// A completed PA2 event suppresses the PA4 check in this call.
static int check_pa2(void) {
	if (Q5_U8(Q5_UI + 0x1e1) == 1) {
		if (PRINT_STATE != 1)
			return 0;
		if (q5_gpio_input_bit(GPIO_A, 4)) {
			reset(2);
			return 0;
		}
		FLAG(2) = 1;
		if (TIME(2) < 1000)
			return 0;
		int pause = !q5_gpio_input_bit(GPIO_A, 4) && Q5_U8(Q5_UI + 0x93) == 1;
		if (!pause)
			PRINT_STATE = 3;
		reset(2);
		if (pause)
			request_pause();
		else
			stop_screen();
		return 1;
	}

	if (!q5_gpio_input_bit(GPIO_A, 4))
		FLAG(3) = 1;
	if (TIME(3) >= 80) {
		int high = q5_gpio_input_bit(GPIO_A, 4);
		reset(3);
		if (high)
			FLAG(2) = 1;
	}
	if (FLAG(2) != 1)
		return 0;
	FLAG(4) = 1;
	if (TIME(4) < 80)
		return 0;
	if (!q5_gpio_input_bit(GPIO_A, 4)) {
		reset(3);
		reset(4);
		FLAG(2) = 0;
		return 0;
	}
	int pause = PRINT_STATE == 1 && Q5_U8(Q5_UI + 0x93) == 1;
	reset(4);
	FLAG(2) = 0;
	if (pause) {
		Q5_U8(Q5_UI + 0x1e0) = 1;
		request_pause();
	} else {
		stop_screen();
	}
	return 1;
}

static void check_pa4(void) {
	if (Q5_U8(Q5_UI + 0x1e2) != 1) {
		if (q5_gpio_input_bit(GPIO_A, 0x10)) {
			// A high first sample disables the timer but keeps its count.
			FLAG(5) = 0;
			return;
		}
		FLAG(5) = 1;
		if (TIME(5) >= 1000 && !q5_gpio_input_bit(GPIO_A, 0x10)) {
			reset(5);
			request_pause();
		}
		return;
	}

	if (!q5_gpio_input_bit(GPIO_A, 0x10))
		FLAG(6) = 1;
	if (TIME(6) >= 2000) {
		if (q5_gpio_input_bit(GPIO_A, 0x10)) {
			FLAG(7) = 1;
			FLAG(8) = 1;
		}
		reset(6);
	}
	if (FLAG(8) != 1 || TIME(7) < 2000)
		return;
	int high = q5_gpio_input_bit(GPIO_A, 0x10);
	if (!high)
		reset(6);
	reset(7);
	FLAG(8) = 0;
	if (high)
		request_pause();
}

// 0x2264c
void q5_poll_print_inputs(void) {
	if (!check_pa2() && PRINT_STATE == 1)
		check_pa4();
}
