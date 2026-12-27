#include "display_filament_dialog.h"
#include "display_dialog.h"
#include "display_dialog_io.h"
#include "display_navigation.h"
#include "numbers.h"
#include "report.h"

enum {
	TOOL = Q5_UI + 108, SENSORS = 0x20001724, ACTIVE = 0x20001748,
	PENDING = 0x2000288d, WAITING = 0x2000c898, OPERATION = 0x2000cb5d,
	START = 0x2000cbaf, COUNTER = 0x2000cbdc, BAR = Q5_DIALOG + 16,
	PERCENT = Q5_DIALOG + 20, STATUS = Q5_DIALOG + 8
};
#define TOKEN(offset) ((const uint8_t *)Q5_RESOURCE(offset))

void q5_queue_filament(Q5Serial *port) {
	unsigned mode = Q5_U8(OPERATION);
	if (mode != 1 && mode != 2)
		return;
	if (port->queue->head != port->queue->tail)
		return;
	uint8_t text[52] = {0};
	int offset = mode == 1 ? 0 : 4;
	q5_format(text, TOKEN(mode == 1 ? 0x2d580 : 0x2d594),
		Q5_U32(Q5_UI + 0xa8 + offset), Q5_U32(Q5_UI + 0xa0 + offset));
	for (unsigned i = 0; i < q5_string_length((const char *)text); ++i)
		q5_enqueue_text(port->queue, text[i]);
}

static void temperature(void) {
	uint8_t line[32] = {0};
	Q5_U8(PENDING) = 0;
	q5_caption_foreground(Q5_HANDLE(STATUS), Q5_U32(Q5_UI + 8));
	q5_caption_background(Q5_HANDLE(STATUS), Q5_U32(Q5_UI + 4));
	int tool = (int8_t)Q5_U8(TOOL);
	uintptr_t sensor = Q5_U32(SENSORS + 4 * tool);
	uintptr_t saved = Q5_UI + 52 + 4 * tool;
	Q5_U32(saved) = Q5_U32(sensor + 8);
	q5_format(line, TOKEN(0x26748), tool + 1, q5_float_to_int(Q5_F32(saved)),
		q5_float_to_int(Q5_F32(sensor + 12)));
	q5_caption_text(Q5_HANDLE(STATUS), line);
}

static void open_dialog(unsigned type) {
	q5_menu_close_21();
	q5_dialog_screen(type);
}

static void start(int retract) {
	uintptr_t request = Q5_DIALOG + 2 + retract;
	if (Q5_U8(request) != 1)
		return;
	Q5_U8(request) = 0;
	open_dialog(retract ? 13 : 9);
	Q5_U8(START + 2 * retract) = 1;
	Q5_U32(COUNTER + 4 * retract) = 0;
	Q5_U8(OPERATION) = retract + 1;
	q5_queue_filament(Q5_CONSOLE);
}

static void advance(int retract) {
	uint32_t current = q5_float_to_int(Q5_F32(Q5_U32(ACTIVE) + 56));
	uint32_t target = Q5_U32(Q5_UI + 0xb0 + 4 * retract);
	if ((current - target < 2 || target < current) && Q5_U8(WAITING + retract) == 1) {
		Q5_U8(WAITING + retract) = 0;
		open_dialog(retract ? 12 : 8);
	}
	uintptr_t done = START + 2 * retract + 1;
	if (Q5_U8(done) == 1) {
		Q5_U8(OPERATION) = 0;
		Q5_U32(PERCENT) = 0;
		Q5_U8(done) = 0;
		open_dialog(retract ? 14 : 10);
	}
}

void q5_dialog_refresh(void) {
	unsigned type = Q5_U8(Q5_DIALOG);
	if (Q5_U8(PENDING) == 1 && (type == 7 || type == 11))
		temperature();
	// The requests are independent. Both can arrive on the same tick.
	start(0);
	start(1);
	advance(0);
	advance(1);
	type = Q5_U8(Q5_DIALOG);
	if (type == 9 || type == 13) {
		q5_progress_color(Q5_HANDLE(BAR), 0, 0xff00);
		q5_progress_value(Q5_HANDLE(BAR), Q5_I32(PERCENT));
	}
}
