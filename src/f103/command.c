#include "command_queue.h"
#include "report.h"
#include "report_io.h"
#include "state.h"

#define HEAD Q5_COMMAND_QUEUE->head
#define PENDING Q5_COMMAND_QUEUE->pending
#define COMMANDS Q5_COMMAND_QUEUE->slots

Q5Command *q5_peek_command(void) {
	return PENDING ? COMMANDS + HEAD : NULL;
}

static void field(const char *letter, int value) {
	q5_label_int(letter, value);
	q5_print_text(" ");
}

// 0x2991c. The original leaves a space after the four integer fields.
void q5_print_command(const Q5Command *command) {
	if (command->fields & 1)
		field("N", command->line);
	if (command->fields & 2)
		field("M", command->m);
	if (command->fields & 4)
		field("G", command->g);
	if (command->fields & 512)
		field("T", command->tool);
	if (command->fields & 8)
		q5_report_prefix(" X", command->x, 2);
	if (command->fields & 16)
		q5_report_prefix(" Y", command->y, 2);
	if (command->fields & 32)
		q5_report_prefix(" Z", command->z, 2);
	if (command->fields & 64)
		q5_report_prefix(" E", command->e, 4);
	if (command->fields & 256)
		q5_report_prefix(" F", command->f, 2);
	if (command->fields & 1024)
		q5_label_int(" S", command->s);
	if (command->fields & 2048)
		q5_label_int(" P", command->p);
	if (command->extra & 1)
		q5_report_prefix(" I", command->i, 2);
	if (command->extra & 2)
		q5_report_prefix(" J", command->j, 2);
	if (command->extra & 4)
		q5_report_prefix(" R", command->r, 2);
	if (command->fields & 0x8000)
		q5_print_string(command->text);
	q5_newline();
}

void q5_echo_command(const Q5Command *command) {
	if (Q5_DEBUG & 1) {
		q5_print_text("Echo:");
		q5_print_command(command);
	}
}

void q5_finish_command(const void *command) {
	if (!PENDING)
		return;
	q5_echo_command(command);
	uint8_t next = HEAD + 1;
	HEAD = next == 1 ? 0 : next;
	--PENDING;
}
