#include "sd_loop_queue.h"
#include "display_menu.h"
#include "format.h"
#include "numbers.h"
#include "runtime.h"
#include "single.h"
#include "single_runtime.h"
#include "state.h"

enum {
	SCRIPT_CURSOR = 0x200025dc, PROBE_CURSOR = 0x200028a0,
	COMMAND_LINE = 0x2000c964, PROBE = 0x2000cd98
};

#define LEVEL_POINT Q5_U8(0x20002300)
#define HOME_FIRST Q5_U8(0x2000ce89)
#define PROBING Q5_U8(PROBE + 16)
#define PROBE_POINT Q5_U8(PROBE + 17)
#define APPLY_OFFSETS Q5_U8(PROBE + 18)
#define START_POINT Q5_U8(PROBE + 19)
#define HEIGHT(i) Q5_F32(PROBE + 4*(i))

static int empty(Q5Serial *port) {
	return port->queue->head == port->queue->tail;
}

static void enqueue(Q5Serial *port, const uint8_t *line) {
	while (*line)
		q5_enqueue_text(port->queue, *line++);
}

// The script delimiter is ';'. Once the first byte is nonzero, even
// embedded zero bytes count towards the 95-byte limit. A busy queue
// rolls the cursor back after building the scratch line.
static void script(Q5Serial *port, uintptr_t cursor) {
	uint8_t *line = (uint8_t *)COMMAND_LINE;
	q5_clear_backward(line, 100);
	unsigned length = 0;
	while (Q5_U8(Q5_U32(cursor)) != ';' && length < 95) {
		uintptr_t p = Q5_U32(cursor);
		line[length++] = Q5_U8(p);
		Q5_U32(cursor) = p + 1;
	}
	line[length] = '\n';
	++Q5_U32(cursor);
	if (!empty(port)) {
		Q5_U32(cursor) -= length + 1;
		return;
	}
	for (unsigned i = 0; i <= length; ++i)
		q5_enqueue_text(port->queue, line[i]);
}

// 0x2d13c
void q5_queue_script(Q5Serial *port) {
	if (Q5_U8(Q5_U32(SCRIPT_CURSOR)))
		script(port, SCRIPT_CURSOR);
}

// 0x2d1b4. The selection is consumed even when another line is pending.
void q5_queue_level_point(Q5Serial *port) {
	unsigned point = LEVEL_POINT;
	if (point >= 1 && point <= 5) {
		int home = point == 1 && HOME_FIRST == 1;
		if (home)
			HOME_FIRST = 0;
		if (empty(port)) {
			uint8_t line[80];
			unsigned xy = Q5_UI + 0xc4 + (point - 1)*8;
			int delta = Q5_U8(Q5_CONFIG + 4) == 3;
			const char *pattern = delta ? "%sG1 Z%d\nG1 X%d Y%d\nG1 Z0\n" :
				"%sG91\nG1 Z%d\nG90\nG1 X%d Y%d\nG1 Z0\n";
			q5_format(line, (const uint8_t *)pattern, home ? "G28\n" : "",
				(int16_t)Q5_U16(Q5_UI + 0x98), Q5_I32(xy), Q5_I32(xy + 4));
			enqueue(port, line);
		}
	}
	LEVEL_POINT = 0;
}

static void queue_probe(Q5Serial *port, unsigned point) {
	if (point < 1 || point > 3)
		return;
	unsigned xy = Q5_UI + 0x1f4 + (point - 1)*8;
	uint8_t line[80];
	q5_format(line, (const uint8_t *)"%sG1 X%d Y%d\nG30\n%s", point == 1 ? "G28\nG1 Z50\n" : "",
		Q5_I32(xy), Q5_I32(xy + 4), point == 3 ? "G28\n" : "");
	if (empty(port))
		enqueue(port, line);
}

// The stock BLO test is false for equal heights and for unordered values.
static int lower(unsigned a, unsigned b) {
	return !(q5_float_compare_flags(HEIGHT(a), HEIGHT(b)) & (1u << 29));
}

static uint16_t difference(unsigned high, unsigned low) {
	float delta = q5_float_subtract(HEIGHT(high), HEIGHT(low));
	return q5_float_to_int(q5_float_multiply(delta, 100.0f));
}

static void corrections(Q5Serial *port, unsigned low, unsigned a, unsigned b) {
	Q5_U16(PROBE + 12) = difference(a, low);
	Q5_U16(PROBE + 14) = difference(b, low);
	int value[3] = {0, 0, 0};
	value[a] = Q5_U16(PROBE + 12);
	value[b] = Q5_U16(PROBE + 14);
	uint8_t line[80];
	q5_format(line, (const uint8_t *)"M206 T1 P893 S%d\nM206 T1 P895 S%d\nM206 T1 P897 S%d\n",
		value[0], value[1], value[2]);
	enqueue(port, line);
}

// 0x2ce28. A point command takes priority over the offset report. A
// tied minimum ends the sequence without queuing a correction.
void q5_g333_service(Q5Serial *port) {
	if (Q5_U8(Q5_U32(PROBE_CURSOR)) && PROBING != 1)
		script(port, PROBE_CURSOR);
	if (PROBING != 1)
		return;
	if (START_POINT == 1) {
		START_POINT = 0;
		queue_probe(port, PROBE_POINT);
	}
	if (APPLY_OFFSETS != 1 || !empty(port))
		return;
	if (lower(2, 1) && lower(2, 0))
		corrections(port, 2, 0, 1);
	else if (lower(1, 2) && lower(1, 0))
		corrections(port, 1, 0, 2);
	else if (lower(0, 2) && lower(0, 1))
		corrections(port, 0, 1, 2);
	APPLY_OFFSETS = 0;
	PROBING = 0;
	PROBE_POINT = 0;
}
